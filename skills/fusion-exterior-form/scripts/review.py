"""Render the mesh and native edge strokes extracted from a reopened Fusion archive."""

import argparse
from base64 import b64decode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import runpy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    default = Path(__file__).resolve().parents[2] / "aircraft-exterior-reconstruction/scripts/render_review.py"
    parser.add_argument("--renderer", type=Path, default=default)
    args = parser.parse_args()
    folder = args.run
    report = json.loads((folder / "validation.json").read_text(encoding="utf-8"))
    if report["status"] != "pass" or sha256((folder / "exterior-form.f3d").read_bytes()).hexdigest() != report["archive_sha256"]:
        raise ValueError("Review requires the exact tested Fusion archive")
    geometry = (folder / "reopened-geometry.json").read_bytes()
    if sha256(geometry).hexdigest() != report["review_geometry_sha256"]:
        raise ValueError("Reopened geometry does not match the source test")
    data = json.loads(geometry)
    render = runpy.run_path(str(args.renderer))
    names = sorted({label for label, _ in data["faces"]})
    if report.get("groups") and set(names) != set(report["groups"]):
        raise ValueError("The review is missing native panel geometry")
    xyz = data["points"]
    strokes = {}
    for key in ("shared_edges", "outlet_edges"):
        edges = strokes[key] = []
        for curve in data[key]:
            start = len(xyz)
            xyz.extend(curve)
            edges.extend((i, i + 1) for i in range(start, len(xyz) - 1))
    mesh = render["Mesh"]([(y, x, z) for x, y, z in xyz], data["faces"])
    palette = render["PALETTE"]
    colors = {label: palette[i % len(palette)] for i, label in enumerate(names)}
    tiles = []
    for view, filename in zip(render["VIEWS"], ("oblique", "side", "plan", "belly"), strict=True):
        projected, = render["project"]([mesh], render["VIEWS"][view])
        pixels, depth = render["paint"](projected, mesh.faces, colors)
        if sum(value > 0 for value in pixels[3::4]) < 1000:
            raise ValueError(f"The reopened geometry is not visible in {view}")
        render["draw_edges"](pixels, depth, projected, strokes["shared_edges"], render["SEAM"], 1.25)
        render["draw_edges"](pixels, depth, projected, strokes["outlet_edges"], render["FREE"], 1.35)
        uri = render["png_uri"](pixels)
        (folder / (filename + ".png")).write_bytes(b64decode(uri.split(",", 1)[1]))
        tiles.append(f'<figure><img src="{uri}" alt="{escape(view)}"><figcaption>{escape(view)}</figcaption></figure>')
    before, after = report["before"], report["reopened_shell"]
    forms = report["after_reopen"]["native_form_features"]
    legend = ' '.join(f'<li><i style="--color:rgb{colors[label]}"></i>{escape(label)}</li>' for label in names)
    output = ('<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
              '<title>Fusion 360 Form 검토</title><style>' + render["STYLE"] +
              'figure img{width:100%;display:block}</style><body><header><h1>Fusion 360 Form 검토</h1>'
              '<p>재열기한 F3D의 BRep 면과 실제 에지를 표시합니다. 짙은 선은 다른 구획이 맞닿은 에지이고, 주황색은 열어 둔 둘레입니다.</p></header>'
              f'<section><h2>{escape(report.get("display_name", "등록 외피 재구성"))}</h2><p>{forms}개 Form · {len(names)}개 구획 · {after["faces"]}개 BRep 면 · '
              f'의도하지 않은 열린 에지 {after["unexpected_free_edges"]}개</p><p>분할 전후 면적 변화 '
              f'{abs(after["area_mm2"]-before["area_mm2"]):.3f} mm²</p><div class="views">{"".join(tiles)}</div>'
              f'<details><summary>면 구획 이름</summary><ul class="groups">{legend}</ul></details></section></body></html>')
    (folder / "review.html").write_text(output, encoding="utf-8")
    print(folder / "review.html")


if __name__ == "__main__":
    main()
