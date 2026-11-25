"""Native Fusion 360 Form build for registered, sectioned exterior skins."""

from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
import traceback

import adsk.core as core
import adsk.fusion as fusion


POINT = core.Point3D.create
VECTOR = core.Vector3D.create
VALUE = core.ValueInput.createByReal
COLLECTION = core.ObjectCollection.createWithArray
NEW = fusion.FeatureOperations.NewBodyFeatureOperation
ATTR = "AircraftExterior"
COLORS = ((79, 133, 196), (51, 153, 140), (225, 164, 81), (152, 133, 197), (219, 130, 103),
          (96, 164, 184), (178, 145, 95), (88, 113, 164), (128, 171, 108), (179, 120, 159),
          (107, 143, 130), (229, 184, 115), (112, 144, 205), (137, 115, 147), (183, 139, 125),
          (65, 161, 175), (172, 169, 101), (127, 134, 201), (209, 148, 171), (113, 167, 150),
          (196, 139, 89), (123, 146, 168), (173, 131, 191))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def design_of(document):
    return fusion.Design.cast(document.products.itemByProductType("DesignProductType"))


def new_document(app):
    doc = app.documents.add(core.DocumentTypes.FusionDesignDocumentType)
    design_of(doc).designType = fusion.DesignTypes.ParametricDesignType
    return doc


def templates(app, sections):
    doc = new_document(app)
    result = {}
    try:
        form = design_of(doc).rootComponent.features.formFeatures.add()
        form.startEdit()
        try:
            bodies = form.tSplineBodies
            for section in sections:
                key = section["radial_faces"], section["length_faces"]
                if key in result:
                    continue
                prism = bodies.createCylinderInput(POINT(0, 0, 0), VECTOR(1, 0, 0), VECTOR(0, 1, 0), 1, 1)
                prism.radialFaceCount, prism.lengthFaceCount = key
                result[key] = bodies.addByShapeInput(prism).getTSMDescription()
        finally:
            form.finishEdit()
    finally:
        doc.close(False)
    return result


def replace_grips(template, poles, columns):
    lines = template.splitlines()
    grips = [(i, tuple(map(float, line.split()[1:4]))) for i, line in enumerate(lines) if line.startswith("0g ")]
    rows = {value: i for i, value in enumerate(sorted({round(z, 12) for _, (_, _, z) in grips}))}
    layout = [(rows[round(z, 12)], round(math.atan2(y, x) * columns / math.tau) % columns) for _, (x, y, z) in grips]
    check(len(rows) == len(poles) and len(layout) == len(set(layout)) == len(poles) * columns,
          "Fusion's cylinder grip layout does not match this registered control net")
    for (i, _), (r, c) in zip(grips, layout):
        lines[i] = "0g " + " ".join(format(v / 10, ".16g") for v in poles[r][c]) + " 1"
    return "\n".join(lines) + "\n"


def make_form(root, section, template):
    form = root.features.formFeatures.add()
    form.name = section["name"]
    form.startEdit()
    try:
        body = form.tSplineBodies.addByTSMDescription(replace_grips(template, section["poles_mm"], section["radial_faces"]))
        check(body, f"Cannot import Form {section['name']}")
    finally:
        form.finishEdit()
    skin = body.bRepBody
    check(skin and skin.isValid and not skin.isSolid, f"Form {section['name']} did not convert to a valid open BRep")
    return skin


def on_station(entity, station, tol=.02):
    box = entity.boundingBox
    return max(abs(box.minPoint.y * 10 - station), abs(box.maxPoint.y * 10 - station)) <= tol


def nose_patch(root, skin, station):
    edges = [edge for edge in skin.edges if edge.faces.count == 1 and on_station(edge, station)]
    check(edges, "The nose ring could not be identified")
    patches = root.features.patchFeatures
    patch = patches.add(patches.createInput(COLLECTION(edges), NEW))
    check(patch and patch.bodies.count == 1, "The nose closure failed")
    patch.name = "Close the registered nose ring"
    return patch.bodies.item(0)


def stitch(root, parts):
    features = root.features.stitchFeatures
    feature = features.add(features.createInput(COLLECTION(parts), VALUE(.001)))
    feature.name = "Stitch contiguous exterior - outlet open"
    check(feature.bodies.count == 1, f"Expected one sewn exterior, got {feature.bodies.count}")
    return feature.bodies.item(0)


