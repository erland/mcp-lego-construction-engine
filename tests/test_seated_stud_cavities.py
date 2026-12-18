"""Refine only false voxel fill in exact stud cavities (60312 step 38)."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.connect import Pose, SpatialHash, solid
from app.connect.overlap import measure

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, OVERLAP, ROTATIONS


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SeatedStudCavities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_false_voxel_fill_real_parts(self):
        for part,base,position in (
                ('50943','3022',(0,-32,0)),
                ('18974','3024',(10,-32,-10))):
            with self.subTest(part=part):
                m = self.mechanics
                a,b = m.info(part),m.info(base)
                pose = Pose(ROTATIONS[0],position)
                previous = solid.current()
                solid.use(m.solids)
                try:
                    raw = measure(a,pose,b,Pose(),OVERLAP)
                    self.assertEqual(raw.kind,'overlap')
                    self.assertGreater(raw.depth,OVERLAP.tolerance)
                finally:
                    solid.use(previous)
                cells = (m.solids.get(a.name).cells,m.solids.get(b.name).cells)
                # Same pair can be validated regardless of which part is new.
                self.assertFalse(m.seated_stud_overlap(a,pose,b,Pose()))
                self.assertFalse(m.seated_stud_overlap(b,Pose(),a,pose))
                idx = SpatialHash()
                idx.put(m.placed('base',0,base,Pose()))
                self.assertEqual(m.check(part,pose,idx)[:3],(('base',),'verified',('stud',)))
                # Actual source solids are unchanged; correction is pair-local.
                self.assertEqual((m.solids.get(a.name).cells,m.solids.get(b.name).cells),cells)
                previous = solid.current()
                solid.use(m.solids)
                try:
                    self.assertEqual(measure(a,pose,b,Pose(),OVERLAP),raw)
                finally:
                    solid.use(previous)

    def test_real_collision_even_with_exact_socket(self):
        m = self.mechanics
        idx = SpatialHash()
        base = m.placed('base',0,'3031',Pose())
        idx.put(base)
        pose = Pose(ROTATIONS[0],(-10,-32,-10))
        a = m.info('50943')
        # The central tube mates, but other studs enter actual material.
        self.assertTrue(any(c.kind == 'anti_stud' and s.kind == 'stud'
                            and c.placed(pose).position == s.position
                            for c in a.connectors for s in base.model_connectors))
        self.assertTrue(m.seated_stud_overlap(a,pose,base.info,base.pose))
        self.assertEqual(m.check('50943',pose,idx)[1],'rejected')

    def test_real_height_and_offset_errors_rejected(self):
        m = self.mechanics
        idx = SpatialHash()
        idx.put(m.placed('base',0,'3022',Pose()))
        for position in ((0,-31,0),(0,-24,0),(0,-32,10)):
            with self.subTest(position=position):
                self.assertEqual(m.check('50943',Pose(ROTATIONS[0],position),idx)[1],'rejected')
        self.assertFalse(m.check('50943',Pose(ROTATIONS[0],(0,-40,0)),idx)[0])

    def test_placement_search_and_add(self):
        e = Engine(self.mechanics)
        model = e.create_model(inventory={'3002':1,'50943':1})['model_id']
        anchor = e.seed_part(model,0,'3002')['instance_id']
        result = e.find_placements(model,1,'50943',color=72,anchor_id=anchor,
            placement_filter=PlacementFilter(position_ldu=(-10,-32,0),quarter_turns=[0]))
        self.assertTrue(result['complete'])
        self.assertEqual(len(result['candidates']),1,result)
        candidate = result['candidates'][0]
        self.assertEqual(candidate['contacts'],(anchor,))
        self.assertEqual(candidate['checks']['formblocks_overlap'],'verified')
        e.add_part(model,1,candidate['placement_id'])
        self.assertEqual(e.inspect_model(model)['pieces'][-1]['part_id'],'50943')
