"""Run a CAD or mesh generator only after the requested scope passes evidence review."""

from argparse import ArgumentParser, REMAINDER
import json
from pathlib import Path
import subprocess

from check_reconstruction_readiness import evaluate, known
from classify_exterior_parts import select_mesh_groups


SELECTED_MESH = '{selected_mesh}'


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--scope', required=True, help='Scope from the generation request')
    parser.add_argument('--output', type=Path, required=True, help='New readiness report path')
    parser.add_argument('--candidate-mesh', type=Path, help='Registered triangle groups with identified parts')
    parser.add_argument('--selected-mesh', type=Path, help='New filtered generator mesh path')
    parser.add_argument('command', nargs=REMAINDER, help='Generator command after --')
    args = parser.parse_args()
    if not args.command or args.command[0] != '--' or len(args.command) < 2:
        parser.error('Specify a generator command after --')
    if not known(args.scope):
        parser.error('Specify the requested generation scope')
    command = args.command[1:]
    if args.candidate_mesh or args.selected_mesh or SELECTED_MESH in command:
        if not (args.candidate_mesh and args.selected_mesh and command.count(SELECTED_MESH) == 1):
            parser.error('Supply both mesh paths and one {selected_mesh} argument to the generator')
        paths = [args.manifest, args.output, args.candidate_mesh, args.selected_mesh]
        if len({path.resolve() for path in paths}) != len(paths):
            parser.error('Use distinct manifest, mesh and report paths')

    try:
        manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
        readiness = evaluate(manifest)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f'Invalid readiness manifest: {error}')

    scope_matches = readiness['scope'] == args.scope
    authorized = scope_matches and readiness['status'] == 'ready'
    blocked_reason = None
    if not scope_matches:
        blocked_reason = 'scope_mismatch'
    elif not authorized:
        blocked_reason = 'required_evidence_unready'

    mesh_report, selected = {}, None
    if authorized and args.candidate_mesh:
        try:
            if 'exterior_parts' not in readiness:
                raise ValueError('Declare exterior_parts before filtering generator geometry')
            bodies = json.loads(args.candidate_mesh.read_text(encoding='utf-8-sig'))
            selected, rejected, missing = select_mesh_groups(readiness['exterior_parts'], bodies)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            parser.error(f'Invalid candidate mesh: {error}')
        mesh_report = {'selected_groups': [body['name'] for body in selected], 'rejected_groups': rejected,
                       'missing_parts': missing, 'selected_mesh': str(args.selected_mesh)}
        if missing or not selected:
            authorized, blocked_reason = False, 'required_exterior_geometry_unavailable'

    report = {
        'requested_scope': args.scope,
        'generation_authorized': authorized,
        'blocked_reason': blocked_reason,
        'readiness': readiness,
        **({'mesh_selection': mesh_report} if mesh_report else {}),
    }
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8') as file:
            json.dump(report, file, indent=2, ensure_ascii=False)
            file.write('\n')
    except OSError as error:
        parser.error(f'Could not write the readiness report: {error}')

    if not authorized:
        print(json.dumps({
            'status': 'blocked',
            'reason': blocked_reason,
            'blocked_required_claims': readiness['blocked_required_claims'],
        }, ensure_ascii=False))
        return 3

    try:
        if selected is not None:
            args.selected_mesh.parent.mkdir(parents=True, exist_ok=True)
            with args.selected_mesh.open('x', encoding='utf-8') as file:
                json.dump(selected, file, ensure_ascii=False)
                file.write('\n')
            command[command.index(SELECTED_MESH)] = str(args.selected_mesh.resolve())
        return subprocess.run(command, check=False).returncode
    except OSError as error:
        parser.error(f'Could not launch the generator: {error}')


if __name__ == '__main__':
    raise SystemExit(main())