def signature(body, stations):
    check(body and body.isValid and not body.isSolid, "Expected a valid open native exterior sheet")
    # A periodic surface can use the same BRepEdge twice on one face.
    free = [edge for edge in body.edges if edge.coEdges.count == 1]
    rings = [[edge for edge in free if on_station(edge, station)] for station in stations]
    unexpected = len(free) - sum(map(len, rings))
    check(unexpected == 0 and all(rings), f"Unexpected opening edges ({unexpected}) or a missing prescribed opening")
    for station, ring in zip(stations, rings, strict=True):
        graph = defaultdict(list)
        for edge in ring:
            a = tuple(round(value, 6) for value in edge.startVertex.geometry.asArray())
            b = tuple(round(value, 6) for value in edge.endVertex.geometry.asArray())
            graph[a].append(b)
            graph[b].append(a)
        todo = set(graph)
        stack = [todo.pop()]
        while stack:
            for node in graph[stack.pop()]:
                if node in todo:
                    todo.remove(node)
                    stack.append(node)
        check(not todo and all(len(neighbors) == 2 for neighbors in graph.values()), f"Opening at {station} does not make one loop")
    check(all(edge.coEdges.count <= 2 for edge in body.edges), "The exterior has a nonmanifold edge")
    area = body.getPhysicalProperties(fusion.CalculationAccuracy.VeryHighCalculationAccuracy).area * 100
    return {"is_solid": body.isSolid, "faces": body.faces.count, "area_mm2": area, "free_edges": len(free),
            "unexpected_free_edges": unexpected, "opening_loops": len(rings),
            "periodic_seam_edges": sum(edge.faces.count == 1 and edge.coEdges.count == 2 for edge in body.edges),
            "opening_perimeters_mm": [sum(edge.length for edge in ring) * 10 for ring in rings]}


def shell_body(root):
    return next((body for body in root.bRepBodies if body.name == "Exterior skin"), None)


def ray(root, skin, sample):
    p = sample["point_mm"]
    center = sample["center_mm"]
    dx, dz = p[0] - center[0], p[2] - center[2]
    length = math.hypot(dx, dz)
    dx, dz = dx / length, dz / length
    origin = POINT(p[0] / 10 + 30 * dx, p[1] / 10, p[2] / 10 + 30 * dz)
    points = core.ObjectCollection.create()
    hits = root.findBRepUsingRay(origin, VECTOR(-dx, 0, -dz), fusion.BRepEntityTypes.BRepFaceEntityType,
                                .000005, False, points)
    matches = [(face, points.item(i)) for i, face in enumerate(hits) if face.body == skin]
    check(matches, f"No shell face found at witness Y={p[1]:.3f} mm")
    face, hit = min(matches, key=lambda item: origin.distanceTo(item[1]))
    return face, hit.distanceTo(POINT(*(v / 10 for v in p))) * 10


def trim(root, faces, tool, name):
    splits = root.features.splitFaceFeatures
    operation = splits.add(splits.createInput(COLLECTION(faces), tool, False))
    check(operation, f"Could not create native split {name}")
    operation.name = name


def spline_wire(manager, coordinates):
    spans = len(coordinates) - 3
    knots = [0.] * 4 + [k / spans for k in range(1, spans)] + [1.] * 4
    curve = core.NurbsCurve3D.createNonRational([POINT(*(v / 10 for v in p)) for p in coordinates], 3, knots, False)
    result, _ = manager.createWireFromCurves([curve], False)
    check(result and result.wires.count == 1, "Cannot create temporary registered cutting wire")
    return result


def angular_trim(root, body, cut):
    manager = fusion.TemporaryBRepManager.get()
    center = cut["center_mm"]
    outside = [[a + (b - a) * 1.45 for a, b in zip(c, s)] for c, s in zip(center, cut["seam_mm"])]
    start_wire, stop_wire = spline_wire(manager, center), spline_wire(manager, outside)
    ruled = manager.createRuledSurface(start_wire.wires.item(0), stop_wire.wires.item(0))
    check(ruled, "Cannot build the temporary ruled trimming surface")
    target, _ = ray(root, body, cut["probe"])
    base = root.features.baseFeatures.add()
    base.name = f"Auxiliary ruled cutter / {cut['section']} / {cut['column']}"
    base.startEdit()
    try:
        root.bRepBodies.add(ruled, base)
    finally:
        base.finishEdit()
    cutter = base.bodies.item(0)
    cutter.name = base.name
    trim(root, [target], cutter, f"Longitudinal split / {cut['section']} / {cut['column']}")
    cutter.isLightBulbOn = False


