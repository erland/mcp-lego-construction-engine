"""Regression: source-derived sockets on both levels of recessed slopes."""
import os
import tempfile
import unittest
from unittest.mock import patch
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


    def test_snap_slope_rotation_and_exact_suggestion(self):
        for part,z in (('11477',0), ('15068',10)):
            with self.subTest(part=part):
                model = self.engine.create_model(inventory={'3666':1,'3023':1,part:1})['model_id']
                lower = self.engine.seed_part(model,0,'3666')['instance_id']
                choice = self.search(model,1,'3023',(0,-8,0),0)['candidates'][0]
                upper = self.engine.add_part(model,1,choice['placement_id'])['instance_id']
                choice = self.search(model,2,part,(20,-8,z),1)['candidates'][0]
                slope = self.engine.add_part(model,2,choice['placement_id'])['instance_id']
                self.engine.set_model_frame(model,3,ModelFrame('-z','-y','+x'))
                before = self.engine.inspect_model(model)
                exact = self.engine.transform_parts(model,4,[PartTransform(instance_id=slope,rotate_y_deg=180)])
                self.assertFalse(exact['valid'])
                self.assertEqual(exact['diagnostic']['reason'],'no_free_contact')
                self.assertEqual(exact['suggested_transform'], [
                    {'instance_id':slope,'rotate_y_deg':180,'translate_frame_ldu':(0,-8,0),
                     'pivot_local_ldu':tuple((lo+hi)/2 for lo,hi in zip(*self.mechanics.info(part).shape.bounds))}])
                limited = PartTransform(instance_id=slope,rotate_y_deg=180,snap={'max_distance_ldu':4})
                self.assertFalse(self.engine.transform_parts(model,4,[limited])['valid'])
                change = PartTransform(instance_id=slope,rotate_y_deg=180,snap={'axes':['up']})
                with patch('lego_engine.edit_validation.MAX_SNAP_BRANCHES',1):
                    exhausted = self.engine.transform_parts(model,4,[change])
                self.assertFalse(exhausted['valid'])
                self.assertFalse(exhausted['snap']['complete'])
                self.assertEqual(exhausted['diagnostic']['reason'],'snap_search_limit')
                dry = self.engine.transform_parts(model,4,[change],dry_run=True)
                self.assertTrue(dry['valid'],dry)
                self.assertEqual(dry['changes'][0]['position_ldu'],(20,0,z))
                self.assertEqual(set(dry['changes'][0]['contacts']),{lower,upper})
                self.assertEqual(dry['snap']['adjustments'][0]['delta_frame_ldu'],(0,-8,0))
                self.assertEqual(self.engine.inspect_model(model),before)
                applied = self.engine.transform_parts(model,4,[change])
                self.assertTrue(applied['applied'],applied)
                self.assertEqual(applied['changes'],dry['changes'])
                self.assertEqual(self.engine.inspect_model(model)['inventory'],before['inventory'])
                self.engine.undo(model,5)
                self.assertEqual(self.engine.inspect_model(model),{**before,'revision':6})

    def test_snap_pair_and_reverse_height(self):
        model = self.engine.create_model()['model_id']
        self.engine.seed_part(model,0,'3666')
        choice = self.search(model,1,'3023',(0,-8,0),0)['candidates'][0]
        self.engine.add_part(model,1,choice['placement_id'])
        ids = []
        for revision,x,turn in ((2,20,1),(3,-20,3)):
            choice = self.search(model,revision,'11477',(x,-8,0),turn)['candidates'][0]
            ids.append(self.engine.add_part(model,revision,choice['placement_id'])['instance_id'])
        self.engine.set_model_frame(model,4,ModelFrame('-z','-y','+x'))
        changes = [PartTransform(instance_id=i,rotate_y_deg=180,snap={}) for i in ids]
        for revision,delta in ((5,-8),(6,8)):
            result = self.engine.transform_parts(model,revision,changes)
            self.assertTrue(result['applied'],result)
            self.assertEqual(result['revision'],revision+1)
            self.assertEqual([a['delta_frame_ldu'] for a in result['snap']['adjustments']],[(0,delta,0)]*2)

    def test_snap_plain_plate_and_ambiguous_horizontal_move(self):
        model = self.engine.create_model()['model_id']
        self.engine.seed_part(model,0,'3666')
        choice = self.search(model,1,'3024',(-10,-8,0),0)['candidates'][0]
        plate = self.engine.add_part(model,1,choice['placement_id'])['instance_id']
        self.engine.set_model_frame(model,2,ModelFrame('-z','-y','+x'))
        rotate = PartTransform(instance_id=plate,rotate_y_deg=180,snap={})
        dry = self.engine.transform_parts(model,3,[rotate],dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertEqual(dry['snap']['adjustments'],[])
        before = self.engine.inspect_model(model)
        change = PartTransform(instance_id=plate,translate_frame_ldu=(10,0,0),snap={'axes':['right']})
        result = self.engine.transform_parts(model,3,[change])
        self.assertFalse(result['valid'],result)
        self.assertEqual(result['diagnostic']['reason'],'ambiguous_snap')
        self.assertEqual(result['snap']['alternative_count'],2)
        self.assertEqual(self.engine.inspect_model(model),before)

    def test_snap_does_not_detach_unselected_part(self):
        model = self.engine.create_model()['model_id']
        self.engine.seed_part(model,0,'3666')
        choice = self.search(model,1,'3024',(-10,-8,0),0)['candidates'][0]
        plate = self.engine.add_part(model,1,choice['placement_id'])['instance_id']
        choice = self.search(model,2,'3024',(-10,-16,0),0)['candidates'][0]
        self.engine.add_part(model,2,choice['placement_id'])
        self.engine.set_model_frame(model,3,ModelFrame('-z','-y','+x'))
        before = self.engine.inspect_model(model)
        change = PartTransform(instance_id=plate,translate_frame_ldu=(20,0,0),snap={'axes':['up']})
        result = self.engine.transform_parts(model,4,[change])
        self.assertFalse(result['valid'],result)
        self.assertEqual(self.engine.inspect_model(model),before)

    def test_snap_rejects_occupied_target(self):
        model = self.engine.create_model()['model_id']
        self.engine.seed_part(model,0,'3666')
        ids = []
        for revision,x in ((1,-10),(2,10)):
            choice = self.search(model,revision,'3024',(x,-8,0),0)['candidates'][0]
            ids.append(self.engine.add_part(model,revision,choice['placement_id'])['instance_id'])
        self.engine.set_model_frame(model,3,ModelFrame('-z','-y','+x'))
        before = self.engine.inspect_model(model)
        change = PartTransform(instance_id=ids[1],translate_frame_ldu=(-20,0,0),
                               snap={'axes':['up'],'max_distance_ldu':4})
        result = self.engine.transform_parts(model,4,[change])
        self.assertFalse(result['valid'],result)
        self.assertEqual(self.engine.inspect_model(model),before)
