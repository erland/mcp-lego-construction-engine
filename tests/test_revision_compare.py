"""Comparing two saved revisions of a model."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartReplacement, PartTransform
from test_model_history import SnapshotRepository


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RevisionCompareTest(unittest.TestCase):
    def test_reports_only_what_changed_and_only_to_the_owner(self):
        with TemporaryDirectory() as cache:
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)), storage=SnapshotRepository())
            model = e.create_model(owner='alice')['model_id']
            base = e.seed_part(model, 0, '3020', owner='alice')['instance_id']
            found = e.find_placements(model, 1, '3024', 4, anchor_id=base, owner='alice')
            tile = e.add_part(model, 1, found['candidates'][0]['placement_id'], owner='alice')['instance_id']
            e.replace_parts(model, 2, [PartReplacement(instance_id=tile, color=1)], owner='alice')

            added = e.compare_model_revisions(model, 1, 3, owner='alice')
            self.assertEqual([p['instance_id'] for p in added['added']], [tile])
            self.assertEqual(added['removed'], [])
            # A connection is recorded on the later part, so the plate is unchanged.
            self.assertEqual(added['counts'], {'added': 1, 'removed': 0, 'changed': 0, 'unchanged': 1})
            e.set_model_frame(model, 3, ModelFrame(forward='-z', up='-y', right='+x'), owner='alice')
            e.transform_parts(model, 4, [PartTransform(instance_id=tile, translate_frame_ldu=(20, 0, 0))], owner='alice')
            moved = e.compare_model_revisions(model, 4, 5, owner='alice')['changed'][0]['changes']
            self.assertEqual(set(moved), {'position_ldu'})
            self.assertEqual(moved['position_ldu']['to'][0] - moved['position_ldu']['from'][0], 20)

            recoloured = e.compare_model_revisions(model, 2, 3, owner='alice')
            self.assertEqual(recoloured['changed'],
                             [{'instance_id': tile, 'part_id': '3024', 'color': 1,
                               'changes': {'color': {'from': 4, 'to': 1}}}])
            self.assertEqual(recoloured['counts'], {'added': 0, 'removed': 0, 'changed': 1, 'unchanged': 1})

            backwards = e.compare_model_revisions(model, 3, 1, owner='alice')
            self.assertEqual([p['instance_id'] for p in backwards['removed']], [tile])
            with self.assertRaisesRegex(ValueError, 'Unknown model revision'):
                e.compare_model_revisions(model, 1, 9, owner='alice')
            with self.assertRaises(ValueError):
                e.compare_model_revisions(model, 1, 3, owner='bob')


if __name__ == '__main__':
    unittest.main()