def plane_trim(root, body, cut):
    target = cut.get("target")
    faces = [ray(root, body, target)[0]] if target else list(body.faces)
    manager = fusion.TemporaryBRepManager.get()
    corners = [POINT(*(v / 10 for v in p)) for p in cut["corners_mm"]]
    wire, _ = manager.createWireFromCurves([core.Line3D.create(a, b) for a, b in zip(corners, corners[1:] + corners[:1])], False)
    check(wire, "The shoulder cutter wire is missing")
    sheet = manager.createFaceFromPlanarWires([wire])
    check(sheet, "The shoulder cutter plane is missing")
    base = root.features.baseFeatures.add()
    base.name = "Auxiliary cutter / " + cut["label"]
    base.startEdit()
    try:
        root.bRepBodies.add(sheet, base)
    finally:
        base.finishEdit()
    cutter = base.bodies.item(0)
    cutter.name = base.name
    trim(root, faces, cutter, cut["label"])
    cutter.isLightBulbOn = False


def station_trim(root, body, station, target=None):
    planes = root.constructionPlanes
    source = root.xZConstructionPlane
    input_ = planes.createInput()
    input_.setByOffset(source, VALUE(station / 10 * source.geometry.normal.y))
    plane = planes.add(input_)
    faces = ([ray(root, body, target)[0]] if target else
             [face for face in body.faces if face.boundingBox.minPoint.y * 10 < station - .001
              and face.boundingBox.maxPoint.y * 10 > station + .001])
    check(faces, f"No target face crosses the station {station:.3f} mm")
    trim(root, faces, plane, f"Station split {station:.3f} mm")
    plane.isLightBulbOn = False


def assign(root, skin, plan):
    face_groups = defaultdict(set)
    errors = []
    for sample in plan["witnesses"]:
        face, error = ray(root, skin, sample)
        face_groups[face.tempId].add(sample["group"])
        errors.append(error)
    for face in skin.faces:
        if "nose_group" in plan and on_station(face, plan["sections"][0]["y_mm"][0]):
            face_groups[face.tempId].add(plan["nose_group"])
        groups = face_groups[face.tempId]
        check(len(groups) == 1, f"Native face {face.tempId} has {len(groups)} panel owners: {sorted(groups)}")
        face.attributes.add(ATTR, "panel", next(iter(groups)))
    counts = Counter(next(iter(groups)) for groups in face_groups.values())
    check(set(counts) == set(plan["groups"]), "Native panel groups differ from registrations")
    check(max(errors) <= plan["max_witness_error_mm"], f"Form witness deviation {max(errors):.6f} mm is excessive")
    return dict(sorted(counts.items())), max(errors)


def local_station_edges(body, cut):
    actual = []
    for edge in body.edges:
        if edge.coEdges.count == 2 and on_station(edge, cut["station_mm"], .005):
            actual.append(sorted(face.attributes.itemByName(ATTR, "panel").value for face in edge.faces))
    check(actual and all(pair == cut["adjacent"] for pair in actual), f"Station crosses non-target panels: {actual}")
    return len(actual)


def identities(root, body):
    groups = Counter()
    for face in body.faces:
        found = face.attributes.itemByName(ATTR, "panel")
        if found:
            groups[found.value] += 1
    forms = list(root.features.formFeatures)
    return {"native_form_features": len(forms), "retained_t_spline_bodies": sum(f.tSplineBodies.count for f in forms),
            "native_split_features": root.features.splitFaceFeatures.count, "face_groups": dict(sorted(groups.items()))}


def check_editable_form(root):
    form = root.features.formFeatures.item(0)
    form.startEdit()
    try:
        bodies = form.tSplineBodies
        check(bodies.count == 1, "The reopened Form does not expose the expected editable T-Spline")
        grips = sum(line.startswith("0g ") for line in bodies.item(0).getTSMDescription().splitlines())
        check(grips > 0, "No editable grips in the reopened Form")
        return {"name": form.name, "control_grips": grips}
    finally:
        form.finishEdit()


def panel_graph(body, expected):
    owners = {face.tempId: face.attributes.itemByName(ATTR, "panel").value for face in body.faces}
    neighbors = {node: [] for node in owners}
    actual = set()
    for edge in body.edges:
        if edge.faces.count == 2:
            a, b = [face.tempId for face in edge.faces]
            if owners[a] == owners[b]:
                neighbors[a].append(b)
                neighbors[b].append(a)
            else:
                actual.add(tuple(sorted((owners[a], owners[b]))))
    expected = {tuple(pair) for pair in expected}
    check(actual == expected, f"Panel adjacency mismatch: missing={sorted(expected-actual)} extra={sorted(actual-expected)}")
    remaining = set(neighbors)
    components = Counter()
    while remaining:
        start = remaining.pop()
        components[owners[start]] += 1
        stack = [start]
        while stack:
            for next_node in neighbors[stack.pop()]:
                if next_node in remaining:
                    remaining.remove(next_node)
                    stack.append(next_node)
    check(all(count == 1 for count in components.values()), "A labeled panel is disconnected")
    return sorted(actual)


