"""Creating a model in the portal, from unlimited stock or a set."""
import os
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from starlette.testclient import TestClient

from lego_engine.auth import CALLBACK, Config, GoogleOAuth
from lego_engine.engine import Engine
from lego_engine.mcp_server import http_app
from lego_engine.mechanics import Mechanics
from lego_engine.rebrickable_catalog import CatalogRefresh, import_catalog
from test_auth import ORIGIN, SignedIdentity
from test_set_inventory import FixtureMixin


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class WebNewModelTest(FixtureMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.write_fixture(
            colors=[(1, 'Blue', '0055BF', 'False'), (3, 'Imaginary', 'ABCDEF', 'False')],
            parts=[('alpha', 'Plate', 1, 'Plastic')],
            sets=[('42-1', 'Whole', 2025, 1, 2), ('46-1', 'Partly', 2025, 1, 3)],
            inventories=[(1, 1, '42-1'), (2, 1, '46-1')],
            inventory_parts=[(1, 'alpha', 1, 2, 'False'), (2, 'alpha', 1, 2, 'False'),
                             (2, 'alpha', 3, 1, 'False')],
            elements=[('100', 'alpha', 1, '3023'), ('101', 'alpha', 3, '3023')],
            inventory_minifigs=[], inventory_sets=[], part_relationships=[])
        import_catalog(self.root, self.database)

    def test_create_models(self):
        email = f'new-{uuid4().hex}@example.org'
        owner = 'subject-' + email
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({email}),
                        frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            oauth = GoogleOAuth(config, Path(cache) / 'oauth', SignedIdentity(config))
            app = http_app(engine, oauth, catalog_refresh=CatalogRefresh(self.database))
            with TestClient(app, base_url=ORIGIN, follow_redirects=False) as http:
                self.assertEqual(http.get('/new').status_code, 303)
                self.assertEqual(http.post('/new', data={'stock': 'unlimited'}).status_code, 401)
                state = parse_qs(urlparse(http.get('/login').headers['location']).query)['state'][0]
                http.get(CALLBACK, params={'code': email, 'state': state})
                self.assertIn('href="/new"', http.get('/').text)
                # The form tells that it is working while a set is fetched.
                page = http.get('/new')
                self.assertIn('data-busy', page.text)
                # A catalog is installed, so nothing says it is missing.
                self.assertNotIn('Ladda ned Rebrickable-katalogen', page.text)
                missing = http.get('/models/nothing')
                self.assertEqual(missing.status_code, 404)
                self.assertIn('aria-label="Huvudmeny"', missing.text)
                self.assertIn("script-src 'self'", page.headers['content-security-policy'])
                self.assertIn('busy-note', http.get('/static/forms.js').text)
                csrf = re.search(r'name="csrf" value="([^"]+)"', http.get('/new').text).group(1)

                def post(**data):
                    return http.post('/new', data={'csrf': csrf, **data})

                def created(response):
                    self.assertEqual(response.status_code, 303, response.text)
                    model_id = re.fullmatch(r'/models/(\w+)/build', response.headers['location']).group(1)
                    return engine.model_details(model_id, owner=owner)

                self.assertEqual(http.post('/new', data={'stock': 'unlimited'}).status_code, 403)
                free = created(post(stock='unlimited', name='Fri'))
                self.assertEqual((free['name'], free['inventory_mode']), ('Fri', 'unlimited'))
                whole = created(post(stock='set', set_number='42'))
                self.assertEqual(whole['name'], 'Whole')
                self.assertEqual([(r['color'], r['total']) for r in whole['inventory']], [(1, 2)])

                # A part that cannot be used is shown before anything is created.
                before = len(engine.list_models(owner=owner))
                asked = post(stock='set', set_number='46', name='Min')
                self.assertEqual(asked.status_code, 200)
                self.assertIn('2 av 3 delar kan användas', asked.text)
                self.assertIn('1 delar utelämnas', asked.text)
                self.assertEqual(len(engine.list_models(owner=owner)), before)
                partly = created(post(stock='set', set_number='46', name='Min', confirm='1'))
                self.assertEqual(partly['name'], 'Min')

                missing = post(stock='set', set_number='999')
                self.assertEqual(missing.status_code, 400)
                self.assertIn('href="/catalog"', missing.text)
                self.assertEqual(post(stock='set', set_number='abc').status_code, 400)
                self.assertEqual(post(stock='other').status_code, 400)
