"""Compare registered front envelopes and station sections in a reopened mesh."""

from argparse import ArgumentParser
import json
import math
from pathlib import Path


KINDS = ('front_envelope', 'section_width')


def load_triangles(path, axes):
    if set(axes) != {'x', 'y', 'z'} or sorted(axes.values()) != [0, 1, 2]:
        raise ValueError('Axes must map longitudinal x, lateral y and vertical z to distinct coordinate indices')
    perm = [axes[key] for key in ('x', 'y', 'z')]
    bodies = json.loads(path.read_text(encoding='utf-8-sig'))
    grouped = {}
    for body in bodies:
        name = body['name']
        ids = body['indices']
        if name in grouped or len(ids) % 3 or not ids:
            raise ValueError(f'Invalid triangle mesh for {name}')
        points = [tuple(p[i] for i in perm) for p in body['positions']]
        if any(not isinstance(i, int) or not 0 <= i < len(points) for i in ids):
            raise ValueError(f'Invalid triangle index for {name}')
        if any(not math.isfinite(v) for p in points for v in p):
            raise ValueError(f'Invalid coordinate for {name}')
        grouped[name] = [tuple(points[j] for j in ids[i:i+3]) for i in range(0,len(ids),3)]
    if not grouped:
        raise ValueError('No reopened mesh bodies')
    return grouped


def plane_hits(points, axis, at):
    hits = set()
    for a,b in zip(points,points[1:] + points[:1]):
        da,db = a[axis]-at,b[axis]-at
        if abs(da)<=1e-9:
            hits.add(a)
        if abs(db)<=1e-9:
            hits.add(b)
        if (da<0<db or db<0<da) and min(abs(da),abs(db))>1e-9:
            t = da/(da-db)
            hits.add(tuple(u+t*(v-u) for u,v in zip(a,b)))
    return tuple(sorted(hits))


def measured_width(groups, sample):
    selected = sample.get('bodies', list(groups))
    if not selected or any(name not in groups for name in selected):
        return None
    lateral = []
    for name in selected:
        for tri in groups[name]:
            if sample['kind']=='section_width':
                tri = plane_hits(tri,0,sample['x_mm'])
            if tri:
                lateral.extend(p[1] for p in plane_hits(tri,2,sample['z_mm']))
    return max(lateral)-min(lateral) if len(lateral)>=2 and max(lateral)>min(lateral) else None


def evaluate(groups, evidence):
    required = set(evidence['required_kinds'])
    if not required or not required.issubset(KINDS):
        raise ValueError('Specify the required front_envelope or section_width checks for the scope')
    rows = []
    for ref in evidence['samples']:
        kind = ref['kind']
        lower,upper = ref['accepted_width_mm']
        coords = [ref['z_mm']] + ([ref['x_mm']] if kind=='section_width' else [])
        if (kind not in KINDS or not ref['source'] or not ref['id'] or not 0<=lower<upper
                or not all(map(math.isfinite,[lower,upper,*coords]))):
            raise ValueError(f'Invalid shape evidence: {ref}')
        value = measured_width(groups,ref)
        status = 'unverified' if value is None else 'pass' if lower<=value<=upper else 'fail'
        rows.append({**ref,'model_width_mm':value,'status':status})
    if len({r['id'] for r in rows})!=len(rows):
        raise ValueError('Each source witness must have a distinct identifier')
    by_kind = {}
    for kind in KINDS:
        statuses = {row['status'] for row in rows if row['kind']==kind}
        if 'fail' in statuses:
            by_kind[kind]='fail'
        elif not statuses:
            by_kind[kind]='unverified' if kind in required else 'outside_scope'
        elif 'unverified' in statuses:
            by_kind[kind]='unverified'
        else:
            by_kind[kind]='pass'
    values = set(by_kind.values())
    status = 'fail' if 'fail' in values else 'unverified' if 'unverified' in values else 'pass'
    return {'shape_status':status,'scope':evidence['scope'],'required_kinds':sorted(required),'checks':by_kind,'samples':rows}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--mesh',type=Path,required=True)
    parser.add_argument('--evidence',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    evidence = json.loads(args.evidence.read_text(encoding='utf-8-sig'))
    if evidence.get('unit')!='mm':
        raise ValueError('Register the source and mesh in millimetres before auditing')
    result = evaluate(load_triangles(args.mesh,evidence['axes']),evidence)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as out:
        json.dump(result,out,indent=2,ensure_ascii=False)
        out.write('\n')
    print(json.dumps({'shape_status':result['shape_status'],'checks':result['checks']},ensure_ascii=False))
    return {'pass':0,'fail':2,'unverified':3}[result['shape_status']]


if __name__=='__main__':
    raise SystemExit(main())