def color_panels(app, design, body, groups):
    originals = app.materialLibraries.itemById("BA5EE55E-9982-449B-9D66-9F036540E140")
    original = originals.appearances.itemById("Prism-093")
    colors = {}
    for index, label in enumerate(sorted(groups)):
        appearance = design.appearances.addByCopy(original, "Exterior panel / " + label)
        channel = core.ColorProperty.cast(appearance.appearanceProperties.itemById("opaque_albedo"))
        channel.value = core.Color.create(*COLORS[index % len(COLORS)], 255)
        colors[label] = appearance
    for face in body.faces:
        face.appearance = colors[face.attributes.itemByName(ATTR, "panel").value]


def show_skin(root):
    for body in root.bRepBodies:
        body.isLightBulbOn = body.name == "Exterior skin"
    check(shell_body(root).isVisible, "The native exterior is hidden in the design")


def review_geometry(body, path):
    points, faces, seams, opening = [], [], [], []
    owners = {}
    for face in body.faces:
        label = face.attributes.itemByName(ATTR, "panel")
        group = owners[face.tempId] = label.value if label else "Exterior"
        calculator = face.meshManager.createMeshCalculator()
        calculator.setQuality(fusion.TriangleMeshQualityOptions.HighQualityTriangleMesh)
        mesh = calculator.calculate()
        check(mesh and mesh.triangleCount, f"Cannot tessellate reopened face {face.tempId}")
        offset = len(points)
        points.extend([[v * 10 for v in p.asArray()] for p in mesh.nodeCoordinates])
        indices = mesh.nodeIndices
        faces.extend((group, [offset + i for i in indices[start:start+3]]) for start in range(0, len(indices), 3))
    for edge in body.edges:
        labels = {owners[face.tempId] for face in edge.faces}
        if len(labels) == 2 or edge.coEdges.count == 1:
            evaluator = edge.evaluator
            ok, start, end = evaluator.getParameterExtents()
            check(ok, "Could not sample a reopened native edge")
            ok, samples = evaluator.getStrokes(start, end, .002)
            check(ok and len(samples) >= 2, "Could not get a display polyline for a native edge")
            (seams if len(labels) == 2 else opening).append([[v * 10 for v in p.asArray()] for p in samples])
    path.write_text(json.dumps({"unit": "mm", "points": points, "faces": faces, "shared_edges": seams,
                                "outlet_edges": opening}, separators=(",", ":")), encoding="utf-8")
    return {"faces": body.faces.count, "triangles": len(faces), "shared_edges": len(seams), "outlet_edges": len(opening)}


