"""Keep the same top and side projections while changing upper fuselage width."""

from pathlib import Path
import runpy
import unittest


CHECK = runpy.run_path(str(Path(__file__).resolve().parents[1] /
    'skills/aircraft-exterior-reconstruction/scripts/check_shape_evidence.py'))


def display_mesh(shoulder):
    landing = [(0,-6,0),(0,6,0),(0,6,shoulder),(0,2,10),(0,-2,10),(0,-6,shoulder)]
    upper = [(20,y,z) for _,y,z in landing]
    triangles = []
    for i in range(6):
        j = (i+1)%6
        triangles.extend(((landing[i],landing[j],upper[j]),(landing[i],upper[j],upper[i])))
    for ring in (landing,upper):
        triangles.extend((ring[0],ring[i],ring[i+1]) for i in range(1,5))
    return {'display fuselage':triangles}


def envelope(groups):
    points = [p for ts in groups.values() for tri in ts for p in tri]
    return tuple((min(p[i] for p in points),max(p[i] for p in points)) for i in range(3))


FRONT = {'id':'front-z8','kind':'front_envelope','z_mm':8,'accepted_width_mm':[6.5,6.8],'source':'synthetic reference'}
SECTION = {**FRONT,'id':'section-x10-z8','kind':'section_width','x_mm':10}
EVIDENCE = {'scope':'Synthetic upper hull regression','required_kinds':['front_envelope','section_width']}


class ShapeEvidenceTest(unittest.TestCase):
    def test_equal_plan_and_side_reject_wide_shoulder(self):
        normal,broad = display_mesh(4),display_mesh(8)
        # Both are extrusions. Identical envelope means identical rectangular plan and side silhouettes.
        self.assertEqual(envelope(normal),envelope(broad))
        inputs = {**EVIDENCE,'samples':[FRONT,SECTION]}
        self.assertEqual(CHECK['evaluate'](normal,inputs)['shape_status'],'pass')
        report = CHECK['evaluate'](broad,inputs)
        self.assertEqual(report['shape_status'],'fail')
        self.assertEqual(report['checks'],{'front_envelope':'fail','section_width':'fail'})
        self.assertAlmostEqual(report['samples'][0]['model_width_mm'],12)

    def test_front_does_not_stand_in_for_a_section(self):
        report = CHECK['evaluate'](display_mesh(4),{**EVIDENCE,'samples':[FRONT]})
        self.assertEqual(report['shape_status'],'unverified')
        self.assertEqual(report['checks']['section_width'],'unverified')

    def test_unavailable_mesh_station_is_unverified(self):
        report = CHECK['evaluate'](display_mesh(4),{**EVIDENCE,'samples':[FRONT,{**SECTION,'x_mm':30}]})
        self.assertEqual(report['checks']['section_width'],'unverified')


if __name__=='__main__':
    unittest.main()
