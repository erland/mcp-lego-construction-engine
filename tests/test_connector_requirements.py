"""Hard versioned connector requirements verified by search, diagnosis and commit."""
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


def requirement(target, connector, source=None):
    row = {'target_instance_id': target['instance_id'], 'target_connector_id': connector['connector_id'],
           'target_profile_version': connector['profile_version']}
    if source is not None:
        row.update(source_connector_id=source['connector_id'],source_profile_version=source['profile_version'])
    return row


def by_index(rows, index):
    return next(c for c in rows if c['connector_id']==f'c{index+1}')


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConnectorRequirementsMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_two_explicit_studs_and_candidate_identity(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model',inventory={'3020':1,'3023':2}))['model_id']}
        anchor = (await seed_first(call, **ref,expected_revision=0,part_id='3020'))['instance_id']
        args = {**ref,'expected_revision':1}
        before = await call('inspect_model',**args)
        target = (await call('inspect_model',**args,include_connectors=True))['pieces'][0]
        studs = sorted((c for c in target['connectors'] if c['kind']=='stud'),key=lambda c:c['position_ldu'])
        # Choose two specific adjacent studs; do not supply mounting height.
        pair = next((a,b) for a in studs for b in studs if a['position_ldu'][2]==b['position_ldu'][2]
                    and b['position_ldu'][0]-a['position_ldu'][0]==20)
        requirements = [requirement(target,c) for c in pair]
        found = await call('find_placements',**args,part_id='3023',connector_requirements=requirements,limit=64)
        self.assertTrue(found['candidates'],found)
        self.assertGreater(found['search']['filtered_by'].get('required_connectors',0),0)
        self.assertTrue(all(c['connector_requirements']['satisfied'] for c in found['candidates']))
        chosen = found['candidates'][0]
        # Verify exact source connector IDs through the shared profile namespace.
        image = await session.call_tool('preview_part',{'part_id':'3023','show_connectors':True,'quarter_turns':[0]})
        self.assertFalse(image.isError,image)
        source_rows = json.loads(image.content[0].text)['connectors_local_ldu']
        source_by_id = {c['connector_id']:c for c in source_rows}
        paired = [requirement(target,c,source_by_id[r['matched_source_connector_ids'][0]])
                  for c,r in zip(pair,chosen['connector_requirements']['requirements'])]
        exact = {'position_ldu':chosen['position_ldu'],'rotation_ldraw':chosen['rotation_ldraw']}
        good = await call('diagnose_placement',**args,part_id='3023',connector_requirements=paired,**exact)
        self.assertTrue(good['valid'],good)
        swapped = [dict(paired[0],source_connector_id=paired[1]['source_connector_id']),paired[1]]
        bad = await call('diagnose_placement',**args,part_id='3023',connector_requirements=swapped,**exact)
        self.assertFalse(bad['valid'])
        self.assertIn('required_connector_missing',bad['reasons'])
        self.assertEqual(bad['mechanical_status'],'verified')
        guarded = await call('find_placements',**args,part_id='3023',connector_requirements=paired,**exact)
        self.assertTrue(guarded['candidates'],guarded)
        guarded_id = guarded['candidates'][0]['placement_id']
        ordinary = await call('find_placements',**args,part_id='3023',**exact)
        self.assertNotEqual(guarded_id,ordinary['candidates'][0]['placement_id'])
        again = await call('find_placements',**args,part_id='3023',connector_requirements=paired,**exact)
        self.assertEqual(again['candidates'][0]['placement_id'],guarded_id)
        # Find a physically valid alternative touching exactly one requested stud.
        ordinary_all = await call('find_placements',**args,part_id='3023',anchor_id=anchor,limit=64)
        one = None
        for c in ordinary_all['candidates']:
            d = await call('diagnose_placement',**args,part_id='3023',
                           position_ldu=c['position_ldu'],rotation_ldraw=c['rotation_ldraw'],
                           connector_requirements=requirements)
            if sum(r['status']=='matched' for r in d['connector_requirements']['requirements'])==1:
                one = d
                break
        self.assertIsNotNone(one)
        self.assertFalse(one['valid'])
        # Invalid versions and non-existent addresses are rejected, not silently relaxed.
        for change,error in [({'target_profile_version':'0'*64},'Stale target'),
                             ({'target_connector_id':'c99999'},'Unknown connector ID'),
                             ({'target_instance_id':'not-mounted'},'Unknown connector target')]:
            await call('find_placements',**args,part_id='3023',connector_requirements=[dict(requirements[0],**change)],
                       expect_error=error)
        await call('find_placements',**args,part_id='3023',
                   connector_requirements=[dict(paired[0],source_profile_version='0'*64)],expect_error='Stale source')
        self.assertEqual(await call('inspect_model',**args),before)
        placed = await call('add_part',**args,placement_id=guarded_id)
        self.assertTrue(placed['connector_requirements']['satisfied'])
        await call('add_part',**ref,expected_revision=2,placement_id=guarded_id,expect_error='Unknown placement')

    @mcp_scenario
    async def test_windscreen_without_mounting_height(self, call, session, ldraw):
        ref = {'model_id':(await call('create_model',allowed_parts=['3020','18973']))['model_id']}
        anchor = (await seed_first(call, **ref,expected_revision=0,part_id='3020'))['instance_id']
        args = {**ref,'expected_revision':1,'part_id':'18973','color':40}
        exact = await call('diagnose_placement',**args,position_ldu=[0,-32,90])
        self.assertTrue(exact['valid'],exact)
        target = (await call('inspect_model',**ref,expected_revision=1,include_connectors=True))['pieces'][0]
        matches = exact['evidence']['matched_connections']
        self.assertEqual(len(matches),2)
        reqs = [requirement(target,by_index(target['connectors'],c['existing_connector_index'])) for c in matches]
        found = await call('find_placements',**args,connector_requirements=reqs,quarter_turns=[0],limit=64)
        self.assertTrue(found['candidates'],found)
        pose = next(c for c in found['candidates'] if c['position_ldu']==[0,-32,90])
        self.assertTrue(pose['connector_requirements']['satisfied'])
        committed = await call('add_part',**ref,expected_revision=1,placement_id=pose['placement_id'])
        self.assertTrue(committed['connector_requirements']['satisfied'])

    @mcp_scenario
    async def test_pins_axles_and_bar_clips(self, call, session, ldraw):
        for target_part, moving_part in [('32316','2780'),('3705','56145'),('30374','4085c')]:
            ref = {'model_id':(await call('create_model',allowed_parts=[target_part,moving_part]))['model_id']}
            anchor = (await seed_first(call, **ref,expected_revision=0,part_id=target_part))['instance_id']
            args = {**ref,'expected_revision':1}
            ordinary = (await call('find_placements',**args,part_id=moving_part,anchor_id=anchor))['candidates'][0]
            exact = {'position_ldu':ordinary['position_ldu'],'rotation_ldraw':ordinary['rotation_ldraw']}
            diag = await call('diagnose_placement',**args,part_id=moving_part,**exact)
            match = next(c for c in diag['evidence']['matched_connections'] if c['instance_id']==anchor)
            target = (await call('inspect_model',**args,include_connectors=True))['pieces'][0]
            image = await session.call_tool('preview_part',{'part_id':moving_part,'show_connectors':True,'quarter_turns':[0]})
            self.assertFalse(image.isError,image)
            source = json.loads(image.content[0].text)['connectors_local_ldu']
            req = requirement(target,by_index(target['connectors'],match['existing_connector_index']),
                              by_index(source,match['moving_connector_index']))
            result = await call('find_placements',**args,part_id=moving_part,connector_requirements=[req],**exact)
            self.assertTrue(result['candidates'],(target_part,moving_part,result))
            committed = await call('add_part',**args,placement_id=result['candidates'][0]['placement_id'])
            self.assertTrue(committed['connector_requirements']['satisfied'])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ConnectorCommitTest(unittest.TestCase):
    def test_commit_rechecks_pairs_even_if_pose_remains_mechanically_valid(self):
        with TemporaryDirectory() as cache:
            m = Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache))
            e = Engine(m)
            model = e.create_model(inventory={'3020':1,'3024':1})['model_id']
            anchor = e.seed_part(model,0,'3020')['instance_id']
            target = e.inspect_model(model,include_connectors=True)['pieces'][0]
            c = next(c for c in target['connectors'] if c['kind']=='stud')
            req = requirement(target,c)
            candidates = e.find_placements(model,1,'3024',connector_requirements=[req])['candidates']
            self.assertTrue(candidates)
            selected = candidates[0]['placement_id']
            before = e.inspect_model(model)
            actual = m.check
            def lose_pair(*args,**kwargs):
                result = actual(*args,**kwargs)
                if kwargs.get('matched_pairs') is not None:
                    kwargs['matched_pairs'].clear()
                return result
            with patch.object(m,'check',side_effect=lose_pair):
                with self.assertRaisesRegex(ValueError,'required connectors'):
                    e.add_part(model,1,selected)
            self.assertEqual(e.inspect_model(model),before)
            # Guard also binds the source profile even when no source ID was supplied.
            original = m.info
            def changed_info(part_id):
                info = original(part_id)
                return replace(info,connectors=tuple(reversed(info.connectors))) if part_id=='3024' else info
            with patch.object(m,'info',side_effect=changed_info):
                with self.assertRaisesRegex(ValueError,'Stale source connector profile version'):
                    e.add_part(model,1,selected)
            self.assertEqual(e.inspect_model(model),before)
            self.assertTrue(e.add_part(model,1,selected)['connector_requirements']['satisfied'])