def build(plan_path, output_path, trial):
    folder = Path(output_path)
    folder.mkdir(parents=True, exist_ok=False)
    result = {"trial": trial, "status": "running"}

    def record(stage):
        result["stage"] = stage
        (folder / "validation.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    document = reopened = None
    try:
        raw = Path(plan_path).read_bytes()
        plan = json.loads(raw)
        check(plan["version"] == 1 and plan["axis"] == "y" and plan["unit"] == "mm", "Unsupported plan version or frame")
        result["plan_sha256"] = sha256(raw).hexdigest()
        sections = plan["sections"]
        openings = plan.get("open_stations_mm", [sections[-1]["y_mm"][-1]])
        result["display_name"] = plan.get("display_name", "A-4F 기본 동체 외피")
        app = core.Application.get()
        record("native templates")
        library = templates(app, sections)
        document = new_document(app)
        design = design_of(document)
        root = design.rootComponent
        skins = []
        for index, section in enumerate(sections):
            record("Form / " + section["name"])
            key = section["radial_faces"], section["length_faces"]
            if trial == "Gap" and index == 1:
                poles = [[[x, y + .5, z] for x, y, z in row] for row in section["poles_mm"]]
                section = {**section, "poles_mm": poles}
            skins.append(make_form(root, section, library[key]))
        record("stitch open exterior")
        if "nose_group" in plan:
            result["nose_plane_mm"] = sections[0]["y_mm"][0]
            result["nose_tip_offset_from_reference_mm"] = result["nose_plane_mm"] - plan["source_nose_tip_mm"]
            skins.append(nose_patch(root, skins[0], result["nose_plane_mm"]))
        body = stitch(root, skins) if len(skins) > 1 else skins[0]
        body.name = "Exterior skin"
        result["before"] = signature(body, openings)
        if trial == "Gap":
            raise RuntimeError("Gap control unexpectedly passed the native stitch and boundary checks")
        if trial in ("Full", "Overcut"):
            for cut in plan.get("plane_cuts", []):
                record(f"plane trim {cut['label']}")
                plane_trim(root, shell_body(root), cut)
            for cut in plan["angular_cuts"]:
                record(f"longitudinal trim {cut['section']} / {cut['column']}")
                angular_trim(root, shell_body(root), cut)
            for station in plan["stations_mm"]:
                record(f"station trim {station:.5f}")
                station_trim(root, shell_body(root), station)
            local_cut = plan.get("local_station_cut")
            if trial == "Overcut":
                check(local_cut, "The overcut control requires a registered local station")
            if local_cut:
                record("trim local station")
                targets = local_cut["target"] if trial == "Full" else None
                station_trim(root, shell_body(root), local_cut["station_mm"], targets)
            record("panel ownership and coverage")
            body = shell_body(root)
            result["groups"], result["max_witness_error_mm"] = assign(root, body, plan)
            result["witness_samples"] = len(plan["witnesses"])
            result["panel_adjacency"] = panel_graph(body, plan["panel_adjacency"])
            if local_cut:
                record("local station scope")
                result["local_station_edges"] = local_station_edges(body, local_cut)
            if trial == "Overcut":
                raise RuntimeError("Full-circle cut unexpectedly passed the local station check")
            record("apply panel colors")
            color_panels(app, design, body, result["groups"])
        result["after"] = signature(shell_body(root), openings)
        delta = abs(result["after"]["area_mm2"] - result["before"]["area_mm2"]) / result["before"]["area_mm2"]
        check(delta <= plan["max_split_area_change_fraction"], f"Partition changed the surface area by {delta}")
        result["before_export"] = identities(root, shell_body(root))
        check(result["before_export"]["retained_t_spline_bodies"] == len(sections), "Native Forms were lost before export")
        show_skin(root)
        record("export and reopen archive")
        archive = folder / "exterior-form.f3d"
        export = design.exportManager
        check(export.execute(export.createFusionArchiveExportOptions(str(archive))), "Fusion archive export failed")
        importer = app.importManager
        reopened = importer.importToNewDocument(importer.createFusionArchiveImportOptions(str(archive)))
        check(reopened, "Fusion archive reopen failed")
        saved_root = design_of(reopened).rootComponent
        record("test native Form edit after reopen")
        result["edit_probe"] = check_editable_form(saved_root)
        saved = shell_body(saved_root)
        result["after_reopen"] = identities(saved_root, saved)
        check(result["after_reopen"] == result["before_export"], "Reopen changed native features or face attributes")
        result["reopened_shell"] = signature(saved, openings)
        check(result["reopened_shell"]["faces"] == result["after"]["faces"], "Face total changed after reopening")
        if trial == "Full":
            check(panel_graph(saved, plan["panel_adjacency"]) == result["panel_adjacency"], "Panel adjacency changed after reopening")
            if plan.get("local_station_cut"):
                check(local_station_edges(saved, plan["local_station_cut"]) == result["local_station_edges"],
                      "The registered local cut changed after reopening")
                reopened_errors = []
                for sample in plan["witnesses"]:
                    face, error = ray(saved_root, saved, sample)
                    check(face.attributes.itemByName(ATTR, "panel").value == sample["group"], "Panel ownership changed after reopening")
                    reopened_errors.append(error)
                check(max(reopened_errors) <= plan["max_witness_error_mm"], "Reopened surface exceeds the geometric allowance")
                result["reopened_witness_max_mm"] = max(reopened_errors)
            check(all(face.appearance.name == "Exterior panel / " + face.attributes.itemByName(ATTR, "panel").value
                      for face in saved.faces), "Panel appearances did not persist")
        record("extract reopened model for review")
        geometry_path = folder / "reopened-geometry.json"
        result["review"] = review_geometry(saved, geometry_path)
        result["review_geometry_sha256"] = sha256(geometry_path.read_bytes()).hexdigest()
        result["archive_sha256"] = sha256(archive.read_bytes()).hexdigest()
        result["status"] = "pass"
        record("complete")
    except Exception as error:
        result["error"] = traceback.format_exc()
        rejected_at = {"Gap": "stitch open exterior", "Overcut": "local station scope"}
        expected_rejection = result["stage"] == rejected_at.get(trial) and isinstance(error, ValueError)
        result["status"] = "rejected" if expected_rejection else "fail"
        record(result["stage"])
    finally:
        if document:
            document.close(False)
        if reopened and result["status"] != "pass":
            reopened.close(False)
    return {key: result[key] for key in ("status", "stage", "trial", "error") if key in result}
