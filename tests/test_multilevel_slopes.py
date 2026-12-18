"""Regression: source-derived sockets on both levels of recessed slopes."""
import os
import tempfile
import unittest
from pathlib import Path

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartTransform


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires the LDraw library')
class MultiLevelSlopes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cache = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.cache.name))

    def setUp(self):
        self.engine = Engine(self.mechanics)

    def search(self, model, revision, part, position, turn):
        return self.engine.find_placements(model, revision, part, limit=64,
            placement_filter=PlacementFilter(position_ldu=position, quarter_turns=[turn]))

    def test_two_levels_and_partial_width(self):
        # 15068 is twice as wide as 11477. The same one-wide supports leave
        # half of its four sockets unused, which must not invalidate the fit.
        for part, z in (('11477', 0), ('15068', 10)):
            with self.subTest(part=part):
                model = self.engine.create_model()['model_id']
                lower = self.engine.seed_part(model, 0, '3666')['instance_id']
                options = self.search(model, 1, '3023', (0, -8, 0), 0)
                upper = self.engine.add_part(model, 1, options['candidates'][0]['placement_id'])['instance_id']
                # Rotating the slope the wrong way creates a real overlap.
                wrong = self.search(model, 2, part, (20, 0, z), 1)
                self.assertFalse(wrong['candidates'])
                self.assertGreater(wrong['rejected'].get('collision', 0), 0)
                options = self.search(model, 2, part, (20, 0, z), 3)
                self.assertTrue(options['complete'])
                self.assertEqual(len(options['candidates']), 1, options)
                candidate = options['candidates'][0]
                self.assertEqual(set(candidate['contacts']), {lower, upper})
                self.assertEqual(candidate['checks']['formblocks_overlap'], 'verified')
                self.engine.add_part(model, 2, candidate['placement_id'])
                self.assertEqual(set(self.engine.inspect_model(model)['pieces'][-1]['contacts']), {lower, upper})
                self.assertFalse(self.search(model, 3, part, (20, 0, z), 3)['candidates'])

    def test_one_socket_is_enough_at_either_level(self):
        for part, x in (('11477', 0), ('15068', 10)):
            for y, z in ((8, -10), (0, 10)):
                with self.subTest(part=part, y=y):
                    model = self.engine.create_model()['model_id']
                    anchor = self.engine.seed_part(model, 0, '3024')['instance_id']
                    options = self.search(model, 1, part, (x, y, z), 0)
                    self.assertEqual(len(options['candidates']), 1, options)
                    candidate = options['candidates'][0]
                    self.assertEqual(set(candidate['contacts']), {anchor})
                    self.engine.add_part(model, 1, candidate['placement_id'])

    def test_existing_mirrored_slope_seats(self):
        for part in ('29119', '29120'):
            with self.subTest(part=part):
                model = self.engine.create_model()['model_id']
                self.engine.seed_part(model, 0, '3022')
                options = self.engine.find_placements(model, 1, part, limit=64)
                self.assertEqual({tuple(c['position_ldu']) for c in options['candidates']
                                  if c['quarter_turns'] == 0}, {(-10, 8, -20), (10, 8, -20)})
                self.assertGreater(options['rejected'].get('collision', 0), 0)

    def test_correct_already_mounted_slope(self):
        model = self.engine.create_model()['model_id']
        lower = self.engine.seed_part(model, 0, '3666')['instance_id']
        choice = self.search(model, 1, '3023', (0, -8, 0), 0)['candidates'][0]
        upper = self.engine.add_part(model, 1, choice['placement_id'])['instance_id']
        choice = self.search(model, 2, '11477', (20, -8, 0), 1)['candidates'][0]
        slope = self.engine.add_part(model, 2, choice['placement_id'])['instance_id']
        self.engine.set_model_frame(model, 3, ModelFrame('-z', '-y', '+x'))
        # The part origin is on its lower plane, so turn AND lower one plate.
        change = PartTransform(instance_id=slope, rotate_y_deg=180, translate_frame_ldu=(0, -8, 0))
        result = self.engine.transform_parts(model, 4, [change], dry_run=True)
        self.assertTrue(result['valid'], result)
        self.assertEqual(set(result['changes'][0]['contacts']), {lower, upper})
        self.assertEqual(self.engine.inspect_model(model)['revision'], 4)
        result = self.engine.transform_parts(model, 4, [change])
        self.assertTrue(result['applied'], result)
        self.assertEqual(self.engine.inspect_model(model)['revision'], 5)
