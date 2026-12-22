"""Historical views and edits with a detached snapshot repository test double."""
from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from lego_engine.mcp_server import http_app
from lego_engine.auth import Config, GoogleOAuth
from lego_engine.web import Portal, SESSION_COOKIE
from lego_engine.model_frame import ModelFrame
from test_auth import ORIGIN, SignedIdentity


class SnapshotRepository:
    """Test double for historical snapshots; real transaction tests use PostgreSQL."""
    def __init__(self):
        self.rows = {}

    def create(self, model_id, owner, snapshot):
        self.rows[model_id,owner] = [deepcopy(snapshot)]

    def load(self, model_id, owner):
        rows = self.rows.get((model_id,owner))
        return (len(rows)-1,deepcopy(rows[-1])) if rows else None

    def save(self, model_id, owner, revision, snapshot):
        rows = self.rows[model_id,owner]
        if len(rows)-1 != revision:
            raise ValueError('Stale revision')
        rows.append(deepcopy(snapshot))

    def load_revision(self, model_id, owner, revision):
        rows = self.rows.get((model_id,owner),[])
        return (deepcopy(rows[revision]),) if 0 <= revision < len(rows) else None

    def list_revisions(self, model_id, owner, limit, before_revision):
        rows = self.rows.get((model_id,owner))
        if rows is None:
            raise ValueError('Unknown model')
        return [dict(revision=i,saved_at='2026-12-22T10:00:00+00:00',
                     piece_count=len(s['pieces']),name=s['name'],backfilled=False,current=i==len(rows)-1)
                for i,s in reversed(list(enumerate(rows))) if before_revision is None or i<before_revision][:limit]

    def list_models(self, owner, limit, offset):
        rows = [dict(model_id=key,revision=len(s)-1,piece_count=len(s[-1]['pieces']),name=s[-1]['name'])
                for (key,who),s in reversed(list(self.rows.items())) if who==owner]
        return rows[offset:offset+limit]

    def model_roles(self, owner, model_ids):
        used = {g.get('source_model_id') for (key,who),s in self.rows.items() if who==owner
                for g in s[-1].get('submodels',{}).values()}
        return {key:dict(draft_origin=self.rows[key,owner][-1].get('draft_origin'),mounted_source=key in used)
                for key in model_ids if (key,owner) in self.rows}

    def delete(self, model_id, owner, revision):
        del self.rows[model_id,owner]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class HistoryReadTest(unittest.TestCase):
    def test_detached_history_and_web_routes(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN,'test-client','test-secret',frozenset({'alice@example.org'}),frozenset())
            oauth = GoogleOAuth(config,Path(cache)/'oauth',SignedIdentity(config))
            repository = SnapshotRepository()
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=repository)
            owner = 'alice'
            model_id = e.create_model(inventory={'3020':1,'3024':1},name='Original',owner=owner)['model_id']
            e.seed_part(model_id,0,'3020',owner=owner)
            original = e.inspect_model(model_id,owner=owner)
            original_mpd = e.export_model(model_id,1,owner=owner)
            chosen = e.find_placements(model_id,1,'3024',owner=owner)['candidates'][0]
            e.add_part(model_id,1,chosen['placement_id'],owner=owner)
            for revision in range(2,23):
                e.rename_model(model_id,revision,f'Bil {revision}',owner=owner)
            current = e.inspect_model(model_id,owner=owner)
            live = e._model(model_id,23,owner=owner)
            self.assertEqual(e.inspect_model(model_id,owner=owner,historical_revision=1),original)
            self.assertEqual(e.export_model(model_id,1,owner=owner,historical=True),original_mpd)
            self.assertIs(e._model(model_id,23,owner=owner),live)
            with self.assertRaisesRegex(ValueError,'Stale revision'):
                e.export_model(model_id,1,owner=owner)
            with self.assertRaisesRegex(ValueError,'Unknown model revision'):
                e.inspect_model(model_id,owner='bob',historical_revision=1)
            path = f'/models/{model_id}'
            with patch.object(Portal,'identity',new=AsyncMock(return_value=(owner,'alice@example.org'))), \
                 patch.object(Portal,'account',return_value=''), patch.object(Portal,'fields',return_value=''):
                with TestClient(http_app(e,oauth),base_url=ORIGIN,follow_redirects=False) as http:
                    history = http.get(path+'/history')
                    self.assertEqual(history.status_code,200)
                    self.assertIn(f'{path}/revisions/23',history.text)
                    self.assertIn('?before=4',history.text)
                    older = http.get(path+'/history?before=4')
                    self.assertIn(f'{path}/revisions/0',older.text)
                    self.assertNotIn(f'{path}/revisions/23',older.text)
                    historic = http.get(path+'/revisions/1')
                    self.assertEqual(historic.status_code,200)
                    self.assertIn('Original',historic.text)
                    self.assertIn('Historisk revision',historic.text)
                    self.assertNotIn('Spara namn',historic.text)
                    self.assertNotIn('Radera modell',historic.text)
                    self.assertIn(f'data-mesh="{path}/revisions/1/preview"',historic.text)
                    mesh = http.get(path+'/revisions/1/preview')
                    self.assertEqual(mesh.status_code,200)
                    self.assertEqual(mesh.content[:4],b'LEGO')
                    self.assertEqual(http.get(path+'/revisions/1/download').text,original_mpd['mpd'])
                    self.assertEqual(http.get(path+'/revisions/99').status_code,404)
                    self.assertEqual(http.get(path+'/revisions/0/preview').status_code,422)
                    self.assertEqual(http.get(path+'/preview?revision=1').status_code,409)
                    self.assertEqual(e.inspect_model(model_id,owner=owner),current)
                    e.delete_model(model_id,23,owner=owner)
                    self.assertEqual(http.get(path+'/revisions/1').status_code,404)

    def test_restore_and_copy_through_web_with_csrf_and_stale_confirmation(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN,'test-client','test-secret',frozenset({'alice@example.org'}),frozenset())
            oauth = GoogleOAuth(config,Path(cache)/'oauth',SignedIdentity(config))
            repository = SnapshotRepository()
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=repository)
            owner = 'alice'
            mid = e.create_model(inventory={'3020':1,'3024':2},name='Original',owner=owner)['model_id']
            e.seed_part(mid,0,'3020',owner=owner)
            e.set_model_frame(mid,1,ModelFrame('-z','-y','+x'),owner=owner)
            old = e.inspect_model(mid,owner=owner)
            chosen = e.find_placements(mid,2,'3024',owner=owner)['candidates'][0]
            e.add_part(mid,2,chosen['placement_id'],owner=owner)
            e.rename_model(mid,3,'Ny modell',owner=owner)
            path = f'/models/{mid}'
            source = path+'/revisions/2'
            token = 'session-token-for-local-test'
            csrf = Portal.csrf(token)
            with patch.object(Portal,'identity',new=AsyncMock(return_value=(owner,'alice@example.org'))) as identity:
                with TestClient(http_app(e,oauth),base_url=ORIGIN,follow_redirects=False) as http:
                    http.cookies.set(SESSION_COOKIE,token)
                    original = e.inspect_model(mid,owner=owner)
                    view = http.get(source)
                    self.assertIn('Skapa kopia från revision',view.text)
                    self.assertIn('Återställ revision',view.text)
                    self.assertEqual(http.get(source+'/copy').status_code,405)
                    confirm = http.get(source+'/restore')
                    self.assertEqual(confirm.status_code,200)
                    self.assertIn('Aktuell revision 4',confirm.text)
                    self.assertIn('name="revision" value="4"',confirm.text)
                    self.assertEqual(e.inspect_model(mid,owner=owner),original)
                    form = {'csrf':csrf,'revision':'4'}
                    self.assertEqual(http.post(source+'/restore',data={'revision':'4'}).status_code,403)
                    self.assertEqual(http.post(source+'/copy',data={'csrf':csrf,'revision':'2'},
                                               headers={'Origin':'https://other.example'}).status_code,403)
                    identity.return_value = None
                    self.assertEqual(http.post(source+'/restore',data=form).status_code,401)
                    identity.return_value = ('bob','bob@example.org')
                    self.assertEqual(http.post(source+'/restore',data=form).status_code,404)
                    self.assertEqual(http.post(source+'/copy',data={'csrf':csrf,'revision':'2'}).status_code,404)
                    identity.return_value = (owner,'alice@example.org')
                    e.rename_model(mid,4,'Samtidig ändring',owner=owner)
                    self.assertEqual(http.post(source+'/restore',data=form).status_code,409)
                    self.assertEqual(e.inspect_model(mid,owner=owner)['name'],'Samtidig ändring')
                    self.assertEqual(http.post(source+'/copy',data={'csrf':csrf,'revision':'3'}).status_code,400)
                    copied = http.post(source+'/copy',data={'csrf':csrf,'revision':'2'})
                    self.assertEqual(copied.status_code,303)
                    clone = copied.headers['location'].split('/')[-1]
                    self.assertNotEqual(mid,clone)
                    copy = e.inspect_model(clone,owner=owner)
                    self.assertEqual(copy['revision'],0)
                    self.assertEqual(copy['name'],'Original (kopia rev 2)')
                    self.assertEqual(copy['inventory'],old['inventory'])
                    self.assertEqual(copy['reference_frame'],old['reference_frame'])
                    self.assertNotEqual(copy['pieces'][0]['instance_id'],old['pieces'][0]['instance_id'])
                    self.assertEqual(e.inspect_model(mid,owner=owner)['revision'],5)
                    previous = e.inspect_model(mid,owner=owner)
                    self.assertTrue(e.find_placements(mid,5,'3024',owner=owner)['candidates'])
                    result = http.post(source+'/restore',data={'csrf':csrf,'revision':'5'})
                    self.assertEqual(result.status_code,303)
                    self.assertEqual(result.headers['location'],path)
                    restored = e.inspect_model(mid,owner=owner)
                    self.assertEqual(restored,{**old,'revision':6})
                    self.assertEqual(e.inspect_model(mid,owner=owner,historical_revision=5),previous)
                    self.assertEqual(e.inspect_model(mid,owner=owner,historical_revision=2),old)
                    self.assertEqual(e._model(mid,6,owner=owner).candidates,{})
                    self.assertEqual(http.post(path+'/revisions/6/restore',data={'csrf':csrf,'revision':'6'}).status_code,400)

    def test_restore_conflicting_commit_does_not_publish_historical_cache(self):
        with TemporaryDirectory() as cache:
            storage = SnapshotRepository()
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=storage)
            mid = e.create_model(inventory={'3020':1},owner='alice')['model_id']
            e.seed_part(mid,0,'3020',owner='alice')
            actual_save = storage.save
            def race(model_id,owner,revision,snapshot):
                latest_revision, latest = storage.load(model_id,owner)
                actual_save(model_id,owner,latest_revision,{**latest,'name':'Winner'})
                actual_save(model_id,owner,revision,snapshot)
            with patch.object(storage,'save',side_effect=race):
                with self.assertRaisesRegex(ValueError,'Stale revision'):
                    e.restore_revision(mid,1,0,owner='alice')
            latest = e.inspect_model(mid,owner='alice')
            self.assertEqual(latest['revision'],2)
            self.assertEqual(latest['name'],'Winner')
            self.assertEqual(len(latest['pieces']),1)
            self.assertEqual(len(storage.rows[mid,'alice']),3)

    def test_nested_historical_copy_remaps_instance_step_group_and_contact_ids(self):
        with TemporaryDirectory() as cache:
            storage = SnapshotRepository()
            e = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=storage)
            owner = 'alice'
            root = e.create_model(inventory={'3031':1,'3023':1,'3024':1},owner=owner)['model_id']
            built = e.build_step(root,0,[{'ref':'base','part_id':'3031','position_ldu':[0,0,0]}],
                                 dry_run=False,owner=owner)
            self.assertTrue(built['applied'],built)
            anchor = e.inspect_model(root,owner=owner)['pieces'][0]['instance_id']
            outer = e.create_submodel(root,1,'Outer',owner=owner)['model_id']
            seed = e.seed_part(outer,0,'3023',owner=owner)['instance_id']
            inner = e.create_submodel(outer,1,'Inner',owner=owner)['model_id']
            sub = e.seed_part(inner,0,'3024',owner=owner)['instance_id']
            chosen = e.find_submodel_placements(outer,1,inner,1,seed,source_anchor_id=sub,limit=1,owner=owner)
            e.add_submodel(outer,1,chosen['candidates'][0]['placement_id'],owner=owner)
            chosen = e.find_submodel_placements(root,1,outer,2,anchor,source_anchor_id=seed,limit=1,owner=owner)
            mounted = e.add_submodel(root,1,chosen['candidates'][0]['placement_id'],owner=owner)
            saved = deepcopy(storage.rows[root,owner][2])
            e.detach_submodel(root,2,mounted['submodel_id'],owner=owner)
            copied = e.copy_revision(root,2,owner=owner)['model_id']
            clone = storage.rows[copied,owner][0]
            ids = {p['id']:q['id'] for p,q in zip(saved['pieces'],clone['pieces'])}
            self.assertEqual(len(ids),len(set(ids.values())))
            self.assertFalse(set(ids)&set(ids.values()))
            groups = {old['submodel_id']:new['submodel_id'] for old,new in zip(saved['pieces'],clone['pieces'])
                      if 'submodel_id' in old}
            self.assertFalse(set(groups)&set(groups.values()))
            steps = {old['build_step_id']:new['build_step_id'] for old,new in zip(saved['pieces'],clone['pieces'])
                     if 'build_step_id' in old}
            self.assertTrue(steps)
            self.assertFalse(set(steps)&set(steps.values()))
            for old,new in zip(saved['pieces'],clone['pieces']):
                self.assertEqual(new['contacts'],[ids[c] for c in old['contacts']])
                self.assertEqual(new['pose'],old['pose'])
            for old,new in groups.items():
                parent = saved['submodels'][old].get('parent_submodel_id')
                self.assertEqual(clone['submodels'][new].get('parent_submodel_id'),groups.get(parent))
            self.assertEqual(clone['inventory'],saved['inventory'])
            self.assertIsNone(clone['transform_undo'])
            self.assertEqual(storage.rows[root,owner][2],saved)
            self.assertEqual(e.inspect_model(root,owner=owner)['revision'],3)
            restored = e.restore_revision(root,3,2,owner=owner)
            self.assertEqual(restored,{'revision':4,'restored_from_revision':2})
            self.assertEqual(storage.rows[root,owner][4],{**saved,'transform_undo':None})
            self.assertIsNone(e._model(root,4,owner=owner).transform_undo)
