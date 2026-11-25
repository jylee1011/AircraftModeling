"""Build a self-contained, orthographic review from grouped OBJ meshes."""

import argparse
from array import array
from base64 import b64encode
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import partial
from html import escape
import math
from pathlib import Path
import struct
import zlib


WIDTH, HEIGHT = 700, 308
PALETTE = (
    (79, 133, 196), (51, 153, 140), (225, 164, 81), (152, 133, 197), (219, 130, 103),
    (96, 164, 184), (178, 145, 95), (88, 113, 164), (128, 171, 108), (179, 120, 159),
    (107, 143, 130), (229, 184, 115), (112, 144, 205), (137, 115, 147), (183, 139, 125),
    (65, 161, 175), (172, 169, 101), (127, 134, 201), (209, 148, 171), (113, 167, 150),
    (196, 139, 89), (123, 146, 168), (173, 131, 191), (73, 144, 157),
)
SEAM, FREE, MULTI = b"\x1a\x3b\x4d\xff", b"\xd6\x6c\x18\xff", b"\xb8\x24\x62\xff"
FRAMES = {"a4f": (1, 0, 2), "ac3d": (0, 2, 1), "xyz": (0, 1, 2)}
VIEWS = {
    "사선": ((.916, -.401, 0), (.133, .303, .944), (-.379, -.864, .331)),
    "측면": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),
    "평면": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "배면": ((1, 0, 0), (0, -1, 0), (0, 0, -1)),
}


def read_obj(path):
    points, faces = [], []
    group = None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        tag, _, values = line.partition(" ")
        if tag == "v":
            point = tuple(map(float, values.split()))
            if len(point) != 3 or not all(map(math.isfinite, point)):
                raise ValueError(f"Invalid point in {path.name}")
            points.append(point)
        elif tag == "g":
            group = values
        elif tag == "f":
            vertices = tuple(int(index.split("/")[0]) - 1 for index in values.split())
            if not group or len(vertices) != 3 or len(set(vertices)) != 3:
                raise ValueError(f"Invalid grouped face in {path.name}")
            if any(not 0 <= i < len(points) for i in vertices):
                raise ValueError(f"Invalid face index in {path.name}")
            faces.append((group, vertices))
    if not points or not faces:
        raise ValueError(f"No mesh found in {path.name}")
    return points, faces


@dataclass
class Mesh:
    points: list
    faces: list

    @classmethod
    def load(cls, file, frame):
        points, faces = read_obj(file)
        return cls([tuple(point[i] for i in FRAMES[frame]) for point in points], faces)

    def edges(self):
        incidence = defaultdict(list)
        for group, (a, b, c) in self.faces:
            for edge in ((a, b), (b, c), (c, a)):
                incidence[tuple(sorted(edge))].append(group)
        return {
            SEAM: [edge for edge, names in incidence.items() if len(names) == 2 and names[0] != names[1]],
            FREE: [edge for edge, names in incidence.items() if len(names) == 1],
            MULTI: [edge for edge, names in incidence.items() if len(names) > 2],
        }


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def project(meshes, view):
    raw = [[tuple(dot(point, axis) for axis in view) for point in mesh.points] for mesh in meshes]
    x, y, _ = zip(*(point for points in raw for point in points))
    xmin, xmax, ymin, ymax = min(x), max(x), min(y), max(y)
    scalar = min((WIDTH - 38) / max(xmax - xmin, 1e-12), (HEIGHT - 38) / max(ymax - ymin, 1e-12))
    cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
    return [[(WIDTH / 2 + (x - cx) * scalar, HEIGHT / 2 - (y - cy) * scalar, depth * scalar)
             for x, y, depth in points] for points in raw]


def paint(points, faces, colors):
    depth = array("d", [-math.inf]) * (WIDTH * HEIGHT)
    surface = bytearray(WIDTH * HEIGHT * 4)
    for name, (a, b, c) in faces:
        x0, y0, z0 = points[a]
        x1, y1, z1 = points[b]
        x2, y2, z2 = points[c]
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(det) < 1e-10:
            continue
        ux, uy, uz = x1 - x0, y1 - y0, z1 - z0
        vx, vy, vz = x2 - x0, y2 - y0, z2 - z0
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        light = abs((nx * -.18 - ny * .48 + nz * .86) / math.hypot(nx, ny, nz))
        rgb = bytes((*[round(v * (.74 + .25 * light)) for v in colors[name]], 255))
        for y in range(max(0, math.floor(min(y0, y1, y2))), min(HEIGHT, math.ceil(max(y0, y1, y2)))):
            row = y * WIDTH
            dy = y + .5 - y2
            by = (x2 - x1) * dy
            cy = (x0 - x2) * dy
            for x in range(max(0, math.floor(min(x0, x1, x2))), min(WIDTH, math.ceil(max(x0, x1, x2)))):
                dx = x + .5 - x2
                u = ((y1 - y2) * dx + by) / det
                v = ((y2 - y0) * dx + cy) / det
                w = 1 - u - v
                if min(u, v, w) < -1e-9:
                    continue
                pos = row + x
                near = u * z0 + v * z1 + w * z2
                if near > depth[pos]:
                    depth[pos] = near
                    surface[pos * 4:pos * 4 + 4] = rgb
    return surface, depth


