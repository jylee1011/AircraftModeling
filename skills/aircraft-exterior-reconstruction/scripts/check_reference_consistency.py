"""Check introduced values and measurements reused across source revisions."""

from argparse import ArgumentParser
from itertools import product
import json
import math
from pathlib import Path


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def status(results, *, missing='unverified'):
    if any(row['status']=='conflict' for row in results):
        return 'conflict'
    return 'pass' if results else missing


def compare(left, right, tolerance):
    limit=tolerance+left['uncertainty']+right['uncertainty']
    difference=abs(left['value']-right['value'])
    return {'left':left['id'],'right':right['id'],'difference':difference,'allowed_difference':limit,
            'status':'pass' if difference<=limit+1e-12 else 'conflict'}


def evaluate_quantity(item):
    name, unit, tolerance = item['id'], item['unit'], item['tolerance']
    if not name or not unit or not number(tolerance) or tolerance<0:
        raise ValueError(f'Invalid quantity or tolerance: {name}')
    observations=item['observations']
    for row in observations:
        if (not row['id'] or not row['source'] or not row['root'] or row['stage'] not in ('existing','incoming')
                or not number(row['value']) or not number(row['uncertainty']) or row['uncertainty']<0):
            raise ValueError(f'Invalid observation for {name}: {row}')
    if len({r['id'] for r in observations})!=len(observations):
        raise ValueError(f'Observation IDs must be unique within {name}')
    existing=[r for r in observations if r['stage']=='existing']
    incoming=[r for r in observations if r['stage']=='incoming']
    compared=[{**compare(a,b,tolerance),'independent_roots':a['root']!=b['root']}
              for a,b in product(existing,incoming)]
    later=status(compared,missing='unverified' if incoming else 'outside_scope')
    adopted=item.get('introduced')
    checks=[]
    if adopted is None:
        validation='outside_scope'
    else:
        if not adopted['basis'] or not number(adopted['value']) or not isinstance(adopted['basis_roots'], list):
            raise ValueError(f'Invalid introduced value for {name}')
        model={'id':'introduced','value':adopted['value'],'uncertainty':0.}
        checks=[{**compare(model,r,tolerance),'independent_of_input':r['root'] not in adopted['basis_roots']}
                for r in observations]
        validation=status([c for c in checks if c['independent_of_input'] or c['status']=='conflict'])
    flags={validation,later}
    if 'conflict' in flags:
        result='conflict'
    elif 'unverified' in flags:
        result='unverified'
    elif 'pass' in flags:
        result='pass'
    else:
        result='unverified'
    return {'id':name,'unit':unit,'status':result,'introduced_status':validation,
            'later_consistency':later,'introduced_checks':checks,'cross_revision_checks':compared,
            'affected_outputs_to_review':item.get('dependents',[]) if result!='pass' else []}


def evaluate(manifest):
    quantities=manifest['quantities']
    if not quantities or len({r['id'] for r in quantities})!=len(quantities):
        raise ValueError('Provide distinct quantity IDs')
    results=[evaluate_quantity(r) for r in quantities]
    states={r['status'] for r in results}
    overall='conflict' if 'conflict' in states else 'unverified' if 'unverified' in states else 'pass'
    return {'scope':manifest['scope'],'status':overall,'quantities':results}


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    a=parser.parse_args()
    report=evaluate(json.loads(a.manifest.read_text(encoding='utf-8-sig')))
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    print(json.dumps({'status':report['status'],'quantities':{q['id']:q['status'] for q in report['quantities']}},ensure_ascii=False))
    return {'pass':0,'conflict':2,'unverified':3}[report['status']]


if __name__=='__main__':
    raise SystemExit(main())
