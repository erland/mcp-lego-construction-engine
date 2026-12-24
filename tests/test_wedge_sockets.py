"""Partial-wall wedge sockets, including the 60312 roof bridge."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, ROTATIONS


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class WedgeSockets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def search(self, engine, model, revision, part, position, turn=0):
        return engine.find_placements(model, revision, part,
            placement_filter=PlacementFilter(position_ldu=position, quarter_turns=[turn]))

    def test_partial_walls_across_wedge_families(self):
        for part, added in (
                ('45677', {(-30,16,-60),(30,16,-60)}),
                ('43712', {(-30,24,-50),(30,24,-50)}),
                ('41747', {(-20,24,-50)}),
                ('41748', {(20,24,-50)}),
                ('47757', set()),
                ('47759', set())):
            with self.subTest(part=part):
                raw = self.mechanics.service.info(f'{part}.dat')
                info = self.mechanics.info(part)
                self.assertEqual(self.mechanics.catalog_part(part).category, 'Wedge')
                before = {c.position for c in raw.connectors if c.kind == 'anti_stud'}
                after = {c.position for c in info.connectors if c.kind == 'anti_stud'}
                # Seats beside underside tubes come from their own rule.
                tube = {c.position for c in info.connectors if c.source == 'cavity:tube_grid'}
                self.assertEqual(tube, {
                    '43712': {(x, 8, z) for x in (-10, 10) for z in (-30, -10, 10)}
                             | {(-10, 24, -70), (10, 24, -70)},
                    '41747': {(0, 24, -50), (0, 24, -30)},
                    '41748': {(0, 24, -50), (0, 24, -30)},
                }.get(part, set()))
                pin = {c.position for c in info.connectors if c.source == 'cavity:pin_grid'}
                self.assertEqual(pin, {
                    '45677': {(-10, 8, 0), (10, 8, 0)},
                    '43712': {(-10, 16, -50), (10, 16, -50)},
                    '47757': {(x, y, z) for x in (-10, 10) for y, z in ((8, 0), (16, -20))},
                }.get(part, set()))
                self.assertEqual(after, before | added | tube | pin)
                self.assertTrue(before.isdisjoint(added))
                self.assertEqual({c.position for c in info.connectors
                                  if c.source == 'cavity:curved_grid'},added)
                # A single real stud at each recovered position suffices;
                # no existing sockets are needed to pass the validator.
                for socket in added:
                    engine = Engine(self.mechanics)
                    model = engine.create_model()['model_id']
                    anchor = engine.seed_part(model,0,'3024')['instance_id']
                    position = tuple(-v for v in socket)
                    result = self.search(engine,model,1,part,position)
                    self.assertTrue(result['complete'])
                    self.assertEqual(len(result['candidates']),1,result)
                    candidate = result['candidates'][0]
                    self.assertEqual(candidate['contacts'],(anchor,))
                    self.assertEqual(candidate['checks']['formblocks_overlap'],'verified')
                    engine.add_part(model,1,candidate['placement_id'])

    def test_roof_bridges_both_windscreens(self):
        # Equivalent to step 36, rotated 90 degrees about Y. The windows
        # are mounted 5 studs apart on a real 4x8 plate.
        for reverse in (False,True):
            with self.subTest(reverse=reverse):
                engine = Engine(self.mechanics)
                model = engine.create_model(inventory={'3035':1,'57783':2,'45677':1,'2431':1})['model_id']
                engine.seed_part(model,0,'3035')
                windows = []
                specs = [((-50,-32,0),1),((50,-32,0),3)]
                if reverse:
                    specs.reverse()
                for rev,(position,turn) in enumerate(specs,1):
                    result = self.search(engine,model,rev,'57783',position,turn)
                    self.assertEqual(len(result['candidates']),1,result)
                    windows.append(engine.add_part(model,rev,result['candidates'][0]['placement_id'])['instance_id'])
                front = (30,-48,0)
                bad = self.search(engine,model,3,'45677',(30,-40,0),1)
                self.assertFalse(bad['candidates'])
                _, collision, _, _ = self.mechanics.check('45677',
                    Pose(ROTATIONS[1],(30,-40,0)),engine.models[model].index)
                self.assertEqual(collision,'rejected')
                result = self.search(engine,model,3,'45677',front,1)
                self.assertTrue(result['complete'])
                self.assertEqual(len(result['candidates']),1,result)
                roof = result['candidates'][0]
                self.assertEqual(set(roof['contacts']),set(windows))
                self.assertEqual(roof['checks']['formblocks_overlap'],'verified')
                roof_id = engine.add_part(model,3,roof['placement_id'])['instance_id']
                tile = self.search(engine,model,4,'2431',(30,-56,0),1)
                self.assertEqual(len(tile['candidates']),1,tile)
                self.assertEqual(tile['candidates'][0]['contacts'],(roof_id,))
                engine.add_part(model,4,tile['candidates'][0]['placement_id'])
                self.assertEqual(engine.inspect_model(model)['revision'],5)

    def test_clearance_without_clutch_does_not_create_socket(self):
        # This recess has no surrounding clutch walls. It is not a mounting
        # point simply because a stud can be located under the roof.
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model,0,'3024')
        for part,position in [('45677',(10,-16,20)),('47757',(-30,-24,60))]:
            result = self.search(engine,model,1,part,position)
            self.assertTrue(result['complete'])
            self.assertFalse(result['candidates'],result)
