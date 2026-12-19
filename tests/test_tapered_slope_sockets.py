"""Non-grid bottom contours: recover sockets from actual upper stud lattice."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, ROTATIONS, underside_stud_socket
from lego_engine.curved_sockets import grid_centres


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class TaperedSlopeSocketsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_52501_recovers_only_four_proven_bottom_sockets(self):
        m = self.mechanics
        info = m.info('52501')
        raw = m.service.info('52501.dat')
        self.assertFalse(any(underside_stud_socket(c) for c in raw.connectors))
        walker,_ = m.service.walker()
        outline = walker.walk(info.name).mesh.footprint()
        self.assertEqual((outline.z0,outline.z1),(-44,44))
        self.assertFalse(grid_centres(outline.z0,outline.z1))
        sockets = [c for c in info.connectors if underside_stud_socket(c)]
        self.assertEqual({c.position for c in sockets},
                         {(0,24,z) for z in (-30,-10,10,30)})
        self.assertEqual(len(sockets),4)
        self.assertTrue(all(c.source=='cavity:curved_grid' for c in sockets))
        self.assertIn('underside_stud_socket',m.capabilities('52501'))
        self.assertEqual([c for c in info.connectors if c.kind=='stud'],
                         [c for c in raw.connectors if c.kind=='stud'])

    def test_single_socket_mount_and_reject_false_positions(self):
        engine = Engine(self.mechanics)
        model = engine.create_model(inventory={'3024':1,'52501':1})['model_id']
        anchor = engine.seed_part(model,0,'3024')['instance_id']
        before = engine.inspect_model(model)
        for z in (-30,-10,10,30):
            position=(0,-24,z)
            found=engine.find_placements(model,1,'52501',anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=position,quarter_turns=[0]))
            self.assertEqual(len(found['candidates']),1,found)
            exact=engine.diagnose_placement(model,1,'52501',position_ldu=position)
            self.assertTrue(exact['valid'],exact)
            self.assertEqual(len(exact['evidence']['matched_connections']),1)
        for position,reason in (((0,-24,50),'no_free_contact'),
                                ((0,-24,-50),'no_free_contact'),
                                ((0,-24,0),'collision'),
                                ((0,-23,10),'no_free_contact')):
            with self.subTest(position=position):
                exact=engine.diagnose_placement(model,1,'52501',position_ldu=position)
                self.assertFalse(exact['valid'],exact)
                self.assertIn(reason,exact['reasons'])
                self.assertFalse(engine.find_placements(model,1,'52501',anchor_id=anchor,
                    placement_filter=PlacementFilter(position_ldu=position,quarter_turns=[0]))['candidates'])
        self.assertEqual(engine.inspect_model(model),before)
        engine.add_part(model,1,found['candidates'][0]['placement_id'])
        self.assertEqual(engine.inspect_model(model)['pieces'][-1]['contacts'],(anchor,))

    def test_all_four_sockets_mount_on_a_single_plate(self):
        engine=Engine(self.mechanics)
        model=engine.create_model()['model_id']
        anchor=engine.seed_part(model,0,'3710')['instance_id']
        exact=engine.diagnose_placement(model,1,'52501',position_ldu=(0,-24,0),rotation_ldraw=ROTATIONS[1])
        self.assertTrue(exact['valid'],exact)
        self.assertEqual(len(exact['evidence']['matched_connections']),4)
        self.assertEqual(exact['contacts'],(anchor,))
        found=engine.find_placements(model,1,'52501',anchor_id=anchor,
              placement_filter=PlacementFilter(position_ldu=(0,-24,0),quarter_turns=[1]))
        self.assertEqual(len(found['candidates']),1,found)
        engine.add_part(model,1,found['candidates'][0]['placement_id'])
        self.assertEqual(engine.inspect_model(model)['revision'],2)

    def test_generalizes_to_different_cutout_slope(self):
        m=self.mechanics
        raw=m.service.info('5119.dat')
        self.assertFalse(any(underside_stud_socket(c) for c in raw.connectors))
        info=m.info('5119')
        self.assertEqual({c.position for c in info.connectors if underside_stud_socket(c)},
                         {(x,24,z) for x in (-10,10) for z in (-70,70)})
        engine=Engine(m)
        model=engine.create_model()['model_id']
        anchor=engine.seed_part(model,0,'3024')['instance_id']
        found=engine.find_placements(model,1,'5119',anchor_id=anchor,
               placement_filter=PlacementFilter(position_ldu=(10,-24,70),quarter_turns=[0]))
        self.assertEqual(len(found['candidates']),1,found)
        engine.add_part(model,1,found['candidates'][0]['placement_id'])
        self.assertEqual(engine.inspect_model(model)['pieces'][-1]['contacts'],(anchor,))
