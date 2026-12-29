"""A shock absorber is pushed together, and follows a suspension arm."""
from math import dist
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine import manual_build, part_references, telescopic
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

DOWN = [0, -1, 0, 1, 0, 0, 0, 0, 1]      # a pin turned upright
ALONG_X = [0, 0, 1, 0, 1, 0, -1, 0, 0]
# Lying flat: eye holes upright, from (0, 20) to (80, -40) in the X-Z plane.
FLAT = [.6, .8, 0, 0, 0, 1, .8, -.6, 0]


def suspension():
    """A chassis beam, an arm on a pin, and a shock from the chassis to the arm's end."""
    rows = [('chassis', '32278', [0, 0, 0], None),
            ('pivot', '2780', [0, -10, -40], DOWN),
            ('long', '6558', [0, -20, 20], DOWN),
            ('spacer', '32523', [0, -20, 20], None),
            ('arm', '32316', [40, -20, -40], ALONG_X),
            ('end', '2780', [80, -30, -40], DOWN),
            ('shock', '76537', [0, -40, 20], FLAT)]
    return [{'ref': ref, 'part_id': part, 'color': 0, 'position_ldu': position,
             **({'rotation_ldraw': rotation} if rotation else {}),
             **({'compression_ldu': 10} if ref == 'shock' else {})}
            for ref, part, position, rotation in rows]