def draw_edges(layer, depth, points, edges, rgba, radius):
    for a, b in edges:
        x0, y0, z0 = points[a]
        x1, y1, z1 = points[b]
        length = math.hypot(x1 - x0, y1 - y0)
        steps = max(1, math.ceil(length * 1.5))
        for i in range(steps + 1):
            t = i / steps
            x, y, z = x0 + t * (x1 - x0), y0 + t * (y1 - y0), z0 + t * (z1 - z0)
            for py in range(max(0, math.floor(y - radius)), min(HEIGHT, math.ceil(y + radius))):
                for px in range(max(0, math.floor(x - radius)), min(WIDTH, math.ceil(x + radius))):
                    pos = py * WIDTH + px
                    if (px + .5 - x)**2 + (py + .5 - y)**2 > radius**2:
                        continue
                    if math.isfinite(depth[pos]) and z + 1.6 >= depth[pos]:
                        layer[pos * 4:pos * 4 + 4] = rgba


def png_uri(pixels):
    def chunk(tag, value):
        block = tag + value
        return struct.pack(">I", len(value)) + block + struct.pack(">I", zlib.crc32(block))
    stride = WIDTH * 4
    scanlines = b"".join(b"\0" + pixels[i:i + stride] for i in range(0, len(pixels), stride))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(scanlines, 6)) + chunk(b"IEND", b""))
    return "data:image/png;base64," + b64encode(png).decode("ascii")


def picture(mesh, points, edges, colors, title):
    surface, depth = paint(points, mesh.faces, colors)
    draw_edges(surface, depth, points, edges[SEAM], SEAM, 1.1)
    diagnostics = bytearray(len(surface))
    for color in (FREE, MULTI):
        draw_edges(diagnostics, depth, points, edges[color], color, 1.6)
    caption = escape(title)
    return (f'<figure><div class="view"><img width="{WIDTH}" height="{HEIGHT}" src="{png_uri(surface)}" alt="{caption}">'
            f'<img class="diagnostics" src="{png_uri(diagnostics)}" alt="" aria-hidden="true"></div>'
            f'<figcaption>{caption}</figcaption></figure>')


def inspection(section):
    name = escape(section["title"])
    current = Mesh.load(section["mesh"], section["frame"])
    baseline = Mesh.load(section["baseline"], section["frame"]) if section.get("baseline") else None
    meshes = [baseline, current] if baseline is not None and baseline != current else [current]
    edge_sets = [mesh.edges() for mesh in meshes]
    all_groups = sorted({name for mesh in meshes for name, _ in mesh.faces})
    colors = {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(all_groups)}
    renderers = [partial(picture, mesh, edges=edges, colors=colors) for mesh, edges in zip(meshes, edge_sets)]
    compared = len(meshes) == 2
    cells = []
    for view, axes in VIEWS.items():
        projected = project(meshes, axes)
        for i, (render, points) in enumerate(zip(renderers, projected)):
            label = ("기준 · " if i == 0 else "후보 · ") if compared else ""
            cells.append(render(points, title=label + view))
    counts = Counter(g for g, _ in current.faces)
    legend = "".join(f'<li><i style="--color:rgb{colors[g]}"></i>{escape(g)} <small>{n:,}</small></li>'
                     for g, n in sorted(counts.items()))
    audits = []
    for i, (mesh, edges) in enumerate(zip(meshes, edge_sets)):
        label = ("기준 · " if i == 0 else "후보 · ") if compared else ""
        audits.append(f'<span>{label}{len(mesh.faces):,} 삼각형 · {len({g for g, _ in mesh.faces})} 구획 · '
                      f'자유 에지 {len(edges[FREE]):,} · 비다양체 에지 {len(edges[MULTI]):,}</span>')
    reason = section.get("decision", "")
    return (f'<section id="{escape(section["id"])}"><header><h2>{name}</h2><p>{escape(section["scope"])}</p>'
            f'<div class="counts">{"".join(audits)}</div>{f"<p>{escape(reason)}</p>" if reason else ""}</header>'
            f'<div class="views{" comparison" if compared else ""}">{"".join(cells)}</div>'
            f'<details><summary>현재 모델의 구획과 삼각형 수</summary><ul class="groups">{legend}</ul></details></section>')


