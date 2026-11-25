"""Prepare registered cut candidates and witnesses for the A-4F basic-shell benchmark."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import runpy


def segment_at(sections, y):
    return next(section for section in sections if y <= section["y_mm"][-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    if args.plan.exists():
        parser.error("Use a new plan path")
    inspection = args.workspace.resolve() / "projects/A-4F/inspection"
    replay = inspection / "surface-boundaries"
    lattice = inspection / "exterior/trials/coarse-form/source-guide-fit/control-lattices.json"
    model, reference = runpy.run_path(replay / "verify-outer-panel-coverage.py"), runpy.run_path(replay / "verify-basic-shell-split.py")
    inputs = reference["read"](lattice)
    audit = reference["read"](replay / "outer-panel-coverage.json")
    sections = inputs["sections"]
    if audit["source_mesh_sha256"] != inputs["source_sha256"]:
        raise ValueError("The registered lattice and partition audit are incompatible")
    side = audit["side_breakpoints_y_mm"]
    belly = audit["underside_breakpoints_y_mm"]
    topology, mesh_points, triangles, owners, tail, _, _, _ = model["make_mesh"]()
    mesh_audit, shared = model["inspect"](topology, mesh_points, triangles, owners, tail)
    if mesh_audit["panel_groups"] != audit["panel_groups"]:
        raise ValueError("The registered panel mesh no longer reproduces its audit")
    incidence = topology["incidence"](triangles, list(range(len(mesh_points))))
    adjacent = sorted({tuple(sorted(owners[i] for i in incidence[edge])) for edge in shared})
    columns = [14, 50, 78, 114]
    stations = sorted(set(side[1:-1] + belly[1:-1]))
    stops = sorted({sections[0]["y_mm"][0], *stations, *(s["y_mm"][-1] for s in sections)})
    polys = []
    for section in sections:
        radial = section["radial_faces"]
        probe_ring = reference["ring"](section, sum(section["y_mm"]) / 2, 128)
        probe_center = [sum(point[axis] for point in probe_ring) / 128 for axis in range(3)]
        for column in columns:
            poles = []
            weights = reference["periodic_weights"](radial, column / 128)
            for row in section["poles_mm"]:
                poles.append([sum(row[i][axis] * w for i, w in weights) for axis in range(3)])
            centers = [[sum(point[axis] for point in row) / radial for axis in range(3)] for row in section["poles_mm"]]
            polys.append({"section": section["name"], "column": column, "center_mm": centers, "seam_mm": poles,
                          "probe": {"point_mm": probe_ring[column], "center_mm": probe_center}})

    # A ray crosses the same smooth skin at independently registered sample coordinates.
    # Several samples per analytical cell guard against missed or misplaced cuts.
    witnesses = []
    for lo, hi in zip(stops, stops[1:]):
        for fraction in (.26, .50, .74):
            y = lo + (hi - lo) * fraction
            ring = reference["ring"](segment_at(sections, y), y, 128)
            center = [sum(point[axis] for point in ring) / len(ring) for axis in range(3)]
            for start, end in zip(columns, columns[1:] + [columns[0] + 128]):
                for position in (.20, .50, .80):
                    col = int(start + (end - start) * position) % 128
                    point = ring[col]
                    group = model["owner"](side, belly, y, col)
                    witnesses.append({"group": group, "point_mm": point, "center_mm": center})

    guide = {
        "version": 1, "name": "A-4F basic exterior skin", "axis": "y", "unit": "mm",
        "source_hash": inputs["source_sha256"], "control_lattice_sha256": sha256(lattice.read_bytes()).hexdigest(),
        "boundary_audit_sha256": sha256((replay / "outer-panel-coverage.json").read_bytes()).hexdigest(),
        "sections": sections, "stations_mm": stations, "angular_cuts": polys, "witnesses": witnesses,
        "groups": list(audit["panel_groups"]), "panel_adjacency": adjacent,
        "nose_group": "A", "expected_open_end": "exhaust", "source_nose_tip_mm": min(p[1] for p in mesh_points),
        "max_witness_error_mm": .06, "max_split_area_change_fraction": .0002,
    }
    if set(w["group"] for w in witnesses) != set(guide["groups"]):
        raise ValueError("The witness rays do not exercise all registered panel groups")
    args.plan.parent.mkdir(parents=True, exist_ok=True)
    args.plan.write_text(json.dumps(guide, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
