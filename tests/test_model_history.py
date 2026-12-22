"""Read-only historical views with a detached snapshot repository test double."""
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
from lego_engine.web import Portal
from test_auth import ORIGIN, SignedIdentity


class SnapshotRepository:
    """Test double for historical reads only; real transaction tests use PostgreSQL."""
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
