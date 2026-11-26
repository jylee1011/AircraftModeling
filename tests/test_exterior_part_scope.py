from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from test_reconstruction_readiness import CHECK, FIT, manifest_for
from audit_evidence_recovery import evaluate_recovery
from check_reconstruction_readiness import evaluate
from classify_exterior_parts import classify_parts


def part(name, kind, **records):
    return {'id': name, 'kind': kind, 'identification': f'Confirmed {name} in the test part sheet', **records}


def group(name, owner, state, surface='exterior'):
    return dict(name=name, part_id=owner, state=state, surface=surface, review='Identified faces and pose in test sheet',
                positions=[[0, 0, 0], [1, 0, 0], [0, 1, 0]], indices=[0, 1, 2])


def closed_hatch_scope():
    fit, check = ({**row, 'part_states': {'hatch': 'closed'}} for row in (FIT, CHECK))
    manifest = manifest_for(fit, check)
    claim = manifest['claims'][0]
    claim.update(id='closed hatch exterior', part_ids=['hatch'])
    manifest['claims'].append({**claim, 'id': 'extended landing gear', 'part_ids': ['gear'], 'observations': []})
    manifest['exterior_parts'] = [part('hatch', 'closing_panel'),
                                  part('gear', 'retractable_device', stowed_exposure='hidden')]
    return manifest


class ExteriorPartScopeTest(unittest.TestCase):
    def test_geometry_roles_distinguish_closing_stowing_and_flight_positions(self):
        rules = classify_parts([
            part('rudder', 'control_surface'), part('slat', 'high_lift_surface'),
            part('reverser', 'stowing_surface'), part('tip', 'folding_surface'),
            part('hook', 'retractable_device', stowed_exposure='visible'),
            part('intake', 'fixed_opening'), part('duct', 'internal'),
            part('pitot_cover', 'temporary'), part('unfitted_panel', 'absent'),
            part('unlocated_part', 'unclassified'), part('nozzle_unconfirmed', 'variable_geometry'),
            part('nozzle', 'variable_geometry', target_state='surveyed opening A', state_record='nozzle outline witness'),
            part('door_unrequested', 'closing_panel', target_state='open'),
            part('door_requested', 'closing_panel', target_state='open', override_request='Open cargo display'),
        ])
        for name, state in {'rudder': 'neutral', 'slat': 'retracted', 'reverser': 'stowed', 'tip': 'extended',
                            'hook': 'stowed', 'nozzle': 'surveyed opening A', 'door_requested': 'open'}.items():
            with self.subTest(name=name):
                self.assertEqual((rules[name]['action'], rules[name]['target_state']), ('include', state))
        self.assertEqual(rules['intake']['action'], 'preserve_opening')
        for name in ('duct', 'pitot_cover', 'unfitted_panel'):
            self.assertEqual(rules[name]['action'], 'exclude')
        for name in ('unlocated_part', 'nozzle_unconfirmed', 'door_unrequested'):
            self.assertEqual(rules[name]['action'], 'review')

    def test_evidence_excludes_gear_and_rejects_an_open_hatch_without_numeric_conflict(self):
        ready = closed_hatch_scope()
        self.assertEqual(evaluate(ready)['status'], 'ready')
        alternate = deepcopy(ready)
        alternate['claims'][0]['observations'][1].update(value=40, part_states={'hatch': 'open'})
        report = evaluate(alternate)
        self.assertEqual(report['excluded_part_claims'], ['extended landing gear'])
        self.assertEqual(report['blocked_required_claims'], ['closed hatch exterior'])
        self.assertEqual(report['claims'][0]['observations'][1]['status'], 'configuration_difference')
        self.assertFalse(report['claims'][0]['compared_pairs'])
        del alternate['claims'][0]['observations'][1]['part_states']
        self.assertEqual(evaluate(alternate)['claims'][0]['observations'][1]['status'], 'unverified_context')
        self.assertEqual(evaluate_recovery(alternate, ready)['required']['closed'], 1)

    def test_mixed_claim_and_mid_recovery_scope_change_are_rejected(self):
        baseline = closed_hatch_scope()
        changed = deepcopy(baseline)
        changed['claims'][0]['part_ids'].append('gear')
        with self.assertRaisesRegex(ValueError, 'Separate excluded parts'):
            evaluate(changed)
        changed = deepcopy(baseline)
        changed['exterior_parts'][1]['stowed_exposure'] = 'visible'
        with self.assertRaisesRegex(ValueError, 'same scope'):
            evaluate_recovery(baseline, changed)

    def test_generator_receives_only_correct_pose_and_permitted_outer_groups(self):
        manifest = closed_hatch_scope()
        manifest['exterior_parts'].append(part('intake', 'fixed_opening'))
        manifest['claims'][0]['part_ids'].append('intake')
        candidates = [group('closed skin', 'hatch', 'closed'), group('open panel', 'hatch', 'open'),
                      group('inner panel', 'hatch', 'closed', 'interior'), group('wheels', 'gear', 'deployed'),
                      group('lip', 'intake', 'open', 'opening_rim'), group('cap', 'intake', 'fixed')]
        for usable, returncode in ((candidates, 0), (candidates[1:], 3)):
            with self.subTest(returncode=returncode), TemporaryDirectory() as tmp:
                root = Path(tmp)
                evidence, mesh, report, selected = [root / name for name in ('input', 'mesh', 'report', 'selected')]
                evidence.write_text(json.dumps(manifest), encoding='utf-8')
                mesh.write_text(json.dumps(usable), encoding='utf-8')
                result = subprocess.run([
                    sys.executable, '-B', str(Path(sys.path[0]) / 'run_ready_generation.py'),
                    '--manifest', str(evidence), '--scope', manifest['scope'], '--output', str(report),
                    '--candidate-mesh', str(mesh), '--selected-mesh', str(selected), '--', sys.executable, '-B', '-c',
                    'import json, sys; data=json.load(open(sys.argv[1], encoding="utf-8")); '
                    'assert [r["name"] for r in data] == ["closed skin", "lip"]', '{selected_mesh}',
                ], capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, returncode, result.stderr)
                self.assertEqual(selected.exists(), returncode == 0)
                outcome = json.loads(report.read_text(encoding='utf-8'))
                self.assertEqual(outcome['generation_authorized'], returncode == 0)
                self.assertEqual(outcome['mesh_selection']['missing_parts'], [] if returncode == 0 else ['hatch'])
                self.assertEqual(outcome['mesh_selection']['rejected_groups']['wheels'], 'exclude')


if __name__ == '__main__':
    unittest.main()
