"""Quarter turns around real horizontal stud connections, with exact replay."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose
from pydantic import ValidationError

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartTransform


START = (0,0,-1,-1,0,0,0,1,0)
END = (1,0,0,0,0,-1,0,1,0)
PIVOT = (-10,8,0)


class RotationMathTest(unittest.TestCase):
    def test_all_axes_signed_turns_and_nonzero_frame_origin(self):
        frame = ModelFrame('-z','-y','+x',(100,80,-60))
        original = Pose(translation=(20,30,40))
        point = (1,2,3)
        expected = {'x':(1,-3,2),'y':(3,2,-1),'z':(-2,1,3)}
        for axis, vector in expected.items():
            with self.subTest(axis=axis):
                field = f'rotate_{axis}_deg'
                turn = PartTransform(instance_id='p', **{field:90}, pivot_local_ldu=point)
                pose = turn.pose(frame, original)
                self.assertEqual(pose.point(point), original.point(point))
                self.assertEqual(pose.direction((1,2,3)),Pose().direction(vector))
                inverse = PartTransform(instance_id='p', **{field:-90}, pivot_local_ldu=point)
                self.assertEqual(inverse.pose(frame,pose),original)
        rotated = PartTransform(instance_id='p',rotate_x_deg=180,pivot_local_ldu=point,
                                translate_frame_ldu=(20,8,-20)).pose(frame,original)
        self.assertEqual(rotated.point(point),(41,24,63))

    def test_reject_ambiguous_rotation_and_invalid_pivot(self):
        for fields in ({'rotate_x_deg':90,'rotate_y_deg':90},
                       {'rotate_z_deg':45},
                       {'pivot_local_ldu':(1,2,3)},
                       {'rotate_x_deg':90,'pivot_local_ldu':(0,float('nan'),0)}):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                PartTransform(instance_id='p',**fields)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SideStudRotationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def assembly(self, part, frame):
        engine = Engine(self.mechanics)
        model = engine.create_model(inventory={'4070':1,part:1})['model_id']
        anchor = engine.seed_part(model,0,'4070')['instance_id']
        options = engine.find_placements(model,1,part,anchor_id=anchor,side_studs_only=True,
            placement_filter=PlacementFilter(position_ldu=(0,0,-14),rotation_ldraw=START))
        self.assertEqual(len(options['candidates']),1,options)
        item = engine.add_part(model,1,options['candidates'][0]['placement_id'])['instance_id']
        engine.set_model_frame(model,2,frame)
        return engine,model,anchor,item

    def test_real_horizontal_connector_rotation_and_undo(self):
        # The same horizontal world axis is frame Z in one frame and X in another.
        for part, frame, field in (
            ('3023',ModelFrame('-z','-y','+x'),'rotate_z_deg'),
            ('3069b',ModelFrame('+x','-y','+z',(40,-12,10)),'rotate_x_deg'),
        ):
            with self.subTest(part=part):
                e,m,anchor,item = self.assembly(part,frame)
                before = e.inspect_model(m,include_geometry=True)
                self.assertIn(PIVOT,[c.position for c in self.mechanics.info(part).connectors if c.kind=='anti_stud'])
                original = Pose.from_ldraw((0,0,-14),START)
                bad = e.transform_parts(m,3,[PartTransform(instance_id=item,**{field:90},pivot_local_ldu=(0,0,0))])
                self.assertFalse(bad['valid'],bad)
                self.assertEqual(e.inspect_model(m,include_geometry=True),before)
                request = PartTransform(instance_id=item,**{field:90},pivot_local_ldu=PIVOT)
                dry = e.transform_parts(m,3,[request],dry_run=True)
                self.assertTrue(dry['valid'],dry)
                self.assertFalse(dry['applied'])
                self.assertEqual(e.inspect_model(m,include_geometry=True),before)
                actual = e.transform_parts(m,3,[request])
                self.assertTrue(actual['applied'],actual)
                row = actual['changes'][0]
                self.assertEqual(row['position_ldu'],(10,10,-14))
                self.assertEqual(row['rotation_ldraw'],END)
                self.assertEqual(row['contacts'],(anchor,))
                self.assertEqual(row['checks']['side_stud_contact'],'verified')
                self.assertEqual(Pose.from_ldraw(row['position_ldu'],row['rotation_ldraw']).point(PIVOT),
                                 original.point(PIVOT))
                self.assertEqual(e.inspect_model(m)['inventory'],before['inventory'])
                self.assertEqual(e.undo(m,4)['undone'],'transform')
                self.assertEqual(e.inspect_model(m,include_geometry=True),{**before,'revision':5})

    def test_pivot_does_not_bypass_other_parts(self):
        e = Engine(self.mechanics)
        m = e.create_model()['model_id']
        anchor = e.seed_part(m,0,'30414')['instance_id']
        ids = []
        for revision,x in ((1,-10),(2,10)):
            options = e.find_placements(m,revision,'3069b',anchor_id=anchor,side_studs_only=True,
                placement_filter=PlacementFilter(position_ldu=(x,0,-18),rotation_ldraw=START))
            self.assertEqual(len(options['candidates']),1,options)
            ids.append(e.add_part(m,revision,options['candidates'][0]['placement_id'])['instance_id'])
        e.set_model_frame(m,3,ModelFrame('-z','-y','+x'))
        before = e.inspect_model(m)
        change = PartTransform(instance_id=ids[0],rotate_z_deg=90,pivot_local_ldu=PIVOT)
        result = e.transform_parts(m,4,[change])
        self.assertFalse(result['valid'],result)
        self.assertEqual(result['diagnostic'],{'instance_id':ids[1],'reason':'collision','selected':False})
        self.assertEqual(e.inspect_model(m),before)

    def test_pivot_and_snap_replay_exactly(self):
        e,m,anchor,item = self.assembly('3069b',ModelFrame('-z','-y','+x'))
        before = e.inspect_model(m)
        change = PartTransform(instance_id=item,rotate_z_deg=90,pivot_local_ldu=PIVOT,
                               translate_frame_ldu=(0,8,0),snap={'axes':['up']})
        dry = e.transform_parts(m,3,[change],dry_run=True)
        self.assertTrue(dry['valid'],dry)
        self.assertEqual(dry['snap']['adjustments'],[{'instance_id':item,'delta_frame_ldu':(0,-8,0)}])
        self.assertEqual(dry['resolved_changes'][0]['pivot_local_ldu'],PIVOT)
        self.assertEqual(dry['resolved_changes'][0]['rotate_z_deg'],90)
        self.assertEqual(dry['resolved_changes'][0]['translate_frame_ldu'],(0,0,0))
        self.assertEqual(e.inspect_model(m),before)
        replay = e.transform_parts(m,3,[PartTransform(**row) for row in dry['resolved_changes']])
        self.assertTrue(replay['applied'],replay)
        self.assertEqual(replay['changes'],dry['changes'])
