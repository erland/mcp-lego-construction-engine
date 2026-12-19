"""Wheel mounting and blind bar socket regressions against pinned LDraw."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class WheelBarFamiliesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def model(self, seed):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        anchor = engine.seed_part(model, 0, seed)['instance_id']
        return engine, model, anchor

    def test_shared_rim_body_and_existing_wheel_holder_family(self):
        for part in ('93593', '93594', '93595', '93595p01', '93595p02', '93595p03', '30838'):
            with self.subTest(part=part):
                self.assertIn('wheel_pin_bore', self.mechanics.capabilities(part))
                b, = [c for c in self.mechanics.info(part).connectors if c.kind == 'wheel_pin_bore']
                self.assertEqual((b.position, b.axis, b.length), ((0,0,8), (0,0,1), 11))
                engine, model, anchor = self.model('21445')
                found = engine.find_placements(model,1,part,anchor_id=anchor,limit=64)['candidates']
                self.assertEqual(len(found),4)
                choice = found[0]
                self.assertEqual(choice['checks']['wheel_pin_contact'],'verified')
                self.assertEqual(choice['checks']['formblocks_overlap'],'verified')
                self.assertEqual(choice['position_ldu'],(0,5,-20))
                engine.add_part(model,1,choice['placement_id'])
                self.assertFalse(engine.find_placements(model,2,part,anchor_id=anchor)['candidates'])
        for holder in ('4600','4488','24055','39767'):
            engine, model, anchor = self.model(holder)
            self.assertTrue(engine.find_placements(model,1,'93595',anchor_id=anchor)['candidates'])
        for holder in ('40687',):
            engine, model, anchor = self.model(holder)
            self.assertFalse(engine.find_placements(model,1,'93595',anchor_id=anchor)['candidates'])
        engine, model, anchor = self.model('93595')
        self.assertTrue(engine.find_placements(model,1,'21445',anchor_id=anchor)['candidates'])

    def test_bar_socket_from_geometry_across_categories(self):
        for part in ('31990','11090','23443','84868','30162'):
            with self.subTest(part=part):
                self.assertIn('bar_socket',self.mechanics.capabilities(part))
                engine, model, anchor = self.model('30374')
                found = engine.find_placements(model,1,part,anchor_id=anchor,limit=64)['candidates']
                choice = next(c for c in found if c['checks']['bar_socket_contact']=='verified')
                self.assertEqual(choice['checks']['formblocks_overlap'],'verified')
                engine.add_part(model,1,choice['placement_id'])
        self.assertNotIn('bar_socket',self.mechanics.capabilities('30374'))
        self.assertNotIn('bar_socket',self.mechanics.capabilities('4085d'))
        engine, model, anchor = self.model('31990')
        self.assertTrue(engine.find_placements(model,1,'30374',anchor_id=anchor)['candidates'])
        self.assertFalse(engine.find_placements(model,1,'2780',anchor_id=anchor)['candidates'])

    def test_socket_seats_once_at_each_end_and_not_midspan(self):
        engine, model, anchor = self.model('30374')
        found = engine.find_placements(model,1,'31990',anchor_id=anchor)['candidates']
        self.assertEqual({c['position_ldu'] for c in found},{(0,10,0),(0,70,0)})
        choice = found[0]
        rot = choice['rotation_ldraw']
        for pos in ((0,9,0),(0,11,0),(0,40,0),(1,10,0),(0,-10,0)):
            exact = engine.diagnose_placement(model,1,'31990',position_ldu=pos,rotation_ldraw=rot)
            self.assertFalse(exact['valid'],exact)
        engine.add_part(model,1,choice['placement_id'])
        remaining=engine.find_placements(model,2,'31990',anchor_id=anchor)['candidates']
        self.assertEqual({c['position_ldu'] for c in remaining},{(0,70,0)})
        engine.add_part(model,2,remaining[0]['placement_id'])
        self.assertFalse(engine.find_placements(model,3,'31990',anchor_id=anchor)['candidates'])
