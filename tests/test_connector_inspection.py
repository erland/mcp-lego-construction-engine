"""Profile addresses agree across MCP views without changing model state."""
from dataclasses import replace
import json
import os
import unittest

from app.connect import Pose
from app.connect.connector import make
from app.connect.kinds import load
from app.connect.shape import PartInfo, PartShape
from types import SimpleNamespace

from lego_engine.connector_inspection import describe_profile
from mcp_test_support import MCPScenarioTestCase, mcp_scenario


class ConnectorProfileTest(unittest.TestCase):
    def test_identity_changes_with_effective_profile(self):
        mechanics = SimpleNamespace(service=SimpleNamespace(registry=load()))
        a = make('stud', (0,0,0), (0,-1,0))
        b = make('stud', (20,0,0), (0,-1,0))
        info = PartInfo('sample.dat', (a,b), PartShape(None,None,None,None))
        base = describe_profile(mechanics, info)
        moved = describe_profile(mechanics, info, pose=Pose.from_ldraw((20,8,0),(1,0,0,0,1,0,0,0,1)))
        self.assertEqual(base['connector_profile_version'], moved['connector_profile_version'])
        self.assertEqual([r['connector_id'] for r in moved['connectors']], ['c1','c2'])
        self.assertEqual(moved['connectors'][0]['position_ldu'], (20,8,0))
        self.assertEqual(moved['connectors'][0]['occupancy'], 'unknown')
        for change in ((b,a), (a,replace(b,length=3))):
            self.assertNotEqual(base['connector_profile_version'],
                                describe_profile(mechanics, replace(info,connectors=change))['connector_profile_version'])
        missing = describe_profile(mechanics, replace(info,found=False))
        self.assertIsNone(missing['connector_profile_version'])
        self.assertEqual(missing['connectors'], [])
        partial = describe_profile(mechanics, replace(info,connectors=(a,replace(b,length=float('nan')))))
        self.assertEqual(partial['connector_metadata'], 'partial')
        self.assertEqual(len(partial['connectors']), 1)


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConnectorMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_stud_addresses_and_occupancy(self, call, session, ldraw):
        async def preview(name, **args):
            result = await session.call_tool(name,args)
            self.assertFalse(result.isError, result)
            self.assertEqual(result.content[1].type, 'image')
            return json.loads(result.content[0].text)

        ref = {'model_id': (await call('create_model', inventory={'3020':1,'3024':1}))['model_id']}
        anchor = (await call('seed_part', **ref, expected_revision=0, part_id='3020'))['instance_id']
        catalog = await preview('preview_part',part_id='3020',show_connectors=True,quarter_turns=[0,2])
        local = {c['connector_id']:c for c in catalog['connectors_local_ldu']}
        self.assertTrue(all(c['occupancy']=='unknown' for c in local.values()))
        self.assertEqual([c['marker_number'] for c in local.values()],list(range(1,len(local)+1)))
        inspected = await call('inspect_model',**ref,expected_revision=1,include_connectors=True)
        seed = inspected['pieces'][0]
        self.assertEqual(seed['connector_profile_version'],catalog['connector_profile_version'])
        self.assertEqual({c['connector_id'] for c in seed['connectors']},set(local))
        self.assertTrue(all(c['occupancy']=='free' for c in seed['connectors']))
        options = await call('find_placements',**ref,expected_revision=1,part_id='3024',anchor_id=anchor,
                             position_ldu=[10,-8,10],quarter_turns=[0])
        candidate = await preview('preview_placements',**ref,expected_revision=1,
                                  placement_ids=[options['candidates'][0]['placement_id']],views=['top'],
                                  selection={'highlight_instance_ids':[anchor],'show_connectors':True})
        markers = candidate['candidates'][0]['visual_selection']['connector_markers']
        self.assertTrue(any(c['instance_id']=='candidate-1' for c in markers))
        self.assertTrue(all(c['occupancy']=='unknown' for c in markers if c['instance_id']=='candidate-1'))
        self.assertTrue(all(c['occupancy']=='free' for c in markers if c['instance_id']==anchor))
        await call('inspect_model',**ref,expected_revision=1,include_connectors=True)
        part = (await call('add_part',**ref,expected_revision=1,
                           placement_id=options['candidates'][0]['placement_id']))['instance_id']
        args = {**ref,'expected_revision':2}
        before = await call('inspect_model',**args)
        self.assertNotIn('connectors',before['pieces'][0])
        rows = (await call('inspect_model',**args,include_connectors=True))['pieces']
        studs = [c for c in rows[0]['connectors'] if c['kind']=='stud']
        self.assertEqual([c['position_ldu'] for c in studs if c['occupancy']=='occupied'],[[10,0,10]])
        self.assertTrue(any(c['occupancy']=='free' for c in studs))
        selected = await preview('preview_model',**args,views=['top'],
                                 selection={'highlight_instance_ids':[anchor],'hide_instance_ids':[part],
                                            'show_connectors':True})
        self.assertEqual([c['marker_number'] for c in selected['connector_markers']],
                         list(range(2,len(rows[0]['connectors'])+2)))
        self.assertEqual([{k:v for k,v in c.items() if k!='marker_number'} for c in selected['connector_markers']],
                         rows[0]['connectors'])
        self.assertEqual(await call('inspect_model',**args),before)
        await call('inspect_model',**args,include_connectors=True,limit=17,expect_error='at most 16')

    @mcp_scenario
    async def test_non_stud_families(self, call, session, ldraw):
        for target, moving, kind in [('32316','2780','pin'),('3705','56145','axle'),('30374','4085c','clip')]:
            ref = {'model_id': (await call('create_model',allowed_parts=[target,moving]))['model_id']}
            anchor = (await call('seed_part',**ref,expected_revision=0,part_id=target))['instance_id']
            options = await call('find_placements',**ref,expected_revision=1,part_id=moving,anchor_id=anchor)
            self.assertTrue(options['candidates'],(target,moving))
            await call('add_part',**ref,expected_revision=1,placement_id=options['candidates'][0]['placement_id'])
            rows = (await call('inspect_model',**ref,expected_revision=2,include_connectors=True))['pieces']
            for row in rows:
                self.assertTrue(row['connector_profile_version'])
                self.assertTrue(any(c['occupancy'] in ('occupied','occupied_segment') for c in row['connectors']),
                                (kind,row))
                self.assertTrue(any(c['compatible_kinds'] for c in row['connectors']))
