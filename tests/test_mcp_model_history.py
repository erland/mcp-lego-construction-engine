"""MCP protocol access to the same snapshots and mounted groups as the portal."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session

from lego_engine.auth import Config, GoogleOAuth
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.mcp_server import server_for
from lego_engine.part_transform import PartReplacement
from test_auth import ORIGIN, SignedIdentity
from test_model_history import SnapshotRepository
from test_thumbnail import read_png
from base64 import b64decode


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ModelHistoryMCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_history_mounted_groups_and_owner_isolation(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN,'test-client','test-secret',frozenset({'alice@example.org'}),frozenset())
            oauth = GoogleOAuth(config,Path(cache)/'oauth',SignedIdentity(config))
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=SnapshotRepository())
            owner = 'alice'
            root = e.create_model(inventory={'3031':1,'3023':1,'3024':1},name='Parent',owner=owner)['model_id']
            anchor = e.seed_part(root,0,'3031',owner=owner)['instance_id']
            outer = e.create_submodel(root,1,'Outer',owner=owner)['model_id']
            seed = e.seed_part(outer,0,'3023',owner=owner)['instance_id']
            inner = e.create_submodel(outer,1,'Inner',owner=owner)['model_id']
            part = e.seed_part(inner,0,'3024',owner=owner)['instance_id']
            choice = e.find_submodel_placements(outer,1,inner,1,seed,source_anchor_id=part,limit=1,owner=owner)
            e.add_submodel(outer,1,choice['candidates'][0]['placement_id'],owner=owner)
            choice = e.find_submodel_placements(root,1,outer,2,anchor,source_anchor_id=seed,limit=1,owner=owner)
            group = e.add_submodel(root,1,choice['candidates'][0]['placement_id'],owner=owner)['submodel_id']
            group_view = e.mounted_submodel_view(root,group,expected_revision=2,owner=owner)
            nested = group_view['submodels'][0]['submodel_id']
            nested_piece = e.mounted_submodel_view(root,nested,expected_revision=2,owner=owner)['pieces'][0]
            historical = e.inspect_model(root,owner=owner)
            original_mpd = e.export_model(root,2,owner=owner)
            self.assertTrue(e.replace_parts(root,2,[PartReplacement(instance_id=nested_piece['instance_id'],color=4)],
                                            owner=owner)['applied'])
            current = e.inspect_model(root,owner=owner)
            ref = {'model_id':root}
            token = SimpleNamespace(resource=config.resource, subject=owner)
            with patch('lego_engine.mcp_server.get_access_token', return_value=token) as auth:
                async with create_connected_server_and_client_session(server_for(e,oauth)) as session:
                    async def call(name, error=None, **args):
                        result = await session.call_tool(name,args)
                        if error is not None:
                            self.assertTrue(result.isError,(name,result))
                            self.assertIn(error,result.content[0].text)
                            return
                        self.assertFalse(result.isError,(name,result))
                        return result.structuredContent

                    async def preview(**args):
                        result = await session.call_tool('preview_model',args)
                        self.assertFalse(result.isError,result)
                        meta = json.loads(result.content[0].text)
                        self.assertEqual(meta['image_count'],1)
                        self.assertEqual(result.content[1].mimeType,'image/png')
                        read_png(b64decode(result.content[1].data))
                        return meta,result.content[1].data

                    tools = {t.name:t for t in (await session.list_tools()).tools}
                    self.assertTrue(tools['restore_model_revision'].annotations.destructiveHint)
                    self.assertTrue(tools['inspect_mounted_submodel'].annotations.readOnlyHint)
                    rows = (await call('list_model_revisions',**ref,limit=2))['result']
                    self.assertEqual([r['revision'] for r in rows],[3,2])
                    self.assertTrue(rows[0]['current'])
                    page = (await call('list_model_revisions',**ref,before_revision=2))['result']
                    self.assertEqual([r['revision'] for r in page],[1,0])
                    legacy = (await call('list_models'))['result']
                    self.assertTrue(all('draft_origin' not in row for row in legacy))
                    roles = {r['model_id']:r for r in (await call('list_models',include_roles=True))['result']}
                    self.assertTrue(roles[outer]['mounted_source'])
                    self.assertEqual(roles[outer]['draft_origin']['parent_model_id'],root)
                    old = await call('inspect_model',**ref,historical_revision=2)
                    self.assertEqual(old.pop('historical_revision'),2)
                    self.assertEqual(old,json.loads(json.dumps(historical)))
                    exported = await call('export_model',**ref,historical_revision=2)
                    self.assertEqual(exported['sha256'],original_mpd['sha256'])
                    self.assertEqual(exported['filename'],'model-rev-2.mpd')
                    self.assertEqual(exported['mpd'],original_mpd['mpd'])
                    await call('inspect_model',**ref,expected_revision=2,error='Stale revision')
                    await call('export_model',**ref,expected_revision=2,error='Stale revision')
                    await call('preview_model',**ref,expected_revision=2,error='Stale revision')
                    for tool in ('inspect_model','preview_model','export_model','inspect_mounted_submodel'):
                        extra = {'submodel_id':group} if tool=='inspect_mounted_submodel' else {}
                        await call(tool,**ref,**extra,expected_revision=3,historical_revision=2,error='either' if tool=='inspect_model' else 'exactly one')
                    for tool in ('preview_model','export_model','inspect_mounted_submodel'):
                        extra = {'submodel_id':group} if tool=='inspect_mounted_submodel' else {}
                        await call(tool,**ref,**extra,error='exactly one')
                    present = await call('inspect_mounted_submodel',**ref,submodel_id=nested,expected_revision=3)
                    self.assertEqual(present['pieces'][0]['instance_id'],nested_piece['instance_id'])
                    self.assertEqual(present['bom'][0]['color'],4)
                    self.assertEqual(present['parent_group']['submodel_id'],group)
                    old = await call('inspect_mounted_submodel',**ref,submodel_id=nested,historical_revision=2)
                    self.assertEqual(old['bom'][0]['color'],nested_piece['color'])
                    meta,img = await preview(**ref,submodel_id=group,expected_revision=3)
                    self.assertEqual(meta['visible_count'],2)
                    self.assertEqual(meta['mounted_submodel']['submodel_id'],group)
                    old_meta,old_img = await preview(**ref,submodel_id=group,historical_revision=2)
                    self.assertEqual(old_meta['historical_revision'],2)
                    self.assertNotEqual(img,old_img)
                    nmeta,_ = await preview(**ref,submodel_id=nested,expected_revision=3,
                                            selection={'highlight_recent':1,'show_connectors':True})
                    self.assertEqual(nmeta['visible_count'],1)
                    self.assertEqual(nmeta['labels'][0]['instance_id'],nested_piece['instance_id'])
                    self.assertTrue(any(c['occupancy']=='occupied' for c in nmeta['connector_markers']))
                    await call('preview_model',**ref,submodel_id=nested,expected_revision=3,
                               selection={'highlight_instance_ids':[anchor]},error='Unknown visual instance')
                    await call('inspect_mounted_submodel',**ref,submodel_id='unknown',expected_revision=3,error='Unknown mounted submodel')
                    await preview(**ref,historical_revision=2)
                    auth.return_value = SimpleNamespace(resource=config.resource,subject='bob')
                    for name,args in [
                        ('list_model_revisions',{}),('inspect_model',{'historical_revision':2}),
                        ('export_model',{'historical_revision':2}),('preview_model',{'historical_revision':2}),
                        ('inspect_mounted_submodel',{'historical_revision':2,'submodel_id':group}),
                        ('copy_model_revision',{'source_revision':2}),
                        ('restore_model_revision',{'source_revision':2,'expected_revision':3}),
                    ]:
                        await call(name,**ref,**args,error='Unknown model')
                    auth.return_value = None
                    await call('list_model_revisions',**ref,error='Authentication required')
                    auth.return_value = token
                    self.assertEqual(e.inspect_model(root,owner=owner),current)
                    await call('restore_model_revision',**ref,expected_revision=2,source_revision=1,error='Stale revision')
                    await call('restore_model_revision',**ref,expected_revision=3,source_revision=3,error='earlier')
                    clone = await call('copy_model_revision',**ref,source_revision=2)
                    copy = e.inspect_model(clone['model_id'],owner=owner)
                    self.assertEqual(copy['revision'],0)
                    self.assertEqual(copy['inventory'],historical['inventory'])
                    self.assertNotEqual(copy['submodels'][0]['submodel_id'],group)
                    self.assertEqual(e.inspect_model(root,owner=owner),current)
                    # Source deletion cannot invalidate mounted geometry or its historical provenance.
                    e.delete_model(inner,1,owner=owner)
                    e.delete_model(outer,2,owner=owner)
                    await preview(**ref,submodel_id=group,expected_revision=3)
                    restored = await call('restore_model_revision',**ref,expected_revision=3,source_revision=2)
                    self.assertEqual(restored['revision'],4)
                    self.assertEqual(restored['restored_from_revision'],2)
                    back = e.inspect_model(root,owner=owner)
                    self.assertEqual(back,{**historical,'revision':4})
                    self.assertEqual(e.inspect_model(root,owner=owner,historical_revision=3),current)

    async def test_no_history_without_storage(self):
        with TemporaryDirectory() as cache:
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)))
            mid = e.create_model()['model_id']
            async with create_connected_server_and_client_session(server_for(e)) as session:
                result = await session.call_tool('list_model_revisions',{'model_id':mid})
                self.assertTrue(result.isError)
                self.assertIn('requires PostgreSQL',result.content[0].text)
                result = await session.call_tool('inspect_model',{'model_id':mid,'historical_revision':0})
                self.assertTrue(result.isError)
                self.assertIn('Unknown model revision',result.content[0].text)
