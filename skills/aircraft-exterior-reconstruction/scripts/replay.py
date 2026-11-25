"""Run and independently recheck the stored aircraft exterior benchmarks."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys

from render_review import read_obj, write_review


CASES = {
    "a4f": ("A-4F", "a4f", (("a4f-covered-basic-skin.obj", "A-4F 기본 동체 외피",
                              "기본 동체 외피 구획과 연결면. 캐노피·페어링 등 별도 피처는 이 OBJ의 범위 밖입니다."),)),
    "c172p": ("C172P", "ac3d", (("c172p-whole-aircraft-trial.obj", "C172P 전체 조립",
                                  "닫힌 문, 중립 조종면, 휠 페어링을 포함한 외형 시험본입니다."),
                                 ("c172p-aft-skin-panels.obj", "C172P 후방 고정 외피",
                                  "후방 고정 외피 5개 구획입니다. 시험 범위 양끝은 열린 상태입니다."))),
    "j35f": ("J35F", "ac3d", (("j35f-whole-aircraft-trial.obj", "J 35F 전체 조립",
                                "좌우 바깥날개 접합 구획과 조종면을 포함합니다. 윗면 접합선 경로는 추정입니다."),)),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def compare_values(actual, reference, key):
    if isinstance(reference, dict) and isinstance(actual, dict):
        require(actual.keys() == reference.keys(), f"Different fields at {key}")
        for name, value in reference.items():
            compare_values(actual[name], value, f"{key}.{name}")
    elif isinstance(reference, list) and isinstance(actual, list):
        require(len(actual) == len(reference), f"Different lengths at {key}")
        for index, (a, b) in enumerate(zip(actual, reference)):
            compare_values(a, b, f"{key}[{index}]")
    elif type(reference) is float and type(actual) in (float, int):
        require(math.isclose(actual, reference, abs_tol=1e-10, rel_tol=1e-10),
                f"Different values at {key}: {actual} and {reference}")
    else:
        require(type(actual) is type(reference) and actual == reference,
                f"Different values at {key}: {actual!r} and {reference!r}")


def run(script, *args):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=script.parent,
                            capture_output=True, text=True, encoding="utf-8", env=env)
    if result.returncode:
        raise ValueError(f"{script.name} exited with {result.returncode}\n{result.stderr.strip()}")
    return result.stdout


def compare_json(source, result):
    actual, reference = read_json(result), read_json(source)
    compare_values(actual, reference, result.name)
    return actual, "identical values" if actual == reference else "matched within numeric tolerance"


def check_obj(source, result, expected):
    points, faces = read_obj(result)
    require((points, faces) == read_obj(source), f"Vertex, triangle or group data changed in {result.name}")
    unique = set()
    edges, groups = Counter(), Counter()
    for label, (a, b, c) in faces:
        groups[label] += 1
        unique.add(tuple(sorted((a, b, c))))
        edges.update(tuple(sorted(edge)) for edge in ((a, b), (b, c), (c, a)))
    counts = {
        "triangles": len(faces),
        "duplicate_triangles": len(faces) - len(unique),
        "free_edges": sum(count == 1 for count in edges.values()),
        "nonmanifold_edges": sum(count > 2 for count in edges.values()),
    }
    compare_values(counts, {k: expected[k] for k in counts}, result.name)
    if "triangle_count_by_group" in expected:
        compare_values(dict(groups), expected["triangle_count_by_group"], f"{result.name}: groups")
    return {**counts, "groups": len(groups), "byte_identical": source.read_bytes() == result.read_bytes(),
            "geometry_identical": True, "sha256": hashlib.sha256(result.read_bytes()).hexdigest()}


def a4f_silhouette(source, new_obj, output):
    reference = read_json(source)
    profiles = reference["registered_profile_samples"]
    stations = sorted({row[0] for rows in profiles.values() for row in rows})
    heights = {y: [math.inf, -math.inf] for y in stations}
    points, faces = read_obj(new_obj)
    for _, indices in faces:
        triangle = [points[i] for i in indices]
        lo, hi = sorted(p[1] for p in triangle)[::2]
        for y in stations[bisect_left(stations, lo):bisect_right(stations, hi)]:
            for a, b in zip(triangle, triangle[1:] + triangle[:1]):
                if a[1] == y:
                    z = a[2]
                elif min(a[1], b[1]) < y < max(a[1], b[1]):
                    z = a[2] + (b[2] - a[2]) * (y - a[1]) / (b[1] - a[1])
                else:
                    continue
                heights[y] = [min(heights[y][0], z), max(heights[y][1], z)]
    rebuilt = {
        key: [[y, drawing, raw, heights[y][int("upper" in key)]] for y, drawing, raw, _ in rows]
        for key, rows in profiles.items()
    }
    max_error = max(abs(fresh[-1] - old[-1]) for key, rows in profiles.items()
                    for fresh, old in zip(rebuilt[key], rows))
    require(max_error <= .002, f"A-4F profile differs by {max_error:.6f} mm")
    bands = {
        "nose_upper": "installed_upper", "canopy_upper": "installed_upper",
        "fairing_upper": "installed_upper", "rear_fairing_splice_upper": "installed_upper",
        "nose_belly": "installed_lower_front", "front_belly": "installed_lower_front",
        "aft_belly": "installed_lower_aft", "no_pod_crown": "reference_without_pod_upper",
    }
    measurements = {}
    for feature, key in bands.items():
        band = reference["summary"][feature]
        lo, hi = band["y_mm"]
        rows = [row for row in rebuilt[key] if lo <= row[0] <= hi]
        measurements[feature] = {}
        for metric, a, b in (("current_minus_drawing", 3, 1), ("raw_minus_drawing", 2, 1),
                             ("current_minus_raw", 3, 2)):
            value = median(row[a] - row[b] for row in rows)
            expected = band[metric]
            require(len(rows) == expected["n"] and abs(value - expected["median_signed_mm"]) <= .002,
                    f"A-4F median mismatch for {feature} / {metric}")
            measurements[feature][metric] = round(value, 3)
    result = {"sample_count": sum(map(len, rebuilt.values())), "maximum_profile_difference_mm": max_error,
              "signed_medians_mm": measurements,
              "scope": "Reprojected regenerated OBJ against previously registered drawing and source traces"}
    write_json(output, result)
    return result


def replay_case(case, workspace, output):
    base = workspace / "projects" / CASES[case][0] / "inspection/surface-boundaries"
    reports, objects = {}, {}

    def report(filename):
        data, reports[filename] = compare_json(base / filename, output / filename)
        return data

    def mesh(name, counts):
        objects[name] = check_obj(base / name, output / name, counts)

    def stdout_script(name, filename, *args):
        write_json(output / filename, json.loads(run(base / name, *args)))
        return report(filename)

    if case == "a4f":
        name = "a4f-covered-basic-skin.obj"
        data = stdout_script("verify-outer-panel-coverage.py", "outer-panel-coverage.json", "--obj", output / name)
        mesh(name, {"triangles": data["mesh_triangles"], "duplicate_triangles": data["duplicate_triangles"],
                    "free_edges": data["intended_free_edges"], "nonmanifold_edges": 0,
                    "triangle_count_by_group": {k: v["triangles"] for k, v in data["panel_groups"].items()}})
        for script, name, options in (
            ("verify-fuselage-sample.py", "fuselage-sample.json", ("--include-edges",)),
            ("verify-basic-shell-split.py", "basic-shell-j-sample.json", ()),
            ("verify-wing-sample.py", "wing-sample.json", ()),
        ):
            stdout_script(script, name, *options)
        profile = a4f_silhouette(base / "silhouette-comparison.json", output / "a4f-covered-basic-skin.obj",
                                 output / "silhouette-replay.json")
        return {"reports": reports, "obj": objects, "silhouette_replay": profile}

    if case == "c172p":
        run(base / "verify-panel-transfer.py", "--output", output)
        rear = report("c172p-panel-verification.json")
        mesh("c172p-aft-skin-panels.obj", {**rear, "free_edges": sum(rear["crop_boundary_edge_counts"]),
                                          "triangle_count_by_group": {k: v["triangles"] for k, v in rear["groups"].items()}})
        run(base / "verify-whole-aircraft.py", "--output", output)
        whole = report("c172p-whole-aircraft-verification.json")
        adjusted = whole["feature_width_fit"]
        mesh("c172p-whole-aircraft-trial.obj", {**adjusted, "duplicate_triangles": adjusted["duplicates"]})
        return {"reports": reports, "obj": objects, "aileron_repair": whole["aileron_free_edges"],
                "negative_control_panel_counts": [len(rear["controls"][name]["groups"]) for name in (
                    "omitted_documented_belly_splice", "forced_full_ring_at_internal_frame")]}

    run(base / "verify-j35f-transfer.py", "--output", output)
    full = report("j35f-whole-aircraft-verification.json")
    whole = full["assembly_after_local_repair"]
    mesh("j35f-whole-aircraft-trial.obj", {**whole, "duplicate_triangles": whole["duplicates"]})
    return {"reports": reports, "obj": objects, "right_inner_control_repair": full["right_inner_control_free_edges_before_after"],
            "silhouette_controls": {view: data["changed_pixels_against_source_assembly"]
                                    for view, data in full["outline_comparison"].items()}}


def review_sections(workspace, output, results):
    for case, result in results.items():
        directory, frame, models = CASES[case]
        reference = workspace / "projects" / directory / "inspection/surface-boundaries"
        for filename, title, scope in models:
            mesh = output / case / filename
            if not mesh.is_file():
                continue
            baseline = reference / filename
            same = result.get("obj", {}).get(filename, {}).get("geometry_identical", False)
            yield case, {
                "id": mesh.stem, "title": title, "scope": scope, "mesh": mesh, "frame": frame,
                "baseline": baseline if not same and baseline.is_file() else None,
                "decision": ("저장본과 좌표·면·구획이 일치해 재현 결과를 표시합니다." if same else
                             "생성 결과를 검토용으로 표시합니다. 재현 판정은 시험 요약을 확인하세요."),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=("a4f", "c172p", "j35f", "all"), default="all")
    args = parser.parse_args()
    workspace, output = args.workspace.resolve(), args.output.resolve()
    selected = ("a4f", "c172p", "j35f") if args.case == "all" else (args.case,)
    if output.exists():
        parser.error(f"Use a new output folder: {output}")
    output.mkdir(parents=True)
    results = {}
    for case in selected:
        case_dir = output / case
        case_dir.mkdir()
        try:
            results[case] = {"status": "pass", **replay_case(case, workspace, case_dir)}
        except (OSError, ValueError, KeyError) as error:
            results[case] = {"status": "fail", "reason": str(error)}
        print(f"{case}: {results[case]['status']}", flush=True)
    visual_error = None
    sections = list(review_sections(workspace, output, results))
    if sections:
        warnings = [f"{case} 재현 실패 · {result['reason']}" for case, result in results.items()
                    if result["status"] == "fail"]
        try:
            write_review(output / "review.html", [section for _, section in sections], warnings)
            for case, section in sections:
                results[case].setdefault("visual_review", []).append(f"review.html#{section['id']}")
            print(f"review: {output / 'review.html'}", flush=True)
        except (OSError, ValueError) as error:
            visual_error = str(error)
            for result in results.values():
                result["visual_review_error"] = visual_error
            print(f"review: {visual_error}", file=sys.stderr, flush=True)
    write_json(output / "replay-summary.json", results)
    return int(visual_error is not None or any(case["status"] != "pass" for case in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