STYLE = """
:root { color-scheme:light; font-family:system-ui,'Malgun Gothic',sans-serif; color:#1b394c; background:#f1f5f7; }
* { box-sizing:border-box; } body { max-width:1260px; margin:auto; padding:34px clamp(14px,3vw,40px); }
h1 { margin:0; font-size:clamp(27px,4.1vw,47px); letter-spacing:-.028em; } h2 { margin:0; font-size:1.45rem; }
p { margin:.45em 0; color:#506878; } a { color:#175877; text-underline-offset:3px; }
nav { display:flex; flex-wrap:wrap; gap:9px 20px; padding:14px 0 18px; }
.filter { display:inline-flex; align-items:center; gap:8px; font-size:.94rem; padding:9px 12px; border-radius:6px; background:white; border:1px solid #d5e0e5; }
input { accent-color:#1e7181; } .key { font-size:.87rem; } .free { color:#9f4509; } .multi { color:#9f2356; }
section { background:white; margin:23px 0; padding:clamp(12px,2.2vw,24px); border:1px solid #d8e3e8; border-radius:10px; }
.counts { display:flex; gap:4px 18px; flex-wrap:wrap; font-size:.91rem; font-weight:550; margin:11px 0; }
.views { display:grid; gap:12px; grid-template-columns:repeat(2,minmax(0,1fr)); }
figure { margin:0; position:relative; background:#f6f9fa; border:1px solid #e0e8ec; border-radius:6px; overflow:hidden; }
.view { position:relative; aspect-ratio:700/308; }
.view img { display:block; width:100%; height:100%; } .view .diagnostics { position:absolute; inset:0; display:none; }
body:has(#show-issues:checked) .diagnostics { display:block; }
figcaption { padding:5px 10px 7px; font-size:.89rem; color:#385469; }
details { margin-top:14px; font-size:.91rem; } summary { cursor:pointer; width:fit-content; }
.groups { display:flex; gap:5px 20px; flex-wrap:wrap; list-style:none; padding:0; }
.groups i { display:inline-block; width:.7em; height:.7em; margin-right:5px; border-radius:2px; background:var(--color); }
.groups small { color:#506878; } .failed { padding:12px; border:1px solid #e6b2a2; background:#fff7f4; }
@media(max-width:540px){ .views:not(.comparison) { grid-template-columns:1fr; } .comparison figcaption { font-size:.76rem; } }
"""


def write_review(output, sections, warnings=()):
    if not sections:
        raise ValueError("Review requires at least one generated mesh")
    panels = [inspection(section) for section in sections]
    links = "".join(f'<a href="#{escape(s["id"])}">{escape(s["title"])}</a>' for s in sections)
    failed = "".join(f'<p class="failed">{escape(warning)}</p>' for warning in warnings)
    output.write_text(
        '<!doctype html><html lang="ko"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>항공기 외피 검토</title><style>' + STYLE + '</style><body>'
        '<header><h1>항공기 외피 검토</h1><p>생성된 OBJ의 외피와 구획 경계를 네 방향에서 확인합니다.</p></header>'
        f'<nav aria-label="모델 바로가기">{links}</nav>'
        '<label class="filter"><input type="checkbox" id="show-issues">검사 에지 표시</label>'
        '<p class="key">짙은 선은 공유 구획 경계입니다. 검사 에지를 켜면 '
        '<span class="free">자유 에지</span>와 <span class="multi">비다양체 에지</span>를 표시합니다. '
        '자유 에지에는 의도된 개구와 간극이 포함될 수 있습니다.</p>'
        f'{failed}<main>{"".join(panels)}</main></body></html>\n', encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--obj", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--frame", choices=FRAMES, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--title", default="생성 외피")
    parser.add_argument("--scope", default="입력 OBJ 범위")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Output already exists: {args.output}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    write_review(args.output, [{"id": "mesh", "title": args.title, "scope": args.scope,
                               "mesh": args.obj, "frame": args.frame, "baseline": args.baseline}])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
