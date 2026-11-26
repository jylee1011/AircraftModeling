from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'skills/aircraft-exterior-reconstruction/scripts'))
from check_reconstruction_readiness import evaluate


TARGET={'variant':'Display A','pose':'closed hatch','feature':'upper hull','observable':'section width',
        'location':'X10 Z8','frame':'display axes','unit':'mm'}


def observation(name, roots, role, value, **changes):
    return {'id':name,'roots':roots,'source':name,'role':role,'value':value,'uncertainty':.2,
            'context':{**TARGET,**changes},'registration':{'state':'verified','record':'registered section and witness'}}


FIT=observation('drawing-a',['A'],'fit',20)
CHECK=observation('survey-b',['B'],'check',20.1)


def reviewed_section(kind):
    source = deepcopy(FIT)
    source['source_kind'] = kind
    source['section_review'] = {'configuration': 'matched', 'configuration_record': 'drawing revision A',
                                'lineage_record': 'root A', 'section_record': 'outer hull at X10 Z8'}
    source['registration'].update(mode='uniform', fit_ids=['nose', 'aft'],
                                  holdouts=[{'id': 'nearby section datum', 'residual': .2, 'limit': .4}])
    return source


def manifest_for(*observations, require_section_review=False):
    return {'scope':'Closed display body','claims':[{'id':'upper section','required':True,'tolerance':.2,
            'target':TARGET,'observations':list(observations),'needed_evidence':'Registered independent section at X10 Z8',
            'require_section_review':require_section_review}]}


def run(*observations, require_section_review=False):
    return evaluate(manifest_for(*observations, require_section_review=require_section_review))


class ReconstructionReadinessTest(unittest.TestCase):
    def test_independent_aligned_fit_and_check(self):
        self.assertEqual(run(FIT,CHECK)['status'],'ready')

    def test_different_pose_is_neither_added_nor_numeric_conflict(self):
        alternate=observation('hatch open',['C'],'check',38,pose='open hatch')
        blocked=run(FIT,alternate)
        report=blocked['claims'][0]
        self.assertEqual(blocked['status'],'blocked')
        self.assertEqual(report['observations'][1]['status'],'configuration_difference')
        self.assertEqual(report['compared_pairs'],[])
        self.assertEqual(run(FIT,CHECK,alternate)['status'],'ready')

    def test_like_for_like_difference_is_measurement_conflict(self):
        wrong=observation('second closed sample',['C'],'check',38)
        claim=run(FIT,CHECK,wrong)['claims'][0]
        self.assertIn('comparable_measurement_conflict',claim['blockers'])

    def test_front_projection_does_not_supply_section(self):
        front=observation('front drawing',['B'],'check',20,observable='front envelope',location='Z8')
        report=run(FIT,front)['claims'][0]
        self.assertFalse(report['ready'])
        self.assertEqual(report['observations'][1]['status'],'different_observable')
        self.assertIn('X10 Z8',report['needed_evidence'])

    def test_held_out_input_must_be_independent_of_all_fit_sources(self):
        fit2=observation('combined fit',['B','C'],'fit',20)
        self.assertEqual(run(FIT,fit2,CHECK)['status'],'blocked')

    def test_unknown_context_and_missing_registration_do_not_enter_comparison(self):
        unknown=observation('unknown pose',['C'],'check',25,pose='unknown')
        shifted=deepcopy(CHECK)
        shifted['registration']['state']='pending'
        report=run(FIT,unknown,shifted)['claims'][0]
        self.assertEqual([r['status'] for r in report['observations']],
                         ['comparable','unverified_context','unverified_registration'])
        self.assertEqual(report['compared_pairs'],[])

    def test_each_reviewed_section_source_can_pair_with_independent_observation(self):
        for source_kind in ('section_drawing', 'cad_section', 'mesh_section'):
            with self.subTest(source_kind=source_kind):
                check = {**reviewed_section('section_drawing'), 'id': 'check', 'roots': ['B'], 'role': 'check'}
                self.assertEqual(run(reviewed_section(source_kind), check, require_section_review=True)['status'], 'ready')

    def test_required_section_review_rejects_unmarked_value(self):
        claim = run(reviewed_section('cad_section'), CHECK, require_section_review=True)['claims'][0]
        self.assertEqual(claim['observations'][1]['status'], 'unverified_section_source')
        self.assertFalse(claim['ready'])

    def test_matching_section_from_same_lineage_does_not_verify(self):
        fit = reviewed_section('cad_section')
        check = {**reviewed_section('mesh_section'), 'id': 'tessellated CAD', 'role': 'check'}
        claim = run(fit, check)['claims'][0]
        self.assertFalse(claim['ready'])
        self.assertFalse(claim['compared_pairs'][0]['independent'])

    def test_known_modification_with_same_variant_label_is_excluded(self):
        source = reviewed_section('mesh_section')
        source['section_review'].update(configuration='different', configuration_record='modified wing root')
        source['registration']['state'] = 'pending'
        claim = run(source, CHECK)['claims'][0]
        self.assertEqual(claim['observations'][0]['status'], 'configuration_difference')
        self.assertEqual(claim['compared_pairs'], [])

    def test_missing_lineage_or_outer_section_trace_blocks_admission(self):
        for field in ('lineage_record', 'section_record'):
            source = reviewed_section('mesh_section')
            del source['section_review'][field]
            result = run(source, CHECK)['claims'][0]
            self.assertEqual(result['observations'][0]['status'], 'unverified_section_source')
            self.assertFalse(result['ready'])

    def test_registration_rejects_reused_anchor_failed_witness_and_local_resize(self):
        for change in ({'fit_ids': ['nearby section datum']},
                       {'holdouts': [{'id': 'nearby section datum', 'residual': .8, 'limit': .4}]},
                       {'mode': 'per_section_width'}, {'holdouts': []}):
            source = reviewed_section('cad_section')
            source['registration'].update(change)
            claim = run(source, CHECK)['claims'][0]
            self.assertEqual(claim['observations'][0]['status'], 'unverified_registration')
            self.assertEqual(claim['compared_pairs'], [])

    def test_photos_cannot_supply_a_shape_check_even_with_verified_registration(self):
        drawing = reviewed_section('section_drawing')
        photo = {**CHECK, 'source_kind': 'photo'}
        manifest = manifest_for(drawing, photo, require_section_review=True)
        manifest['claims'][0]['evidence_kind'] = 'geometry'
        report = evaluate(manifest)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['claims'][0]['observations'][1]['status'], 'detail_only_source')
        self.assertFalse(report['claims'][0]['compared_pairs'])

        mesh = {**reviewed_section('mesh_section'), 'id': 'survey', 'source': 'exterior survey',
                'roots': ['B'], 'role': 'check'}
        manifest['claims'][0]['observations'][1] = mesh
        self.assertEqual(evaluate(manifest)['status'], 'ready')

    def test_separately_sourced_photos_can_confirm_a_visible_detail(self):
        fit = observation('photo-a', ['A'], 'fit', 1, observable='access panel visible', unit='binary')
        check = observation('photo-b', ['B'], 'check', 1, observable='access panel visible', unit='binary')
        manifest = manifest_for({**fit, 'source_kind': 'photo'}, {**check, 'source_kind': 'video'})
        manifest['claims'][0].update(evidence_kind='detail', target=fit['context'])
        self.assertEqual(evaluate(manifest)['status'], 'ready')

    def test_new_geometry_items_require_a_declared_source_kind(self):
        manifest = manifest_for({**FIT, 'source_kind': 'drawing'}, CHECK)
        manifest['claims'][0]['evidence_kind'] = 'geometry'
        report = evaluate(manifest)
        self.assertEqual(report['status'], 'blocked')
        self.assertEqual(report['claims'][0]['observations'][1]['status'], 'unverified_source_kind')


