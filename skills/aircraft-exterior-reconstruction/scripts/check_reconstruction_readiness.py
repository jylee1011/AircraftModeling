"""Decide whether the evidence can verify each requested shape before constructing it."""

from argparse import ArgumentParser
from itertools import product
import json
from pathlib import Path

from classify_exterior_parts import classify_parts, known
from check_reference_consistency import compare, number


CONTEXT = ('variant','pose','feature','observable','location','frame','unit')
SECTION_SOURCES = {'section_drawing', 'cad_section', 'mesh_section'}
GEOMETRY_SOURCES = {'drawing', 'cad', 'mesh', 'measurement'} | SECTION_SOURCES
PHOTO_SOURCES = {'photo', 'video'}
REFERENCE_SOURCES = GEOMETRY_SOURCES | PHOTO_SOURCES
EVIDENCE_KINDS = {'geometry', 'detail'}


def classify_section_source(observation, registration, review_required):
    source_kind = observation.get('source_kind')
    if (not review_required and 'section_review' not in observation
            and (source_kind is None or isinstance(source_kind, str)
                 and source_kind in REFERENCE_SOURCES and source_kind not in SECTION_SOURCES)):
        return 'comparable', []
    if not isinstance(source_kind, str) or source_kind not in SECTION_SOURCES:
        return 'unverified_section_source', ['source_kind']
    review = observation.get('section_review', {})
    if not isinstance(review, dict):
        return 'unverified_section_source', ['section_review']
    configuration = review.get('configuration')
    if configuration == 'different' and known(review.get('configuration_record')):
        return 'configuration_difference', ['section_review.configuration']
    if configuration != 'matched' or not known(review.get('configuration_record')):
        return 'unverified_context', ['section_review.configuration']
    missing = [field for field in ('lineage_record', 'section_record') if not known(review.get(field))]
    if missing:
        return 'unverified_section_source', missing

    mode = registration.get('mode')
    fit_ids = registration.get('fit_ids', [])
    holdouts = registration.get('holdouts', [])
    if (mode not in ('native_datum', 'uniform') or not isinstance(fit_ids, list) or not fit_ids
            or not isinstance(holdouts, list) or not holdouts or not all(isinstance(row, dict) for row in holdouts)):
        return 'unverified_registration', ['section_transform_or_holdouts']
    holdout_ids = [row.get('id') for row in holdouts]
    all_ids = [*fit_ids, *holdout_ids]
    if not all(known(identifier) for identifier in all_ids) or len(set(all_ids)) != len(all_ids):
        return 'unverified_registration', ['section_fit_and_holdouts_must_be_distinct']
    for row in holdouts:
        residual, limit = row.get('residual'), row.get('limit')
        if not all(number(value) and value >= 0 for value in (residual, limit)):
            return 'unverified_registration', ['section_holdout_measurement']
    failed = [row['id'] for row in holdouts if row['residual'] > row['limit']]
    if failed:
        return 'unverified_registration', failed
    return 'comparable', []


def classify(target, observation, review_required=False, evidence_kind=None, target_states=None):
    context=observation['context']
    missing=[key for key in CONTEXT if not known(context.get(key))]
    differences=[key for key in CONTEXT if key not in missing and context[key]!=target[key]]
    if any(k in differences for k in ('variant','pose')):
        return 'configuration_difference',differences
    if any(k in differences for k in ('feature','observable','location')):
        return 'different_observable',differences
    if missing:
        return 'unverified_context',missing
    if target_states:
        actual = observation.get('part_states', {})
        if not isinstance(actual, dict):
            return 'unverified_context', ['part_states']
        unknown = [name for name in target_states if not known(actual.get(name))]
        different = [name for name, state in target_states.items()
                     if known(actual.get(name)) and actual[name] != state]
        if different:
            return 'configuration_difference', [f'part_states.{name}' for name in different]
        if unknown:
            return 'unverified_context', [f'part_states.{name}' for name in unknown]

    source_kind = observation.get('source_kind')
    if isinstance(source_kind, str) and source_kind in PHOTO_SOURCES and evidence_kind != 'detail':
        return 'detail_only_source', ['source_kind']
    if evidence_kind is not None and (not isinstance(source_kind, str) or source_kind not in REFERENCE_SOURCES):
        return 'unverified_source_kind', ['source_kind']

    registration=observation.get('registration',{})
    state, fields = classify_section_source(observation, registration, review_required)
    if state != 'comparable':
        return state, fields
    if registration.get('state')!='verified' or not known(registration.get('record')):
        differences.append('registration')
    if differences:
        return 'unverified_registration',differences
    return 'comparable',[]


