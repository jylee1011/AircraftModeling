from pathlib import Path
import runpy
import unittest


CHECK = runpy.run_path(str(Path(__file__).resolve().parents[1] /
    'skills/aircraft-exterior-reconstruction/scripts/check_reference_consistency.py'))
BASE = {'id':'crown-width','unit':'mm','tolerance':2,
        'introduced':{'value':20,'basis':'interpolated from original','basis_roots':['drawing-a']},
        'dependents':['section a','loft b']}


def observation(name, root, stage, value):
    return {'id':name,'root':root,'stage':stage,'value':value,'uncertainty':1,'source':name}


class ConsistencyTest(unittest.TestCase):
    def check(self, *observations):
        return CHECK['evaluate_quantity']({**BASE,'observations':list(observations)})

    def test_consistent_incoming_checks_assumption_and_old_data(self):
        r=self.check(observation('old','drawing-a','existing',19),
                     observation('new','drawing-b','incoming',21))
        self.assertEqual((r['status'],r['introduced_status'],r['later_consistency']),('pass','pass','pass'))

    def test_reprocessed_original_is_not_independent(self):
        r=self.check(observation('old','drawing-a','existing',19),
                     observation('rescan','drawing-a','incoming',21))
        self.assertEqual((r['introduced_status'],r['later_consistency']),('unverified','pass'))

    def test_incoming_conflict_flags_dependent_features(self):
        r=self.check(observation('old','drawing-a','existing',19),
                     observation('new','drawing-b','incoming',30))
        self.assertEqual(r['later_consistency'],'conflict')
        self.assertEqual(r['affected_outputs_to_review'],['section a','loft b'])

    def test_assumption_can_conflict_even_when_sources_agree(self):
        r=self.check(observation('old','drawing-a','existing',10),
                     observation('new','drawing-b','incoming',11))
        self.assertEqual((r['introduced_status'],r['later_consistency']),('conflict','pass'))

    def test_missing_station_evidence_remains_unverified(self):
        self.assertEqual(self.check()['status'],'unverified')


if __name__=='__main__':
    unittest.main()
