"""Two-stud holes that take a pin from each end, as through an engine cylinder head."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics

UPRIGHT = [1, 0, 0, 0, 1, 0, 0, 0, 1]
# The pin lies along Z, as the holes of the cylinder head run.
ALONG_Z = [0, 0, 1, 0, 1, 0, -1, 0, 0]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class WaistedHoles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def head(self):
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '2850b')
        return engine, model

    def holes(self, part):
        return sorted((c.position, c.length) for c in self.mechanics.info(part).connectors
                      if c.kind == 'pin_hole')

    def test_each_long_hole_is_two_short_ones(self):
        self.assertEqual(self.holes('2850b'), [((x, 26.0, z), 20.0) for x in (-20.0, 20.0) for z in (-10.0, 10.0)])

    def test_a_pin_enters_either_mouth(self):
        for pin in ('2780', '3673'):
            with self.subTest(pin=pin):
                engine, model = self.head()
                found = engine.find_placements(model, 1, pin, color=0)['candidates']
                self.assertEqual({tuple(c['position_ldu']) for c in found},
                                 {(x, 26, z) for x in (-20, 20) for z in (-20, 20)})

    def test_a_pin_stops_only_at_a_mouth(self):
        engine, model = self.head()
        for z, reason in ((10, 'collision'), (0, 'collision'), (30, 'no_free_contact')):
            with self.subTest(z=z):
                found = engine.diagnose_placement(model, 1, '2780', position_ldu=[-20, 26, z],
                                                  rotation_ldraw=ALONG_Z)
                self.assertEqual((found['valid'], found['reasons']), (False, [reason]), found)

    def test_one_pin_at_each_end_and_one_into_the_next_head(self):
        engine, model = self.head()
        for revision, (part, position, rotation) in enumerate((
                ('2780', [-20, 26, 20], ALONG_Z), ('2780', [-20, 26, -20], ALONG_Z),
                ('2850b', [0, 0, 40], UPRIGHT)), 1):
            step = engine.build_step(model, revision, [{'part_id': part, 'color': 0, 'ref': f'p{revision}',
                                     'position_ldu': position, 'rotation_ldraw': rotation}], dry_run=False)
            self.assertFalse(step.get('diagnostic'), step)
        self.assertEqual(len(engine.inspect_model(model)['pieces']), 4)


if __name__ == '__main__':
    unittest.main()