class ReadyGenerationTest(unittest.TestCase):
    def test_checks_scope_and_evidence_before_invoking_generator(self):
        script = Path(sys.path[0]) / 'run_ready_generation.py'
        cases = (
            ('independent evidence missing', manifest_for(FIT), 'Closed display body', 3,
             'required_evidence_unready'),
            ('different scope', manifest_for(FIT, CHECK), 'Different display body', 3, 'scope_mismatch'),
            ('ready', manifest_for(FIT, CHECK), 'Closed display body', 0, None),
            ('missing manifest', None, 'Closed display body', 2, None),
        )
        for name, manifest, scope, expected_exit, reason in cases:
            with self.subTest(case=name), TemporaryDirectory() as temporary:
                root = Path(temporary)
                manifest_path = root / 'evidence.json'
                report_path = root / 'preflight.json'
                marker = root / 'generator-output.txt'
                if manifest is not None:
                    manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
                result = subprocess.run([
                    sys.executable, '-B', str(script), '--manifest', str(manifest_path),
                    '--scope', scope, '--output', str(report_path), '--',
                    sys.executable, '-c',
                    'from pathlib import Path; import sys; '
                    'assert Path(sys.argv[1]).is_file(); Path(sys.argv[2]).touch()',
                    str(report_path), str(marker),
                ], capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, expected_exit, result.stderr)
                self.assertEqual(marker.exists(), expected_exit == 0)
                self.assertEqual(report_path.exists(), manifest is not None)
                if manifest is not None:
                    report = json.loads(report_path.read_text(encoding='utf-8'))
                    self.assertEqual(report['generation_authorized'], expected_exit == 0)
                    self.assertEqual(report['blocked_reason'], reason)


if __name__=='__main__':
    unittest.main()
