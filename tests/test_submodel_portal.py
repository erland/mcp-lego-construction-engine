"""Mounted submodels are views of a parent revision, not aliases of their sources."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from lego_engine.auth import Config, GoogleOAuth
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.mcp_server import http_app
from lego_engine.part_transform import PartReplacement
from lego_engine.preview import HEADER
from lego_engine.web import Portal, SESSION_COOKIE
from test_auth import ORIGIN, SignedIdentity
from test_model_history import SnapshotRepository


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelPortalTest(unittest.TestCase):
    def test_nested_group_actual_state_history_and_roles(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN,'test-client','test-secret',frozenset({'alice@example.org'}),frozenset())
            oauth = GoogleOAuth(config,Path(cache)/'oauth',SignedIdentity(config))
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=SnapshotRepository())
            owner = 'alice'
            root = e.create_model(inventory={'3031':1,'3023':1,'3024':1},name='Huvudmodell',owner=owner)['model_id']
            anchor = e.seed_part(root,0,'3031',owner=owner)['instance_id']
            outer = e.create_submodel(root,1,'Outer',owner=owner)['model_id']
            seed = e.seed_part(outer,0,'3023',owner=owner)['instance_id']
            inner = e.create_submodel(outer,1,'Inner',owner=owner)['model_id']
            sub = e.seed_part(inner,0,'3024',owner=owner)['instance_id']
            chosen = e.find_submodel_placements(outer,1,inner,1,seed,source_anchor_id=sub,limit=1,owner=owner)
            e.add_submodel(outer,1,chosen['candidates'][0]['placement_id'],owner=owner)
            chosen = e.find_submodel_placements(root,1,outer,2,anchor,source_anchor_id=seed,limit=1,owner=owner)
            mounted = e.add_submodel(root,1,chosen['candidates'][0]['placement_id'],owner=owner)
            group = mounted['submodel_id']
            previous = e.inspect_model(root,owner=owner)
            outer_view = e.mounted_submodel_view(root,group,owner=owner,expected_revision=2)
            self.assertEqual(len(outer_view['pieces']),2)
            nested = outer_view['submodels'][0]['submodel_id']
            nested_view = e.mounted_submodel_view(root,nested,owner=owner,expected_revision=2)
            self.assertEqual(len(nested_view['pieces']),1)
            self.assertEqual(nested_view['parent_group']['submodel_id'],group)
            self.assertNotIn(anchor,{p['instance_id'] for p in outer_view['pieces']})
            roles = {r['model_id']:r for r in e.list_portal_models(owner=owner)}
            self.assertIsNone(roles[root]['draft_origin'])
            self.assertTrue(roles[outer]['mounted_source'])
            self.assertTrue(roles[inner]['mounted_source'])
            self.assertEqual(roles[outer]['draft_origin']['parent_model_id'],root)
            self.assertNotIn('draft_origin',e.list_models(owner=owner)[0])
            self.assertEqual(e.list_portal_models(owner='bob'),[])
            copied = e.duplicate_model(outer,2,owner=owner)['model_id']
            roles = {r['model_id']:r for r in e.list_portal_models(owner=owner)}
            self.assertIsNone(roles[copied]['draft_origin'])
            source_before = e.inspect_model(inner,owner=owner)
            result = e.replace_parts(root,2,[PartReplacement(instance_id=nested_view['pieces'][0]['instance_id'],
                                                color=4)],dry_run=False,owner=owner)
            self.assertTrue(result['applied'],result)
            self.assertEqual(e.inspect_model(inner,owner=owner),source_before)
            current = e.mounted_submodel_view(root,nested,owner=owner,expected_revision=3)
            self.assertEqual(current['bom'][0]['color'],4)
            self.assertEqual(e.mounted_submodel_view(root,nested,owner=owner,historical_revision=2),nested_view)
            base = f'/models/{root}'
            path = base+f'/submodels/{group}'
            historical = base+f'/revisions/2/submodels/{group}'
            with patch.object(Portal,'identity',new=AsyncMock(return_value=(owner,'alice@example.org'))) as identity:
                with TestClient(http_app(e,oauth),base_url=ORIGIN,follow_redirects=False) as http:
                    http.cookies.set(SESSION_COOKIE,'session-test')
                    home = http.get('/')
                    self.assertIn('Delmodellutkast',home.text)
                    self.assertIn('Källmodell till monterad delmodell',home.text)
                    self.assertIn('Detta är ett fristående original',http.get(f'/models/{outer}').text)
                    detail = http.get(base)
                    self.assertIn(path+'?revision=3',detail.text)
                    view = http.get(path+'?revision=3')
                    self.assertEqual(view.status_code,200)
                    self.assertIn('Dellista för delmodellen',view.text)
                    self.assertIn(base+f'/submodels/{nested}?revision=3',view.text)
                    old = http.get(historical)
                    self.assertEqual(old.status_code,200)
                    self.assertIn(base+f'/revisions/2/submodels/{nested}',old.text)
                    mesh = http.get(path+'/preview?revision=3')
                    old_mesh = http.get(historical+'/preview')
                    child_mesh = http.get(base+f'/submodels/{nested}/preview?revision=3')
                    self.assertEqual(mesh.status_code,200)
                    self.assertEqual(old_mesh.status_code,200)
                    self.assertEqual(child_mesh.status_code,200)
                    self.assertEqual(mesh.content[:4],b'LEGO')
                    self.assertNotEqual(mesh.content,old_mesh.content)
                    self.assertLess(HEADER.unpack_from(child_mesh.content)[1],HEADER.unpack_from(mesh.content)[1])
                    self.assertEqual(http.get(path+'?revision=2').status_code,409)
                    self.assertEqual(http.get(path+'/preview?revision=2').status_code,409)
                    self.assertEqual(http.get(base+'/submodels/unknown?revision=3').status_code,404)
                    identity.return_value = ('bob','bob@example.org')
                    self.assertEqual(http.get(path+'?revision=3').status_code,404)
                    self.assertEqual(http.get(historical+'/preview').status_code,404)
                    identity.return_value = None
                    self.assertEqual(http.get(path+'/preview?revision=3').status_code,401)
                    identity.return_value = (owner,'alice@example.org')
                    e.delete_model(inner,1,owner=owner)
                    e.delete_model(outer,2,owner=owner)
                    self.assertEqual(http.get(path+'?revision=3').status_code,200)
                    self.assertEqual(http.get(historical+'/preview').status_code,200)
                    self.assertEqual(e.inspect_model(root,owner=owner)['revision'],3)
                    self.assertEqual(e.inspect_model(root,owner=owner,historical_revision=2),previous)