def evaluate_claim(claim, target_states=None):
    target=claim['target']
    tolerance=claim['tolerance']
    review_required = claim.get('require_section_review', False)
    evidence_kind = claim.get('evidence_kind')
    if set(target)!=set(CONTEXT) or not all(known(target[k]) for k in CONTEXT):
        raise ValueError(f"Each claim needs a known physical scope: {claim['id']}")
    if not number(tolerance) or tolerance<0 or not known(claim['needed_evidence']) or not isinstance(claim['required'],bool):
        raise ValueError(f"Invalid tolerance or readiness requirement: {claim['id']}")
    if not isinstance(review_required, bool):
        raise ValueError(f"Invalid section review requirement: {claim['id']}")
    if (evidence_kind is not None and (not isinstance(evidence_kind, str) or evidence_kind not in EVIDENCE_KINDS)
            or evidence_kind == 'detail' and review_required):
        raise ValueError(f"Invalid evidence kind for the required observation: {claim['id']}")
    all_observations=claim['observations']
    if len({o['id'] for o in all_observations})!=len(all_observations):
        raise ValueError(f"Observation IDs must be distinct in {claim['id']}")
    rows=[]
    eligible=[]
    for obs in all_observations:
        roots=obs.get('roots')
        if (not all(known(obs.get(k)) for k in ('id','source')) or obs.get('role') not in ('fit','check')
                or not isinstance(roots,list) or not roots or not all(known(r) for r in roots)):
            raise ValueError(f"Record source, lineage and fit/check role in {claim['id']}")
        state, fields=classify(target,obs,review_required,evidence_kind,target_states)
        if state=='comparable':
            if not number(obs.get('value')) or not number(obs.get('uncertainty')) or obs['uncertainty']<0:
                raise ValueError(f"Comparable observation needs a numeric value and uncertainty: {obs['id']}")
            eligible.append(obs)
        rows.append({'id':obs['id'],'source':obs['source'],'status':state,'fields':fields})

    fitting=[r for r in eligible if r['role']=='fit']
    checking=[r for r in eligible if r['role']=='check']
    fit_roots={root for obs in fitting for root in obs['roots']}
    pairs=[{**compare(a,b,tolerance),'independent':fit_roots.isdisjoint(b['roots'])} for a,b in product(fitting,checking)]
    blockers=[]
    if any(pair['status']=='conflict' for pair in pairs):
        blockers.append('comparable_measurement_conflict')
    if not any(pair['independent'] for pair in pairs):
        blockers.append('missing_independent_fit_and_check')
    return {'id':claim['id'],'required':claim['required'],'target':target,'ready':not blockers,
            'blockers':blockers,'needed_evidence':claim['needed_evidence'] if blockers else None,
            'observations':rows,'compared_pairs':pairs}


def resolve_claim_scope(claims, parts):
    unresolved = [name for name, rule in parts.items() if rule['action'] == 'review']
    if unresolved:
        raise ValueError(f'Complete exterior part classification: {", ".join(unresolved)}')
    included = {name for name, rule in parts.items() if rule['action'] != 'exclude'}
    retained, excluded, covered = [], [], set()
    for claim in claims:
        names = claim.get('part_ids')
        if (not isinstance(names, list) or not names or not all(known(name) and name in parts for name in names)
                or len(names) != len(set(names))):
            raise ValueError(f'List the distinct classified part IDs for {claim["id"]}')
        in_scope = included.intersection(names)
        if in_scope and len(in_scope) != len(names):
            raise ValueError(f'Separate excluded parts from exterior observations: {claim["id"]}')
        if not in_scope:
            excluded.append(claim['id'])
            continue
        if claim['required']:
            covered.update(names)
        states = {name: parts[name]['target_state'] for name in names if parts[name]['pose_sensitive']}
        retained.append((claim, states))
    if included - covered:
        raise ValueError(f'Exterior parts lack required claims: {", ".join(sorted(included - covered))}')
    return retained, excluded


def evaluate(manifest):
    claims=manifest['claims']
    if not claims or not all(known(c.get('id')) for c in claims) or len({c['id'] for c in claims})!=len(claims):
        raise ValueError('Specify distinct claim IDs')
    part_report = {}
    if 'exterior_parts' in manifest:
        parts = classify_parts(manifest['exterior_parts'])
        retained, excluded = resolve_claim_scope(claims, parts)
        part_report = {'exterior_parts': parts, 'excluded_part_claims': excluded}
    else:
        retained = [(claim, None) for claim in claims]
    results=[evaluate_claim(claim, states) for claim, states in retained]
    blocked=[c['id'] for c in results if c['required'] and not c['ready']]
    if not any(c['required'] for c in results):
        raise ValueError('Specify the required claims for the requested model')
    return {'scope':manifest['scope'],'status':'blocked' if blocked else 'ready',
            'blocked_required_claims':blocked,'claims':results, **part_report}


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    outcome=evaluate(json.loads(args.manifest.read_text(encoding='utf-8-sig')))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8') as file:
        json.dump(outcome,file,indent=2,ensure_ascii=False)
        file.write('\n')
    print(json.dumps({'status':outcome['status'],'blocked_required_claims':outcome['blocked_required_claims']},ensure_ascii=False))
    return 0 if outcome['status']=='ready' else 3


if __name__=='__main__':
    raise SystemExit(main())
