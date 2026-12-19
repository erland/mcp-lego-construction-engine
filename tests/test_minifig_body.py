"""Standard rigid body interfaces, actual digital placement and negatives."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect.vec import rotation_about
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.coverage import analyze_coverage


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MinifigBodyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.m = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_build_figure_and_accessories(self):
        for torso in ('76382','76382pnf'):
            with self.subTest(torso=torso):
                e = Engine(self.m)
                model = e.create_model()['model_id']
                anchor = e.seed_part(model,0,'3023')['instance_id']
                for rev,part,pos,check in (
                    (1,'73200b-f1',(0,-40,1.25),'stud_contact'),
                    (2,torso,(0,-72,1.25),'minifig_hip_contact'),
                    (3,'3626c',(0,-96,1.25),'minifig_neck_contact'),
                    (4,'11303',(0,-96,1.25),'stud_contact')):
                    r = e.find_placements(model,rev,part,anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                    self.assertEqual(len(r['candidates']),1,r)
                    self.assertEqual(r['candidates'][0]['checks'][check],'verified')
                    self.assertFalse(e.diagnose_placement(model,rev,part,anchor_id=anchor,
                        position_ldu=(pos[0]+1,pos[1],pos[2]))['valid'])
                    if rev == 2:
                        self.assertFalse(e.diagnose_placement(model,rev,part,anchor_id=anchor,
                            position_ldu=pos,rotation_ldraw=rotation_about((0,1,0),1))['valid'])
                    anchor = e.add_part(model,rev,r['candidates'][0]['placement_id'])['instance_id']
                    if rev == 2:
                        body = anchor
                r = e.find_placements(model,5,'60849',anchor_id=body)
                self.assertTrue(r['candidates'],r)
                c = r['candidates'][0]
                self.assertEqual(c['checks']['clip_contact'],'verified')
                e.add_part(model,5,c['placement_id'])
                self.assertIn(body,e.inspect_model(model)['pieces'][-1]['contacts'])

    def test_body_ports_remain_distinct(self):
        m=self.m
        self.assertEqual(set(m.capabilities('973')),{'minifig_neck','minifig_waist_socket'})
        self.assertEqual(set(m.capabilities('73200b-f1')),
                         {'minifig_hip','underside_stud_socket','side_stud_socket'})
        self.assertEqual(len([c for c in m.info('76382').connectors if c.kind=='clip']),2)
        self.assertIsNone(m.catalog_part('3815c01')) # obsolete, not an exact modern identity
        e=Engine(m); model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'73200b-f1')['instance_id']
        r=e.find_placements(model,1,'3024',anchor_id=anchor,side_studs_only=True)
        self.assertTrue(r['candidates'],r)
        self.assertEqual(r['candidates'][0]['checks']['side_stud_contact'],'verified')
        e.add_part(model,1,r['candidates'][0]['placement_id'])
        e=Engine(m); model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'3815b')['instance_id']
        self.assertFalse(e.find_placements(model,1,'3024',anchor_id=anchor)['candidates'])
        e=Engine(m); model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'973')['instance_id']
        self.assertFalse(e.find_placements(model,1,'3024',anchor_id=anchor)['candidates'])

    def test_grip_angle_and_collision_negative(self):
        e=Engine(self.m); model=e.create_model()['model_id']
        anchor=e.seed_part(model,0,'3820')['instance_id']
        r=e.find_placements(model,1,'30132',anchor_id=anchor)
        self.assertTrue(r['candidates'],r)
        c=r['candidates'][0]; p=c['position_ldu']; rotation=c['rotation_ldraw']
        self.assertFalse(e.diagnose_placement(model,1,'30132',anchor_id=anchor,
            position_ldu=(p[0]+1,p[1],p[2]),rotation_ldraw=rotation)['valid'])
        self.assertFalse(e.diagnose_placement(model,1,'30132',anchor_id=anchor,
            position_ldu=p)['valid'])
        e.add_part(model,1,c['placement_id'])
        self.assertFalse(e.diagnose_placement(model,2,'30132',anchor_id=anchor,
            position_ldu=p,rotation_ldraw=rotation)['valid'])

    def test_coverage_distinguishes_assembly_and_unimplemented_internal_pivots(self):
        r=analyze_coverage(self.m,[{'source':'ldraw','id':p,'quantity':1}
            for p in ('76382','73200b-f1','973','3820','3817c')])
        parts={p['part_id']:p for p in r['parts']}
        for p in ('76382','73200b-f1'):
            self.assertEqual(parts[p]['status'],'connections_detected')
        for p,missing in (('973','minifig_arm_mount'),('3820','minifig_wrist_mount'),
                          ('3817c','minifig_leg_pivot')):
            self.assertEqual(parts[p]['status'],'partial')
            self.assertIn(missing,parts[p]['missing_expected_connections'])
