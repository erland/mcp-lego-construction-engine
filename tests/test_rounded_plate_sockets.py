"""Partial native underside profiles on rounded plates and tiles."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.connector_profiles import remove_roundoff
from lego_engine.curved_sockets import FLAT_PLATE_SOURCE
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics, underside_stud_socket
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


PLATES = {
    '18980': {(x,8,-10) for x in (-30,-10,10,30)} | {(-50,8,10),(50,8,10)},
    '30357': {(0,8,40),(20,8,40),(40,8,0),(40,8,20)},
    '30565': {(-30,8,10),(-10,8,30),(-10,8,10),(-10,8,-10),(10,8,10)},
    '6003': {(-50,8,-10),(10,8,50),(-30,8,-10),(-10,8,-10),
             (10,8,-10),(10,8,10),(10,8,30)},
    '22888': {(-30,8,30),(30,8,30),(-50,8,10),(-30,8,-10),(-30,8,10),
              (-10,8,10),(10,8,10),(30,8,-10),(30,8,10),(50,8,10)},
}
TILES = {
    '5520': {(-10,8,10),(10,8,10)},
    '67095': {(-20,8,0),(0,8,-20),(0,8,20),(20,8,0)},
    '7212': {(x,8,z) for x in (-50,50) for z in (-10,10)}
            | {(x,8,z) for x in (-10,10) for z in (-50,50)}
            # Inner cells ringed by tubes, around the four native centre seats.
            | {(x,8,z) for x in (-30,-10,10,30) for z in (-30,-10,10,30)
               if max(abs(x),abs(z)) == 30},
}


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RoundedSockets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def test_partial_profiles_preserve_native_and_add_verified_seats(self):
        for part, expected in (PLATES | TILES).items():
            with self.subTest(part=part):
                native = remove_roundoff(self.mechanics.service.info(part+'.dat')).connectors
                final = self.mechanics.info(part).connectors
                before = {c.position for c in native if underside_stud_socket(c)}
                after = {c.position for c in final if underside_stud_socket(c)}
                self.assertTrue(before)
                self.assertTrue(set(native).issubset(final))
                self.assertEqual(after-before, expected)
                source = FLAT_PLATE_SOURCE if part in PLATES else 'cavity:curved_grid'
                self.assertEqual({c.position for c in final if c.source==source}, expected)
                for x,y,z in expected:
                    engine = Engine(self.mechanics)
                    model = engine.create_model()['model_id']
                    engine.seed_part(model,0,'3024')
                    exact = engine.diagnose_placement(model,1,part,position_ldu=(-x,-y,-z))
                    self.assertTrue(exact['valid'],exact)
                    self.assertEqual(len(exact['evidence']['matched_connections']),1)

    def test_standard_profiles_and_empty_regions(self):
        for part in ('3020','3023','35480','77850','11833','15535','66857'):
            with self.subTest(part=part):
                native = remove_roundoff(self.mechanics.service.info(part+'.dat')).connectors
                final = self.mechanics.info(part).connectors
                # Hollow studs that are open underneath also take a bar.
                self.assertEqual(set(native),{c for c in final if not c.source.startswith('through:')})
        for part, socket in [('18980',(-50,8,-10)),('18980',(50,8,-10)),
                             ('11833',(0,8,0)),
                             ('67095',(20,8,20))]:
            with self.subTest(part=part,socket=socket):
                engine = Engine(self.mechanics)
                model = engine.create_model()['model_id']
                engine.seed_part(model,0,'3024')
                self.assertFalse(any(c.position==socket and underside_stud_socket(c)
                                     for c in self.mechanics.info(part).connectors))
                exact = engine.diagnose_placement(model,1,part,position_ldu=tuple(-v for v in socket))
                self.assertFalse(exact['valid'],exact)

    def test_smooth_centre_cells_and_outline_offsets_mate(self):
        inner={(x,8,z) for x in (-10,10) for z in (-10,10)}
        self.assertTrue(inner <= {c.position for c in self.mechanics.info('66792').connectors
                                  if underside_stud_socket(c)})
        # A sticker shifts the outline; the part's own stud column wins.
        sockets={c.position for c in self.mechanics.info('3005d01').connectors
                 if underside_stud_socket(c)}
        self.assertEqual(sockets,{(0,24,0)})

    def test_three_identical_rounded_plates(self):
        engine = Engine(self.mechanics)
        model = engine.create_model(inventory={'18980':3})['model_id']
        anchor = engine.seed_part(model,0,'18980')['instance_id']
        for revision in (1,2):
            pos=(0,-8*revision,0)
            exact=engine.diagnose_placement(model,revision,'18980',position_ldu=pos)
            self.assertTrue(exact['valid'],exact)
            self.assertEqual(len(exact['evidence']['matched_connections']),10)
            wrong=engine.diagnose_placement(model,revision,'18980',position_ldu=(0,pos[1]-1,0))
            self.assertFalse(wrong['valid'],wrong)
            found=engine.find_placements(model,revision,'18980',
                placement_filter=PlacementFilter(position_ldu=pos,quarter_turns=[0]))
            self.assertEqual(len(found['candidates']),1,found)
            candidate=found['candidates'][0]
            self.assertEqual(candidate['contacts'],(anchor,))
            self.assertEqual(candidate['checks']['formblocks_overlap'],'verified')
            anchor=engine.add_part(model,revision,candidate['placement_id'])['instance_id']
        self.assertEqual(engine.inspect_model(model)['revision'],3)


class RoundedSocketsMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_preview_and_stack(self, call, session, ldraw):
        preview=await session.call_tool('preview_part',{'part_id':'18980','views':['bottom'],
                                                        'show_connectors':True})
        self.assertFalse(preview.isError,preview.content)
        meta=json.loads(preview.content[0].text)
        self.assertEqual(meta['image_count'],1)
        sockets={tuple(c['position_ldu']) for c in meta['connectors_local_ldu'] if c['kind']=='anti_stud'}
        self.assertTrue(PLATES['18980'] <= sockets)
        self.assertEqual(len(sockets),15)
        ref={'model_id':(await call('create_model',allowed_parts=['18980']))['model_id']}
        anchor=(await seed_first(call, **ref,expected_revision=0,part_id='18980'))['instance_id']
        args={**ref,'expected_revision':1,'part_id':'18980'}
        exact=await call('diagnose_placement',**args,position_ldu=[0,-8,0])
        self.assertTrue(exact['valid'],exact)
        self.assertEqual(len(exact['evidence']['matched_connections']),10)
        found=await call('find_placements',**args,anchor_id=anchor,position_ldu=[0,-8,0],quarter_turns=[0])
        self.assertEqual(len(found['candidates']),1,found)
        await call('add_part',**ref,expected_revision=1,placement_id=found['candidates'][0]['placement_id'])
        state=await call('inspect_model',**ref,expected_revision=2)
        self.assertEqual(state['pieces'][-1]['contacts'],[anchor])
