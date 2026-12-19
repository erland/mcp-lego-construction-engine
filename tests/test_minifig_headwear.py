"""Standard heads and rigid headwear use source-derived stud seats."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, underside_stud_socket
from lego_engine.coverage import analyze_coverage


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class MinifigHeadwearTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_heads_can_mount_on_standard_stud_and_accept_headwear(self):
        for head in ('3626a', '3626b', '3626c', '3626cp79'):
            with self.subTest(head=head):
                m = self.mechanics
                self.assertEqual(set(m.capabilities(head)), {'top_stud','underside_stud_socket'})
                engine = Engine(m)
                model = engine.create_model()['model_id']
                base = engine.seed_part(model,0,'3024')['instance_id']
                choices = engine.find_placements(model,1,head,anchor_id=base,
                    placement_filter=PlacementFilter(position_ldu=(0,-24,0),quarter_turns=[0]))
                self.assertEqual(len(choices['candidates']),1,choices)
                anchor = engine.add_part(model,1,choices['candidates'][0]['placement_id'])['instance_id']
                choices = engine.find_placements(model,2,'11303',anchor_id=anchor,
                    placement_filter=PlacementFilter(position_ldu=(0,-24,0),quarter_turns=[0]))
                self.assertEqual(len(choices['candidates']),1,choices)
                engine.add_part(model,2,choices['candidates'][0]['placement_id'])
                self.assertEqual(engine.inspect_model(model)['pieces'][-1]['contacts'], (anchor,))

    def test_headwear_real_openings_and_negative_poses(self):
        m = self.mechanics
        for part in ('11303','3844','3901','87995','3834','13787','10164','101777',
                     '10048','46534','3629'):
            with self.subTest(part=part):
                self.assertEqual([c.position for c in m.info(part).connectors
                                  if underside_stud_socket(c)],[(0,0,0)])
                engine = Engine(m)
                model = engine.create_model()['model_id']
                anchor = engine.seed_part(model,0,'3626c')['instance_id']
                choices = engine.find_placements(model,1,part,anchor_id=anchor,
                    placement_filter=PlacementFilter(position_ldu=(0,0,0),quarter_turns=[0]))
                self.assertEqual(len(choices['candidates']),1,choices)
                self.assertFalse(engine.diagnose_placement(model,1,part,
                    position_ldu=(0,-1,0))['valid'])
                self.assertFalse(engine.diagnose_placement(model,1,part,
                    position_ldu=(20,0,0))['valid'])
                engine.add_part(model,1,choices['candidates'][0]['placement_id'])

    def test_remaining_gaps_are_not_accepted(self):
        m = self.mechanics
        self.assertFalse(m.capabilities('76382'))  # body connection families, next step
        self.assertIsNone(m.catalog_part('973'))  # torso
        self.assertFalse(m.capabilities('10908'))  # visor without verified socket
        engine = Engine(m)
        model = engine.create_model()['model_id']
        anchor = engine.seed_part(model,0,'3626c')['instance_id']
        self.assertFalse(engine.find_placements(model,1,'60747',anchor_id=anchor)['candidates'])
        report = analyze_coverage(m,[{'source':'ldraw','id':'11303','quantity':1}])
        part = report['parts'][0]
        self.assertEqual(part['status'],'partial')
        self.assertIn('headwear_accessory_pin_socket',part['missing_expected_connections'])
