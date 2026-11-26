"""Resolve the reference pose for identified parts and select eligible mesh groups."""

from argparse import ArgumentParser
import json
from pathlib import Path

from check_reference_consistency import number


# Explicit poses outside the defaults need a request record. These are geometry
# states, so a documented partial angle can use the variable_geometry family.
POSES = {
    'control_surface': ('neutral', 'deflected'),
    'high_lift_surface': ('retracted', 'deployed'),
    'closing_panel': ('closed', 'open'),
    'stowing_surface': ('stowed', 'deployed'),
    'retractable_device': ('stowed', 'deployed'),
    'folding_surface': ('extended', 'folded'),
}
EXCLUDED = {'internal', 'temporary', 'absent'}
UNKNOWN = {'', 'unknown', 'unverified', 'unspecified', '미확인', '미정'}


def known(value):
    return isinstance(value, str) and value.strip().casefold() not in UNKNOWN


def classify_parts(inventory):
    if not isinstance(inventory, list) or not inventory:
        raise ValueError('Specify the identified exterior parts before setting the scope')
    result = {}
    for part in inventory:
        name, kind = part['id'], part['kind']
        if not known(name) or name in result:
            raise ValueError('Exterior part IDs must be known and distinct')
        pose_sensitive = kind in POSES or kind == 'variable_geometry'
        state = part.get('target_state')
        action, reason = 'include', None
        if not known(part.get('identification')) or kind == 'unclassified':
            reason = 'Identify the part and its exterior ownership from the source'
        elif kind in EXCLUDED:
            action, state = 'exclude', None
        elif kind == 'fixed_surface' or kind == 'fixed_opening':
            action, state = ('preserve_opening', 'open') if kind == 'fixed_opening' else ('include', 'fixed')
        elif kind == 'variable_geometry':
            if not known(state) or not known(part.get('state_record')):
                reason = 'Record the target setting and its reference, including its angle or size when applicable'
        elif kind in POSES:
            default, alternate = POSES[kind]
            state = default if state is None else state
            if state == alternate and not known(part.get('override_request')):
                reason = 'Record the explicit request for the alternate pose'
            elif state not in (default, alternate):
                reason = f'Use {default} or {alternate}, or record a documented variable setting'
            elif kind == 'retractable_device' and state == 'stowed':
                exposure = part.get('stowed_exposure')
                if exposure == 'hidden':
                    action = 'exclude'
                elif exposure != 'visible':
                    reason = 'Confirm if any exterior is visible when stowed and record the cover separately'
        else:
            raise ValueError(f'Unsupported exterior part kind for {name}: {kind}')
        result[name] = {'kind': kind, 'action': 'review' if reason else action, 'target_state': state,
                        'pose_sensitive': pose_sensitive, 'reason': reason}
    return result


def select_mesh_groups(parts, bodies):
    selected, rejected = [], {}
    names, covered = set(), set()
    for body in bodies:
        name, part_id = body['name'], body['part_id']
        if not known(name) or name in names or part_id not in parts:
            raise ValueError(f'Mesh group needs a unique name and identified part: {name}')
        names.add(name)
        rule = parts[part_id]
        face_scope = body.get('surface')
        expected_scope = 'opening_rim' if rule['action'] == 'preserve_opening' else 'exterior'
        reason = None
        if rule['action'] in ('exclude', 'review'):
            reason = rule['action']
        elif not known(body.get('review')) or face_scope != expected_scope:
            reason = 'surface_not_verified_in_scope'
        elif rule['pose_sensitive'] and body.get('state') != rule['target_state']:
            reason = 'pose_mismatch'
        if reason:
            rejected[name] = reason
            continue
        points, indices = body['positions'], body['indices']
        if (len(points) < 3 or not indices or len(indices) % 3
                or any(len(point) != 3 or not all(number(value) for value in point) for point in points)
                or any(type(index) is not int or not 0 <= index < len(points) for index in indices)):
            raise ValueError(f'Invalid triangle geometry for {name}')
        selected.append({'name': name, 'positions': points, 'indices': indices})
        covered.add(part_id)
    missing = [name for name, rule in parts.items() if rule['action'] == 'include' and name not in covered]
    return selected, rejected, missing


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', type=Path, required=True, help='Part array or readiness manifest')
    parser.add_argument('--output', type=Path, required=True, help='New classification report')
    parser.add_argument('--mesh', type=Path, help='Triangle groups with part and pose identification')
    parser.add_argument('--selected-mesh', type=Path, help='New generator input, written on success')
    args = parser.parse_args()
    if bool(args.mesh) != bool(args.selected_mesh):
        parser.error('Supply --mesh and --selected-mesh together')
    paths = [path for path in (args.inventory, args.output, args.mesh, args.selected_mesh) if path]
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error('Use distinct inventory, mesh and report paths')

    def read(path):
        return json.loads(path.read_text(encoding='utf-8-sig'))

    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('x', encoding='utf-8') as file:
            json.dump(value, file, indent=2, ensure_ascii=False)
            file.write('\n')

    try:
        data = read(args.inventory)
        parts = classify_parts(data['exterior_parts'] if isinstance(data, dict) else data)
        report = {'parts': parts, 'review_required': [key for key, row in parts.items() if row['action'] == 'review']}
        missing = []
        if args.mesh:
            selected, rejected, missing = select_mesh_groups(parts, read(args.mesh))
            report.update(selected_groups=[body['name'] for body in selected], rejected_groups=rejected,
                          missing_parts=missing)
        blocked = report['review_required'] or missing or (args.mesh and not selected)
        report['status'] = 'blocked' if blocked else 'ready'
        write(args.output, report)
        if args.mesh and report['status'] == 'ready':
            write(args.selected_mesh, selected)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f'Invalid exterior part input: {error}')
    return 0 if report['status'] == 'ready' else 3


if __name__ == '__main__':
    raise SystemExit(main())
