"""Deep inverted-slope cavities with stop rings, ribs and bottom pins."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, underside_stud_socket
from lego_engine.coverage import analyze_coverage


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class InvertedSlopeSocketTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_generic_bottom_family_and_positive_and_negative_placements(self):
        m = self.mechanics
        for part, xs in (('3665b', (0,)), ('18759', (0,)),
                         ('3660b', (-10,10)), ('7261', (-10,10)), ('76959', (-10,10))):
            with self.subTest(part=part):
                raw = m.service.info(part+'.dat')
                self.assertFalse(any(underside_stud_socket(c) for c in raw.connectors))
                sockets = [c for c in m.info(part).connectors if underside_stud_socket(c)]
                self.assertEqual({c.position for c in sockets}, {(x,24,0) for x in xs})
                self.assertTrue(all(c.source == 'cavity:curved_grid' for c in sockets))
                self.assertIn('underside_stud_socket', m.capabilities(part))
                for x in xs:
                    engine = Engine(m)
                    model = engine.create_model()['model_id']
                    anchor = engine.seed_part(model,0,'3024')['instance_id']
                    pos = (-x,-24,0)
                    found = engine.find_placements(model,1,part,anchor_id=anchor,
                        placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
                    self.assertEqual(len(found['candidates']),1,found)
                    exact = engine.diagnose_placement(model,1,part,position_ldu=pos)
                    self.assertTrue(exact['valid'],exact)
                    self.assertFalse(engine.diagnose_placement(model,1,part,
                        position_ldu=(-x,-24,20))['valid'])
                    self.assertFalse(engine.diagnose_placement(model,1,part,
                        position_ldu=(-x,-23,0))['valid'])
                    engine.add_part(model,1,found['candidates'][0]['placement_id'])
                    self.assertEqual(engine.inspect_model(model)['pieces'][-1]['contacts'], (anchor,))

    def test_two_studs_engage_together_in_wider_family(self):
        for part in ('3660b','7261','76959','3747a','3747b','3660bp01'):
            with self.subTest(part=part):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                anchor = engine.seed_part(model,0,'3023')['instance_id']
                found = engine.find_placements(model,1,part,anchor_id=anchor,
                    placement_filter=PlacementFilter(position_ldu=(0,-24,0),quarter_turns=[0]))
                self.assertEqual(len(found['candidates']),1,found)
                exact = engine.diagnose_placement(model,1,part,position_ldu=(0,-24,0))
                self.assertTrue(exact['valid'],exact)
                self.assertEqual(len(exact['evidence']['matched_connections']),2)
                engine.add_part(model,1,found['candidates'][0]['placement_id'])

    def test_existing_molds_and_ambiguous_identity_remain_distinct(self):
        m = self.mechanics
        for part in ('3665a','2341'):
            self.assertEqual([c.position for c in m.info(part).connectors
                              if underside_stud_socket(c)],[(0,24,0)])
        r = analyze_coverage(m,[{'source':'rebrickable','id':'3665','quantity':4}],
                             rebrickable_metadata={'3665':{'name':'Brick Sloped Inverted 45 2 x 1',
                                 'ldraw_ids':['3665a','3665b']}})
        self.assertEqual(r['parts'][0]['status'],'connections_detected')
        self.assertIsNone(r['parts'][0]['part_id'])
        self.assertEqual(r['parts'][0]['mechanical_reference']['original_identity_status'],'ambiguous_identity')
        self.assertEqual(r['parts'][0]['mechanical_reference']['ldraw_ids'],['3665a','3665b'])
        # The exact model inventory still rejects ambiguity.
        from lego_engine.part_identity import resolve_inventory
        inventory=resolve_inventory(Engine(m),[{'source':'rebrickable','id':'3665','quantity':4,'color':1}])
        self.assertFalse(inventory['complete'])
        self.assertEqual(inventory['rows'][0]['status'],'ambiguous_id')
        # A conflicting reference or expected family must not be hidden.
        for metadata,expectations in (
                ({'ldraw_ids':['3665a','3665b','3004']},{}),
                ({'ldraw_ids':['3665a','3665b']},{'3665a':{'source':'test','connections':['clip']}})):
            conflict=analyze_coverage(m,[{'source':'rebrickable','id':'3665','quantity':4}],
                rebrickable_metadata={'3665':metadata},expectations=expectations)
            self.assertEqual(conflict['parts'][0]['status'],'ambiguous_identity')
        # Both top studs now have exactly the same placement profile.
        for part in ('3665a','3665b','3665'):
            self.assertEqual({c.position for c in m.info(part).connectors if c.kind=='stud'},
                             {(0,0,0),(0,0,-20)})
            e=Engine(m);model=e.create_model()['model_id']
            anchor=e.seed_part(model,0,part)['instance_id']
            r2=e.find_placements(model,1,'3024',anchor_id=anchor,
                placement_filter=PlacementFilter(position_ldu=(0,-8,-20),quarter_turns=[0]))
            self.assertEqual(len(r2['candidates']),1,r2)
            self.assertFalse(e.diagnose_placement(model,1,'3024',
                position_ldu=(0,-7,-20))['valid'])
            e.add_part(model,1,r2['candidates'][0]['placement_id'])
        self.assertEqual(r['summary']['quantity'],4)