ALONG_Z = [0, 0, 1, 0, 1, 0, -1, 0, 0]
# Travel of each length; all but the 6.5L are read from LDraw's two drawings.
TRAVEL = {'76537': 20, '89953p01': 20, '41475-f1': 40, '74741-f1': 40, '95292-f1': 40,
          '47373-f1': 34, '65151c01-f1': 40, '76320-f1': 60, '63144-f1': 60,
          '67498-f1': 60, '79717p01-f1': 20}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class EveryLength(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def mounted(self, part_id):
        """A shock with a pin, or an axle in a cross hole, through each eye."""
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, part_id, color=0)
        rows = []
        for number, side in enumerate(telescopic.eyes(self.mechanics, part_id)):
            across = [c for c in side if c.kind == 'pin_hole' and abs(c.axis[2]) > .9]
            eye = (across or list(side))[0]
            x, y, z = eye.position
            rows.append({'ref': f'p{number}', 'color': 0, 'rotation_ldraw': ALONG_Z,
                         'part_id': '2780' if eye.kind == 'pin_hole' else '3705',
                         'position_ldu': [x, y, z + 10]})
        step = engine.build_step(model, 1, rows, dry_run=False)
        self.assertTrue(step['valid'], step)
        return engine, model, [p['instance_id'] for p in engine.inspect_model(model)['pieces']]

    def test_travel(self):
        for part_id, travel in TRAVEL.items():
            with self.subTest(part_id):
                self.assertEqual(self.mechanics.telescope(part_id).travel, travel)
        for part_id in ('2605c01', '41475-f2', '3005', '2909'):
            self.assertIsNone(self.mechanics.telescope(part_id), part_id)

    def test_set_numbers_lead_to_the_part_that_can_be_compressed(self):
        for number, part_id in (('2909c02', '41475-f1'), ('32181c03', '63144-f1'),
                                ('48912c01', '47373-f1'), ('76320c01', '76320-f1'),
                                ('79717c02', '79717p02-f1'), ('69633', '67498-f1'),
                                ('89954c01', '89954p01')):
            with self.subTest(number):
                found = part_references.references(self.mechanics, 'rebrickable', number)
                self.assertEqual(found, [part_id])
                self.assertIsNotNone(self.mechanics.telescope(part_id))

    def test_the_build_page_can_draw_each_compressed(self):
        for part_id in (*TRAVEL, '76138', '89954p01'):
            with self.subTest(part_id):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                step = engine.build_step(model, 0, [{'ref': 'a', 'part_id': part_id, 'color': 0,
                                                     'compression_ldu': 10}], dry_run=False)
                self.assertTrue(step['valid'], step)
                for piece in manual_build.state(engine, model, owner=None)['pieces']:
                    self.assertTrue(manual_build.geometry(engine, model, piece['mesh'], 0, owner=None))
        # Only what this model is drawn with, not any file of the library.
        with self.assertRaises(ValueError):
            manual_build.geometry(engine, model, '22977', 0, owner=None)

    def test_each_is_compressed_straight_and_at_an_angle(self):
        for part_id, travel in TRAVEL.items():
            with self.subTest(part_id):
                engine, model, (shock, low, high) = self.mounted(part_id)
                for axis in ([0, 1, 0], [.6, -.8, 0]):
                    revision = engine.inspect_model(model)['revision']
                    engine.set_mechanism(model, revision, sliders=[
                        {'instance_id': high, 'axis_ldraw': axis, 'min_ldu': -200, 'max_ldu': 200}])
                    amount = -travel / 2 if axis[0] == 0 else travel
                    moved = engine.swing_parts(model, revision + 1, high, slide_ldu=amount)
                    self.assertTrue(moved['applied'], moved)
                    pushed = engine.inspect_model(model)['pieces'][0]['compression_ldu']
                    self.assertTrue(0 < pushed <= travel, pushed)
                    engine.undo(model, moved['revision'])
                revision = engine.inspect_model(model)['revision']
                engine.set_mechanism(model, revision, sliders=[
                    {'instance_id': high, 'axis_ldraw': [0, 1, 0], 'min_ldu': -200, 'max_ldu': 200}])
                beyond = engine.swing_parts(model, revision + 1, high, slide_ldu=-travel - 1)
                self.assertEqual(beyond['diagnostic']['reason'], 'shock_beyond_travel', beyond)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ShockAbsorbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        rows = suspension()
        self.e.seed_part(self.m, 0, '32278', color=0)
        step = self.e.build_step(self.m, 1, rows[1:], dry_run=False)
        self.assertTrue(step['valid'], step)
        self.ids = dict(zip((r['ref'] for r in rows), (p['instance_id'] for p in self.pieces())))

    def pieces(self):
        return self.e.inspect_model(self.m)['pieces']

    def revision(self):
        return self.e.inspect_model(self.m)['revision']

    def piece(self, ref):
        return next(p for p in self.pieces() if p['instance_id'] == self.ids[ref])

    def assert_on_its_pins(self):
        model = self.e._model(self.m)
        shock = model.index.get(self.ids['shock'])
        eyes = [shock.pose.point(c.position) for c in shock.info.connectors]
        self.assertAlmostEqual(dist(*eyes), 110 - (self.piece('shock').get('compression_ldu') or 0), places=2)
        for eye, pin in zip(eyes, ('long', 'end')):
            x, _, z = self.piece(pin)['position_ldu']
            self.assertLess(dist((eye[0], eye[2]), (x, z)), .01, pin)

    def test_the_arm_swings_and_the_shock_follows(self):
        self.assert_on_its_pins()
        for degrees in (4, -8):
            moved = self.e.swing_parts(self.m, self.revision(), self.ids['arm'], self.ids['pivot'], degrees)
            self.assertTrue(moved['applied'], moved)
            self.assertIn(self.ids['shock'], moved['carried_instance_ids'])
            self.assertNotIn(self.ids['chassis'], moved['carried_instance_ids'])
            self.assert_on_its_pins()
        far = self.e.swing_parts(self.m, self.revision(), self.ids['arm'], self.ids['pivot'], 90, dry_run=True)
        self.assertEqual(far['diagnostic']['reason'], 'shock_beyond_travel', far)

    def test_pushing_it_keeps_the_fixed_end_and_stops_at_its_travel(self):
        arm = self.piece('arm')['position_ldu']
        # Both ends are held on the chassis side or by the arm, which must then move straight: refused.
        refused = self.e.swing_parts(self.m, self.revision(), self.ids['shock'], slide_ldu=-5)
        self.assertFalse(refused['valid'], refused)
        for amount in (15, -15):
            beyond = self.e.swing_parts(self.m, self.revision(), self.ids['shock'], slide_ldu=amount)
            self.assertEqual(beyond['diagnostic']['reason'], 'shock_beyond_travel', beyond)
        self.assertEqual(self.piece('arm')['position_ldu'], arm)

    def test_a_free_shock_is_pushed_and_undone_and_saved(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '76537', color=0)
        shock = engine.inspect_model(model)['pieces'][0]['instance_id']
        pushed = engine.swing_parts(model, 1, shock, slide_ldu=-20)
        self.assertEqual((pushed['applied'], pushed['compression_ldu']), (True, 20), pushed)
        state = engine._model(model)
        self.assertEqual(engine._restore(None, 0, engine._snapshot(state)).pieces[0].compression, 20)
        self.assertIn('COMPRESSED 76537 20', str(engine.export_model(model, 2)))
        engine.undo(model, 2)
        self.assertNotIn('compression_ldu', engine.inspect_model(model)['pieces'][0])

    def test_only_a_shock_absorber_takes_compression(self):
        refused = self.e.build_step(self.m, self.revision(), [
            {'ref': 'x', 'part_id': '3005', 'color': 0, 'position_ldu': [200, 0, 0], 'loose': True,
             'compression_ldu': 5}])
        self.assertEqual(refused['diagnostic']['reason'], 'not_a_shock_absorber', refused)


class ShockAbsorbersMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_mount_compressed_and_swing(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='32278')
        rows = suspension()
        built = await call('build_step', **ref, expected_revision=1, parts=rows[1:], dry_run=False)
        self.assertTrue(built['valid'], built)
        ids = dict(zip((r['ref'] for r in rows),
                       (p['instance_id'] for p in (await call('inspect_model', **ref))['pieces'])))
        moved = await call('swing_parts', **ref, expected_revision=2, instance_id=ids['arm'],
                           on_instance_id=ids['pivot'], rotate_deg=4)
        self.assertIn(ids['shock'], moved['carried_instance_ids'], moved)
        shock = (await call('inspect_model', **ref, compact=True))['pieces'][-1]
        self.assertGreater(shock['compression_ldu'], 0)


if __name__ == '__main__':
    unittest.main()
