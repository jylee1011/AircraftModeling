"""Fit an editable cylindrical Form to the registered C172P aft exterior mesh."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import runpy


def least_squares(rows, values):
    n, m = len(rows[0]), len(values[0])
    matrix = [[0.] * (n + m) for _ in range(n)]
    for row, target in zip(rows, values, strict=True):
        for i, weight in enumerate(row):
            if weight:
                for j, other in enumerate((*row, *target)):
                    matrix[i][j] += weight * other
    for i in range(n):
        pivot = max(range(i, n), key=lambda j: abs(matrix[j][i]))
        if abs(matrix[pivot][i]) < 1e-12:
            raise ValueError("Underdetermined exterior cage fit")
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        row = matrix[i]
        scale = row[i]
        matrix[i] = [v / scale for v in row]
        for j, other in enumerate(matrix):
            if j != i and other[i]:
                weight = other[i]
                matrix[j] = [v - weight * q for v, q in zip(other, matrix[i])]
    return [row[n:] for row in matrix]


def ring_at(mesh, x):
    segments = []
    for tri in mesh:
        hits = []
        for a, b in zip(tri, tri[1:] + tri[:1]):
            if min(a[0], b[0]) <= x < max(a[0], b[0]):
                f = (x - a[0]) / (b[0] - a[0])
                hits.append(tuple(a[i] + (b[i] - a[i]) * f for i in (2, 1)))
        if len(hits) == 2:
            segments.append(hits)
    points = [p for pair in segments for p in pair]
    center = tuple((min(values) + max(values))/2 for values in zip(*points))
    return segments, center


def radial_hit(segments, center, angle):
    dx, dz = math.cos(angle), math.sin(angle)
    intersections = []
    for a, b in segments:
        u, v = b[0] - a[0], b[1] - a[1]
        det = u * dz - v * dx
        if abs(det) < 1e-12:
            continue
        s, t = center[0] - a[0], center[1] - a[1]
        fraction = (s * dz - t * dx) / det
        distance = (s * v - t * u) / det
        if -1e-10 <= fraction <= 1 + 1e-10 and distance > 0:
            intersections.append(distance)
    if not intersections or max(intersections) - min(intersections) > 1e-6:
        raise ValueError("A radial section did not have one exterior intersection")
    length = max(intersections)
    return center[0] + dx * length, center[1] + dz * length


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--radial", type=int, default=48)
    parser.add_argument("--spans", type=int, default=18)
    args = parser.parse_args()
    if args.plan.exists() or args.radial < 8 or args.spans < 4:
        parser.error("Use a fresh plan path, at least eight radial faces and at least four length spans")
    projects = args.workspace.resolve() / "projects"
    case = projects / "C172P"
    refs = case / "inspection/surface-boundaries"
    original = case / "references/c172-common.ac"
    spec = json.loads((refs / "c172p-boundaries.json").read_text(encoding="utf-8"))
    reference = json.loads((refs / "c172p-panel-verification.json").read_text(encoding="utf-8"))
    digest = sha256(original.read_bytes()).hexdigest()
    if digest != spec["source"]["sha256"] or reference["source"]["sha256"] != digest:
        raise ValueError("The registered C172P source has changed")
    source = runpy.run_path(str(refs / "verify-panel-transfer.py"))
    spline = runpy.run_path(str(projects / "A-4F/inspection/surface-boundaries/verify-basic-shell-split.py"))
    lo, hi = spec["crop_x_m"]
    mesh = list(source["host_triangles"](original, spec["source"]["object"], (lo, hi)))
    count, spans = args.radial, args.spans
    radial_ts = [i / (3 * count) for i in range(3 * count)]
    radial_matrix = []
    for t in radial_ts:
        row = [0.] * count
        for index, value in spline["periodic_weights"](count, t):
            row[index] = value
        radial_matrix.append(row)
    sample_count = spans * 4
    axial_ts = [i / sample_count for i in range(sample_count + 1)]
    radial_poles = []
    for t in axial_ts:
        x = lo + min(1 - 1e-7, max(1e-7, t)) * (hi - lo)
        segments, center = ring_at(mesh, x)
        radial_poles.append(least_squares(radial_matrix, [radial_hit(segments, center, fraction * math.tau)
                                                          for fraction in radial_ts]))
    longitudinal = least_squares([spline["open_basis"](spans, t) for t in axial_ts],
                                 [[value for point in ring for value in point] for ring in radial_poles])
    knots = [0.] * 4 + [i / spans for i in range(1, spans)] + [1.] * 4
    poles = [[[row[2 * k] * 1000, (lo + (hi - lo) * sum(knots[i+1:i+4]) / 3) * 1000,
               row[2 * k + 1] * 1000] for k in range(count)] for i, row in enumerate(longitudinal)]
    upper = source["affine_guide"](spec["upper_guide_xy_m"], 0)
    lower = source["affine_guide"](spec["lower_guide_xy_m"], 0)
    tail = spec["tail_splice_x_m"]

    def sample(x, angle):
        segments, center = ring_at(mesh, x)
        lateral, elevation = radial_hit(segments, center, angle)
        return {"point_mm": [1000 * lateral, x * 1000, 1000 * elevation],
                "center_mm": [1000 * center[0], x * 1000, 1000 * center[1]]}

    witnesses = []
    for i in range(26):
        x = lo + (i + .37) / 26 * (hi - lo)
        for j in range(32):
            witness = sample(x, (j + .27) / 32 * math.tau)
            lateral, _, elevation = (v / 1000 for v in witness["point_mm"])
            above, below = upper((x, elevation, lateral)), lower((x, elevation, lateral))
            if min(abs(above), abs(below)) < .012 or abs(x - tail) < .012:
                continue
            group = (("Top" if above > 0 else ("Tail-bottom" if x >= tail else "Bottom") if below < 0
                      else "Left" if lateral >= 0 else "Right"))
            witnesses.append({"group": group, **witness})
    # Both height cutters cross the full cropped length. The axial cutter targets only the bottom face.
    def plane(points):
        station = (lo - .05, hi + .05)
        line = source["affine_guide"](points, 0)
        return [[1000 * z, 1000 * x, -1000 * line((x, 0, z))] for x, z in
                ((station[0], -1.), (station[1], -1.), (station[1], 1.), (station[0], 1.))]

    plan = {
        "version": 1, "name": "C172P aft fuselage skin", "display_name": "C172P 후방 동체 외피",
        "axis": "y", "unit": "mm", "source_hash": digest,
        "boundary_audit_sha256": sha256((refs / "c172p-panel-verification.json").read_bytes()).hexdigest(),
        "sections": [{"name": "C172P aft skin Form", "y_mm": [lo * 1000, hi * 1000],
                      "radial_faces": count, "length_faces": spans, "poles_mm": poles}],
        "open_stations_mm": [lo * 1000, hi * 1000], "angular_cuts": [], "stations_mm": [],
        "plane_cuts": [{"label": "Upper shoulder", "corners_mm": plane(spec["upper_guide_xy_m"])},
                       {"label": "Lower shoulder", "corners_mm": plane(spec["lower_guide_xy_m"]),
                        "target": sample((lo + hi)/2, -math.pi / 2)}],
        "local_station_cut": {"station_mm": tail * 1000, "target": sample((lo + tail)/2, -math.pi / 2),
                              "adjacent": ["Bottom", "Tail-bottom"]},
        "groups": sorted(reference["groups"]),
        "panel_adjacency": [row["groups"] for row in reference["shared_boundaries"]],
        "witnesses": witnesses, "max_witness_error_mm": 8., "max_split_area_change_fraction": .0002,
    }
    if set(w["group"] for w in witnesses) != set(plan["groups"]):
        raise ValueError("Not all registered panels have off-boundary witnesses")
    args.plan.parent.mkdir(parents=True, exist_ok=True)
    args.plan.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
