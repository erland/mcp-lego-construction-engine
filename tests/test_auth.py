"""Exercise the actual OAuth and HTTP MCP routes with a local Google signing key."""
from base64 import urlsafe_b64encode, b64decode
import json
from hashlib import sha256
import os
from pathlib import Path
import tempfile
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from re import search

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from starlette.testclient import TestClient

from lego_engine.auth import CALLBACK, GOOGLE_ISSUERS, SCOPE, Config, GoogleIdentity, GoogleOAuth
from lego_engine.engine import Engine
from lego_engine.mcp_server import http_app
from lego_engine.mechanics import Mechanics
from lego_engine.postgres import PostgresModels
from lego_engine.oauth_store import PostgresOAuthStore, token_hash
from lego_engine.web import SESSION_COOKIE
from lego_engine.preview import HEADER, VERTEX
from lego_engine.thumbnail import BACKGROUND, RENDERER, WIDTH, HEIGHT
from test_thumbnail import read_png
import numpy as np
from app.mesh import part_mesh, placement_to_scene

ORIGIN = 'https://lego.example.org'
REDIRECT = 'https://chatgpt.com/connector/oauth/test'
ALICE = 'alice@example.org'
BOB = 'bob@example.org'
VERIFIER = 'q' * 43
CHALLENGE = urlsafe_b64encode(sha256(VERIFIER.encode()).digest()).decode().rstrip('=')


def query(response):
    return {key: values[0] for key, values in parse_qs(urlsplit(response.headers['location']).query).items()}


class SignedIdentity(GoogleIdentity):
    def __init__(self, config):
        super().__init__(config)
        self.signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.keys = SimpleNamespace(get_signing_key_from_jwt=lambda _: SimpleNamespace(key=self.signing_key.public_key()))

    async def exchange(self, code, nonce, verifier):
        email, _, scenario = code.partition(':')
        token = jwt.encode({
            'sub': 'subject-' + email, 'email_verified': scenario != 'unverified', 'email': email,
            'nonce': 'wrong' if scenario == 'nonce' else nonce,
            'iss': GOOGLE_ISSUERS[0], 'aud': self.config.google_id if scenario != 'audience' else 'other',
            'iat': int(time()), 'exp': int(time()) + 60,
        }, self.signing_key, algorithm='RS256')
        return self.verify(token, nonce)


class HttpAuthTest(unittest.TestCase):
    def test_explicit_redirect_remains_exact(self):
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({ALICE}), frozenset({REDIRECT}))
        self.assertTrue(config.allows_redirect(REDIRECT))
        self.assertFalse(config.allows_redirect('https://chatgpt.com/connector/oauth/other'))
    def test_oauth_discovery_allowlist_and_owned_models(self):
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({ALICE, BOB}), frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache:
            storage = Path(cache) / 'oauth'
            oauth = GoogleOAuth(config, storage, SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']).resolve(), Path(cache)))
            with TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False) as http:
                client, _, _, _ = self.exercise(http, config)
            restarted = GoogleOAuth(config, storage, SignedIdentity(config))
            with TestClient(http_app(engine, restarted), base_url=ORIGIN, follow_redirects=False) as http:
                response = http.get('/authorize', params={
                    'client_id': client, 'redirect_uri': REDIRECT, 'response_type': 'code',
                    'code_challenge': CHALLENGE, 'resource': config.resource,
                })
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers['location'].startswith(ORIGIN + '/oauth/google/start?'))

    @unittest.skipUnless(os.environ.get('LEGO_TEST_POSTGRES') == '1', 'Requires isolated PostgreSQL test database')
    def test_postgres_oauth_restart(self):
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({ALICE, BOB}), frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache, tempfile.TemporaryDirectory() as new_cache:
            cache, new_cache = Path(cache), Path(new_cache)
            ldraw = Path(os.environ['LDRAW_ROOT']).resolve()
            sqlite_oauth = GoogleOAuth(config, cache / 'oauth', SignedIdentity(config))
            with TestClient(http_app(Engine(Mechanics(ldraw, cache)), sqlite_oauth),
                            base_url=ORIGIN, follow_redirects=False) as http:
                old_client = http.post('/register', json={
                    'redirect_uris': [REDIRECT], 'grant_types': ['authorization_code', 'refresh_token'],
                    'token_endpoint_auth_method': 'client_secret_post', 'response_types': ['code'],
                }).json()['client_id']

            def start(path, cfg=config):
                db = PostgresModels.from_env()
                oauth = GoogleOAuth(cfg, path / 'oauth', SignedIdentity(cfg), postgres=PostgresOAuthStore(db))
                return db, TestClient(http_app(Engine(Mechanics(ldraw, path), storage=db), oauth),
                                      base_url=ORIGIN, follow_redirects=False)

            db, running = start(cache)
            with running as http:
                imported = http.get('/authorize', params={
                    'client_id': old_client, 'redirect_uri': REDIRECT, 'response_type': 'code',
                    'code_challenge': CHALLENGE, 'resource': config.resource,
                })
                self.assertEqual(imported.status_code, 302)
                _, credentials, session, model_id = self.exercise(http, config)

            access, refresh = session['access_token'], session['refresh_token']
            with db.connect() as conn:
                row = conn.execute("""
                    SELECT access_hash, refresh_hash, refresh_expires FROM lego_oauth_sessions
                    WHERE access_hash = %s
                """, (token_hash(access),)).fetchone()
            self.assertEqual(row[:2], (token_hash(access), token_hash(refresh)))
            deadline = row[2]

            def tool(http, token, name, **args):
                return http.post('/mcp', json={
                    'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                    'params': {'name': name, 'arguments': args},
                }, headers={'Authorization': f'Bearer {token}', 'Accept': 'application/json, text/event-stream'})

            def renew(http, token):
                return http.post('/token', data={
                    'grant_type': 'refresh_token', **credentials, 'refresh_token': token,
                })

            # Entirely new provider, model engine and filesystem cache.
            db, running = start(new_cache)
            with running as http:
                response = tool(http, access, 'inspect_model', model_id=model_id)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['result']['structuredContent']['revision'], 1)
                with db.connect() as conn:
                    conn.execute("UPDATE lego_oauth_sessions SET access_expires = %s WHERE access_hash = %s",
                                 (int(time()) - 1, token_hash(access)))
                self.assertEqual(tool(http, access, 'list_models').status_code, 401)
                renewed = renew(http, refresh)
                self.assertEqual(renewed.status_code, 200, renewed.text)
                fresh = renewed.json()
                self.assertEqual(renew(http, refresh).json()['error'], 'invalid_grant')
                self.assertEqual(tool(http, fresh['access_token'], 'list_models').status_code, 200)

            with db.connect() as conn:
                self.assertEqual(conn.execute(
                    "SELECT refresh_expires FROM lego_oauth_sessions WHERE refresh_hash = %s",
                    (token_hash(fresh['refresh_token']),)).fetchone()[0], deadline)

            restricted = Config(ORIGIN, config.google_id, config.google_secret, frozenset({BOB}), config.redirects)
            _, running = start(new_cache, restricted)
            with running as http:
                self.assertEqual(tool(http, fresh['access_token'], 'list_models').status_code, 401)
                self.assertEqual(renew(http, fresh['refresh_token']).json()['error'], 'invalid_grant')

            _, running = start(new_cache)
            with running as http:
                self.assertEqual(http.post('/revoke', data={**credentials, 'token': fresh['refresh_token']}).status_code, 200)
            _, running = start(new_cache)
            with running as http:
                self.assertEqual(tool(http, fresh['access_token'], 'list_models').status_code, 401)
                self.assertEqual(renew(http, fresh['refresh_token']).json()['error'], 'invalid_grant')

    def test_web_coverage_real_inventory_auth_filters_and_exports(self):
        from time import monotonic, sleep
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({ALICE, BOB}),
                        frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache:
            path = Path(cache)
            oauth = GoogleOAuth(config, path / 'oauth', SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']).resolve(), path))
            with TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False) as http:
                self.assertEqual(http.get('/coverage').status_code, 303)
                self.assertEqual(http.post('/coverage').status_code, 401)
                self.assertEqual(http.get('/coverage/nope/json').status_code, 401)
                def login(email):
                    state = query(http.get('/login'))['state']
                    self.assertEqual(http.get(CALLBACK, params={'code': email, 'state': state}).status_code, 303)
                login(ALICE)
                view = http.get('/coverage')
                self.assertIn('Starta analys', view.text)
                # Referrer-Policy: no-referrer makes native browser POSTs
                # send Origin: null; don't regress that policy on HTML pages.
                self.assertEqual(view.headers['referrer-policy'], 'same-origin')
                self.assertEqual(view.headers['cache-control'], 'no-store')
                csrf = search(r'name="csrf" value="([^"]+)"', view.text).group(1)
                form = {'csrf': csrf, 'scope': 'inventory', 'inventory': json.dumps([
                    {'source':'ldraw','id':'3023','quantity':3}, {'source':'rebrickable','id':'not-a-real-id','quantity':2}])}
                self.assertEqual(http.post('/coverage', data={**form,'csrf':'wrong'}).status_code, 403)
                self.assertEqual(http.post('/coverage', data=form, headers={'Origin':'https://other.example'}).status_code, 403)
                rejected = http.post('/coverage', data=form, headers={'Origin':'null'})
                self.assertEqual(rejected.status_code, 403)
                self.assertIn('Tillbaka till analysen', rejected.text)
                from lego_engine.coverage_portal import CoverageJobs
                with patch.object(CoverageJobs, 'start', return_value='set-analysis') as start:
                    browser_form = {'csrf': csrf, 'scope': 'set', 'set_number': '60383',
                                    'inventory': '', 'expectations': ''}
                    accepted = http.post('/coverage', data=browser_form,
                                         headers={'Origin': ORIGIN, 'Referer': ORIGIN + '/coverage'})
                    self.assertEqual(accepted.status_code, 303)
                    self.assertEqual(accepted.headers['location'], '/coverage/set-analysis')
                    self.assertEqual(start.call_args.args[1], {'scope':'set', 'set_number':'60383-1',
                                                              'include_spares':False})
                self.assertEqual(http.post('/coverage', data={**form,'inventory':'[]'}).status_code, 400)
                result = http.post('/coverage', data=form, headers={'Origin':ORIGIN})
                self.assertEqual(result.status_code, 303)
                url = result.headers['location']
                deadline = monotonic()+30
                while monotonic() < deadline:
                    report = http.get(url+'/json')
                    if report.status_code == 200:
                        break
                    sleep(.1)
                self.assertEqual(report.status_code, 200, http.get(url).text)
                self.assertEqual(report.json()['summary']['quantity'], 5)
                page = http.get(url)
                self.assertIn('Deldetaljer', page.text)
                self.assertIn('not-a-real-id', page.text)
                self.assertNotIn('ldraw:3023 ×', page.text)
                self.assertIn('ldraw:3023 ×', http.get(url,params={'support':'all'}).text)
                self.assertNotIn('3023', http.get(url+'/csv').text)
                resolved = next(p['part_id'] for p in report.json()['parts'] if p['part_id'])
                png = http.get(url+'/preview', params={'part':resolved})
                self.assertEqual(png.status_code,200,png.text[:200] if png.status_code != 200 else '')
                self.assertEqual(png.headers['content-type'],'image/png')
                self.assertEqual(http.get(url+'/preview',params={'part':'not-in-report'}).status_code,404)
                filtered = http.get(url+'/csv', params={'status':'unknown_identity'})
                self.assertEqual(filtered.status_code, 200)
                self.assertIn('not-a-real-id', filtered.text)
                self.assertNotIn('3023', filtered.text)
                self.assertEqual(http.get(url, params={'page':'oops'}).status_code, 400)
                login(BOB)
                self.assertEqual(http.get(url).status_code, 404)
                self.assertEqual(http.get(url+'/json').status_code, 404)
                self.assertEqual(http.get(url+'/csv').status_code, 404)
                self.assertEqual(http.get(url+'/preview',params={'part':resolved}).status_code,404)

    def test_catalog_refresh_requires_portal_identity_and_csrf(self):
        from lego_engine.rebrickable_catalog import CatalogRefresh
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({ALICE}),
                        frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache:
            path = Path(cache)
            oauth = GoogleOAuth(config, path / 'oauth', SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']).resolve(), path))
            refresh = CatalogRefresh(path / 'catalog.sqlite3')
            with TestClient(http_app(engine, oauth, refresh), base_url=ORIGIN, follow_redirects=False) as http:
                with patch.object(refresh, 'start', return_value=True) as start:
                    self.assertEqual(http.get('/catalog').status_code, 303)
                    self.assertEqual(http.post('/catalog/refresh').status_code, 401)
                    state = query(http.get('/login'))['state']
                    self.assertEqual(http.get(CALLBACK, params={'code': ALICE, 'state': state}).status_code, 303)
                    self.assertIn('Rebrickable-katalog', http.get('/').text)
                    catalog = http.get('/catalog')
                    self.assertIn('Uppdatera katalog', catalog.text)
                    self.assertIn('Ingen användbar katalog', catalog.text)
                    csrf = search(r'name="csrf" value="([^"]+)"', catalog.text).group(1)
                    self.assertEqual(http.post('/catalog/refresh', data={'csrf': 'wrong'}).status_code, 403)
                    self.assertEqual(http.post('/catalog/refresh', data={'csrf': csrf},
                                               headers={'Origin': 'https://other.example'}).status_code, 403)
                    start.assert_not_called()
                    response = http.post('/catalog/refresh', data={'csrf': csrf}, headers={'Origin': ORIGIN})
                    self.assertEqual(response.status_code, 303)
                    self.assertEqual(response.headers['location'], '/catalog')
                    start.assert_called_once_with()
                    start.reset_mock()
                    self.assertIn('Importera om sparade CSV-filer', catalog.text)
                    self.assertEqual(http.post('/catalog/refresh', data={'csrf':csrf,'action':'cached'},
                                               headers={'Origin':ORIGIN}).status_code, 303)
                    start.assert_called_once_with(cached_only=True)

    def test_web_portal(self):
        self.exercise_portal(False)

    @unittest.skipUnless(os.environ.get('LEGO_TEST_POSTGRES') == '1', 'Requires isolated PostgreSQL test database')
    def test_web_portal_postgres_restart(self):
        self.exercise_portal(True)

    def exercise_portal(self, persistent):
        alice = f'portal-{uuid4().hex}@example.org'
        bob = f'portal-{uuid4().hex}@example.org'
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({alice, bob}),
                        frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache, tempfile.TemporaryDirectory() as new_cache:
            ldraw = Path(os.environ['LDRAW_ROOT']).resolve()
            def start(path, cfg=config):
                db = PostgresModels.from_env() if persistent else None
                oauth = GoogleOAuth(cfg, Path(path) / 'oauth', SignedIdentity(cfg),
                                    postgres=PostgresOAuthStore(db) if db else None)
                engine = Engine(Mechanics(ldraw, Path(path)), storage=db)
                http = TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False)
                return db, engine, http

            db, engine, running = start(cache)
            # Same owner identifier as MCP OAuth uses, same model repository.
            other = engine.create_model(owner='subject-' + bob)['model_id']
            mine = engine.create_model(inventory={'3023': 1}, owner='subject-' + alice)['model_id']
            engine.seed_part(mine, 0, '3023', owner='subject-' + alice)
            with running as http:
                anonymous = http.get('/')
                self.assertIn('Logga in med Google', anonymous.text)
                self.assertNotIn(mine, anonymous.text)
                self.assertIn('no-store', anonymous.headers['cache-control'])
                self.assertIn("frame-ancestors 'none'", anonymous.headers['content-security-policy'])

                def begin_login():
                    response = http.get('/login')
                    args = query(response)
                    self.assertEqual(args['redirect_uri'], config.callback)
                    self.assertEqual(args['code_challenge_method'], 'S256')
                    self.assertTrue(args['state'].startswith('web-'))
                    return args['state']

                state = begin_login()
                self.assertEqual(http.get(CALLBACK, params={'code': alice, 'state': state + 'x'}).status_code, 400)
                self.assertEqual(http.get(CALLBACK, params={'code': 'denied@example.org', 'state': state}).status_code, 403)
                state = begin_login()
                callback = http.get(CALLBACK, params={'code': alice, 'state': state})
                self.assertEqual(callback.status_code, 303)
                self.assertEqual(callback.headers['location'], '/')
                cookie = next(value for value in callback.headers.get_list('set-cookie') if value.startswith(SESSION_COOKIE + '='))
                for flag in ('secure', 'httponly', 'samesite=lax', 'path=/'):
                    self.assertIn(flag, cookie.lower())
                token = http.cookies.get(SESSION_COOKIE)
                self.assertEqual(http.get(CALLBACK, params={'code': alice, 'state': state}).status_code, 400)

                overview = http.get('/')
                self.assertIn('Mina modeller', overview.text)
                self.assertIn(mine, overview.text)
                self.assertNotIn(other, overview.text)
                self.assertRegex(overview.text, '>1 del( · ändrad [0-9-]+)?</p>')
                found = http.get('/', params={'q': mine[:12]})
                self.assertIn(mine, found.text)
                self.assertIn('Ingen modell matchar', http.get('/', params={'q': other[:12]}).text)
                self.assertEqual(http.get('/?page=oops').status_code, 400)
                self.assertEqual(http.post('/logout', data={'csrf': 'wrong'}).status_code, 403)
                self.assertIn(mine, http.get('/').text)
                self.assertEqual(http.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'},
                                           headers={'Accept': 'application/json, text/event-stream'}).status_code, 401)
                if not persistent:
                    for _ in range(32):
                        engine.create_model(owner='subject-' + alice)
                    self.assertIn('Nästa', http.get('/').text)
                    self.assertIn(mine, http.get('/?page=2').text)
                    csrf = search(r'name="csrf" value="([^"]+)"', overview.text).group(1)
                    self.assertEqual(http.post('/logout', data={'csrf': csrf}).status_code, 303)
                    self.assertIn('Logga in med Google', http.get('/').text)
                    return

            with db.connect() as conn:
                self.assertEqual(conn.execute(
                    "SELECT token_hash FROM lego_web_sessions WHERE subject = %s",
                    ('subject-' + alice,)).fetchone()[0], token_hash(token))
            _, _, restarted = start(new_cache)
            with restarted as http:
                http.cookies.set(SESSION_COOKIE, token, domain='lego.example.org', path='/')
                overview = http.get('/')
                self.assertIn(mine, overview.text)
                self.assertNotIn(other, overview.text)
                csrf = search(r'name="csrf" value="([^"]+)"', overview.text).group(1)
                self.assertEqual(http.post('/logout', data={'csrf': csrf},
                                          headers={'Origin': 'https://other.example'}).status_code, 403)

            restricted = Config(ORIGIN, config.google_id, config.google_secret, frozenset({bob}), config.redirects)
            _, _, restarted = start(new_cache, restricted)
            with restarted as http:
                http.cookies.set(SESSION_COOKIE, token, domain='lego.example.org', path='/')
                self.assertNotIn(mine, http.get('/').text)

            _, _, restarted = start(new_cache)
            with restarted as http:
                http.cookies.set(SESSION_COOKIE, token, domain='lego.example.org', path='/')
                self.assertEqual(http.post('/logout', data={'csrf': csrf}).status_code, 303)
                # Replaying the old browser cookie cannot restore the session.
                http.cookies.set(SESSION_COOKIE, token, domain='lego.example.org', path='/')
                self.assertNotIn(mine, http.get('/').text)

    def test_web_model_management(self):
        self.exercise_management(False)

    @unittest.skipUnless(os.environ.get('LEGO_TEST_POSTGRES') == '1', 'Requires isolated PostgreSQL test database')
    def test_web_model_management_postgres(self):
        self.exercise_management(True)

    def exercise_management(self, persistent):
        alice = f'management-{uuid4().hex}@example.org'
        owner = 'subject-' + alice
        config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({alice}), frozenset({'https://chatgpt.com/'}))
        with tempfile.TemporaryDirectory() as cache:
            ldraw = Path(os.environ['LDRAW_ROOT']).resolve()
            def start():
                db = PostgresModels.from_env() if persistent else None
                oauth = GoogleOAuth(config, Path(cache) / 'oauth', SignedIdentity(config),
                                    postgres=PostgresOAuthStore(db) if db else None)
                engine = Engine(Mechanics(ldraw, Path(cache)), storage=db)
                return engine, TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False)
            engine, running = start()
            mine = engine.create_model(inventory={'3020': 1, '3024': 3}, name='Bil', owner=owner)['model_id']
            other = engine.create_model(name='Privat', owner='other')['model_id']
            anchor = engine.seed_part(mine, 0, '3020', color=4, owner=owner)['instance_id']
            choices = engine.find_placements(mine, 1, '3024', color=14, anchor_id=anchor, owner=owner)
            engine.add_part(mine, 1, choices['candidates'][0]['placement_id'], owner=owner)
            original = engine.export_model(mine, 2, owner=owner)
            with running as http:
                self.assertEqual(http.get(f'/models/{mine}').status_code, 303)
                self.assertEqual(http.get(f'/models/{mine}/preview?revision=2').status_code, 401)
                self.assertEqual(http.get(f'/models/{mine}/thumbnail?revision=2').status_code, 401)
                self.assertEqual(http.get('/parts/3024/image?color=14').status_code, 401)
                state = query(http.get('/login'))['state']
                self.assertEqual(http.get(CALLBACK, params={'code': alice, 'state': state}).status_code, 303)
                token = http.cookies.get(SESSION_COOKIE)
                path = f'/models/{mine}'
                home = http.get('/')
                self.assertIn(f'src="{path}/thumbnail?revision=2&amp;v={RENDERER}"', home.text)
                colored = engine.create_model(color_inventory=[{'part_id':'3024','color':14,'quantity':2}],
                                              owner=owner)['model_id']
                detail = http.get(f'/models/{colored}')
                self.assertEqual(detail.status_code,200)
                # One table: the physical color by name, its code only under "Mer".
                self.assertIn('<strong>3024</strong><br>Plate', detail.text)
                self.assertIn('Yellow</td><td>0</td><td>2</td>', detail.text)
                self.assertIn('<div>LDraw-färgkod: 14</div><div>Totalt: 2</div>', detail.text)
                self.assertNotIn('Dellista', detail.text)
                picture = http.get('/parts/3024/image?color=14')
                self.assertEqual(picture.status_code, 200)
                self.assertEqual(picture.headers['content-type'], 'image/png')
                self.assertIn('max-age', picture.headers['cache-control'])
                self.assertEqual(read_png(picture.content).shape, (96, 128, 3))
                self.assertEqual(http.get('/parts/3024/image?color=24').status_code, 404)
                self.assertEqual(http.get('/parts/nothing/image?color=14').status_code, 404)
                self.assertEqual(http.get('/parts/3024/image').status_code, 404)
                engine.delete_model(colored,0,owner=owner)
                self.assertIn("img-src 'self'", home.headers['content-security-policy'])
                self.assertIn('loading="lazy"', home.text)
                self.assertNotIn(other, home.text)
                thumbnail = http.get(path + '/thumbnail?revision=2')
                self.assertEqual(thumbnail.status_code, 200)
                self.assertEqual(thumbnail.headers['content-type'], 'image/png')
                self.assertIn('max-age', thumbnail.headers['cache-control'])
                self.assertIn('private', thumbnail.headers['cache-control'])
                pixels = read_png(thumbnail.content)
                self.assertEqual(pixels.shape, (HEIGHT, WIDTH, 3))
                self.assertGreater(np.count_nonzero(np.any(pixels != BACKGROUND, axis=2)), 100)
                self.assertTrue(np.any((pixels[:,:,0] > pixels[:,:,1]*1.5) & (pixels[:,:,0] > pixels[:,:,2]*1.5)))
                self.assertTrue(np.any((pixels[:,:,0] > 80) & (pixels[:,:,1] > 80) & (pixels[:,:,2] < 60)))
                self.assertEqual(http.get(path + '/thumbnail?revision=2').content, thumbnail.content)
                self.assertEqual(http.get(f'/models/{other}/thumbnail?revision=0').status_code, 404)
                self.assertEqual(http.get(path + '/thumbnail').status_code, 400)
                detail = http.get(path)
                self.assertIn('Bil', detail.text)
                self.assertIn('<h2>Delar</h2>', detail.text)
                # What can be done comes before the view; identifiers come last.
                self.assertLess(detail.text.index('>Ändra</a>'), detail.text.index('<h2>Delar</h2>'))
                self.assertLess(detail.text.index('<h2>Delar</h2>'), detail.text.index('<summary>Detaljer</summary>'))
                self.assertIn('aria-label="Huvudmeny"', detail.text)
                self.assertIn('<script src="/static/inventory.js" defer></script>', detail.text)
                self.assertIn("img-src 'self'", detail.headers['content-security-policy'])
                self.assertEqual(http.get('/static/inventory.js').status_code, 200)
                self.assertIn('3024', detail.text)
                self.assertIn(f'data-mesh="{path}/preview?revision=2"', detail.text)
                self.assertIn("script-src 'self'; connect-src 'self'", detail.headers['content-security-policy'])
                script = http.get('/static/viewer.js')
                self.assertEqual(script.status_code, 200)
                self.assertIn('getContext("webgl"', script.text)
                self.assertEqual(http.get(f'/models/{other}/preview?revision=0').status_code, 404)
                self.assertEqual(http.get(path + '/preview').status_code, 400)
                mesh = http.get(path + '/preview?revision=2')
                self.assertEqual(mesh.status_code, 200, mesh.text[:200] if mesh.status_code != 200 else '')
                self.assertIn('no-store', mesh.headers['cache-control'])
                magic, count, *bounds = HEADER.unpack_from(mesh.content)
                self.assertEqual(magic, b'LEGO')
                vertices = np.frombuffer(mesh.content, dtype=VERTEX, offset=HEADER.size)
                self.assertEqual(count, len(vertices))
                np.testing.assert_allclose(bounds[:3], vertices['position'].min(axis=0))
                np.testing.assert_allclose(bounds[3:], vertices['position'].max(axis=0))
                offset = 0
                for piece in engine.inspect_model(mine, owner=owner)['pieces']:
                    source = part_mesh(engine.mechanics.library, piece['ldraw_id'])
                    transform = placement_to_scene(piece['position_ldu'], piece['rotation_ldraw'])
                    size = len(source.positions)
                    data = vertices[offset:offset+size]
                    np.testing.assert_allclose(data['position'], source.positions @ transform[:3,:3].T + transform[:3,3])
                    rgba = [*bytes.fromhex(engine.mechanics.library.colours().describe(piece['color']).value[1:]), 255]
                    self.assertTrue(np.all(data['color'] == rgba))
                    offset += size
                self.assertEqual(offset, count)
                empty = engine.create_model(owner=owner)['model_id']
                self.assertNotIn('id="model-canvas"', http.get(f'/models/{empty}').text)
                self.assertEqual(http.get(f'/models/{empty}/preview?revision=0').status_code, 422)
                self.assertIn('Tom modell', http.get('/').text)
                self.assertNotIn(f'/models/{empty}/thumbnail', http.get('/').text)
                self.assertEqual(http.get(f'/models/{empty}/thumbnail?revision=0').status_code, 422)
                csrf = search(r'name="csrf" value="([^"]+)"', detail.text).group(1)
                form = {'csrf': csrf, 'revision': '2'}
                for suffix in ('', '/download', '/delete'):
                    self.assertEqual(http.get(f'/models/{other}' + suffix).status_code, 404)
                for action in ('rename', 'duplicate', 'delete'):
                    self.assertEqual(http.post(f'/models/{other}/{action}', data={**form, 'revision': '0', 'name': 'x'}).status_code, 404)
                self.assertEqual(http.post(path + '/rename', data={'revision': '2', 'name': 'x'}).status_code, 403)
                self.assertEqual(http.post(path + '/delete', data=form, headers={'Origin': 'https://other.example'}).status_code, 403)
                self.assertEqual(http.get(path + '/delete').status_code, 200)
                self.assertEqual(engine.export_model(mine, 2, owner=owner), original)
                download = http.get(path + '/download?revision=2')
                self.assertEqual(download.text, original['mpd'])
                self.assertIn("filename*=UTF-8''Bil.mpd", download.headers['content-disposition'])
                self.assertEqual(http.post(path + '/rename', data={**form, 'name': 'X' * 101}).status_code, 400)
                name = 'Bil <script>'
                self.assertEqual(http.post(path + '/rename', data={**form, 'name': name}).status_code, 303)
                self.assertIn('Bil &lt;script&gt;', http.get('/').text)
                self.assertNotIn('<script>', http.get(path).text)
                self.assertEqual(http.get(path + '/download?revision=2').status_code, 409)
                self.assertEqual(http.get(path + '/preview?revision=2').status_code, 409)
                self.assertEqual(http.get(path + '/thumbnail?revision=2').status_code, 409)
                if persistent:
                    history = http.get(path + '/history')
                    self.assertEqual(history.status_code,200)
                    for revision in range(4):
                        self.assertIn(f'{path}/revisions/{revision}',history.text)
                    old = http.get(path + '/revisions/2')
                    self.assertEqual(old.status_code,200)
                    self.assertIn('Historisk revision',old.text)
                    self.assertNotIn('Spara namn',old.text)
                    self.assertNotIn('Radera modell',old.text)
                    self.assertIn(f'data-mesh="{path}/revisions/2/preview"',old.text)
                    self.assertEqual(http.get(path + '/revisions/2/preview').content,mesh.content)
                    self.assertEqual(http.get(path + '/revisions/2/download').text,original['mpd'])
                    self.assertIn('Bil-rev-2.mpd',http.get(path + '/revisions/2/download').headers['content-disposition'])
                    self.assertEqual(http.get(path + '/revisions/0/preview').status_code,422)
                    self.assertEqual(http.get(path + '/revisions/99').status_code,404)
                    for suffix in ('/history','/revisions/0','/revisions/0/preview','/revisions/0/download'):
                        self.assertEqual(http.get(f'/models/{other}'+suffix).status_code,404)
                    self.assertEqual(engine.inspect_model(mine,owner=owner)['revision'],3)
                    # Exercise both new actions with a real web session and PostgreSQL.
                    copied = http.post(path+'/revisions/2/copy',data=form)
                    self.assertEqual(copied.status_code,303)
                    past_copy = copied.headers['location'].split('/')[-1]
                    past_path = f'/models/{past_copy}'
                    original_copy = engine.inspect_model(past_copy,owner=owner)
                    self.assertEqual(original_copy['name'],'Bil (kopia rev 2)')
                    self.assertEqual(http.post(past_path+'/rename',
                                              data={**form,'revision':'0','name':'Temporary'}).status_code,303)
                    self.assertEqual(http.get(past_path+'/revisions/0/restore').status_code,200)
                    self.assertEqual(http.post(past_path+'/revisions/0/restore',
                                              data={**form,'revision':'1'}).status_code,303)
                    self.assertEqual(engine.inspect_model(past_copy,owner=owner),{**original_copy,'revision':2})
                    self.assertEqual(engine.inspect_model(past_copy,owner=owner,historical_revision=1)['name'],'Temporary')
                    self.assertEqual(engine.inspect_model(mine,owner=owner)['revision'],3)
                    engine.delete_model(past_copy,2,owner=owner)
                else:
                    self.assertNotIn('Versionshistorik',http.get(path).text)
                self.assertEqual(http.get(path + '/thumbnail?revision=3').content, thumbnail.content)
                self.assertEqual(http.post(path + '/delete', data=form).status_code, 409)
                response = http.post(path + '/duplicate', data={**form, 'revision': '3'})
                self.assertEqual(response.status_code, 303)
                clone = response.headers['location'].split('/')[-1]
                self.assertNotEqual(clone, mine)
                copy = engine.inspect_model(clone, owner=owner)
                self.assertEqual(copy['name'], name + ' (kopia)')
                self.assertEqual(copy['inventory'], engine.inspect_model(mine, owner=owner)['inventory'])
                self.assertNotEqual(copy['pieces'][0]['instance_id'], anchor)
                self.assertIn(copy['pieces'][0]['instance_id'], copy['pieces'][1]['contacts'])
                self.assertEqual(engine.export_model(clone, 0, owner=owner)['sha256'], original['sha256'])
                self.assertEqual(http.get(path + '/delete').status_code, 200)
                self.assertEqual(http.post(path + '/delete', data={**form, 'revision': '3'}).status_code, 303)
                self.assertEqual(http.get(path).status_code, 404)
                self.assertEqual(http.get(path + '/thumbnail?revision=3').status_code, 404)
                self.assertIn(clone, http.get('/').text)
                self.assertEqual(engine.inspect_model(other, owner='other')['name'], 'Privat')
            if persistent:
                engine, running = start()
                with running as http:
                    http.cookies.set(SESSION_COOKIE, token, domain='lego.example.org', path='/')
                    self.assertEqual(http.get(path).status_code, 404)
                    self.assertIn('Bil &lt;script&gt; (kopia)', http.get(f'/models/{clone}').text)
                    self.assertEqual(engine.export_model(clone, 0, owner=owner)['sha256'], original['sha256'])
                    self.assertEqual(http.get(f'/models/{clone}/thumbnail?revision=0').content, thumbnail.content)

    def exercise(self, http, config):
        def auth_headers(access=None):
            headers = {'Accept': 'application/json, text/event-stream'}
            if access:
                headers['Authorization'] = f'Bearer {access}'
            return headers

        def mcp(method, params=None, access=None):
            request = {'jsonrpc': '2.0', 'id': 1, 'method': method}
            if params is not None:
                request['params'] = params
            return http.post('/mcp', json=request, headers=auth_headers(access))

        def tool(token, tool_name, **args):
            response = mcp('tools/call', {'name': tool_name, 'arguments': args}, token)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()['result']

        anonymous = mcp('tools/list')
        self.assertEqual(anonymous.status_code, 401)
        self.assertIn(config.origin + '/.well-known/oauth-protected-resource/mcp',
                      anonymous.headers['www-authenticate'])
        self.assertEqual(mcp('tools/list', access='fake-token').status_code, 401)
        self.assertEqual(http.get('/.well-known/oauth-protected-resource/mcp').json()['resource'], config.resource)
        metadata = http.get('/.well-known/oauth-authorization-server').json()
        self.assertEqual(metadata['issuer'].rstrip('/'), config.origin)
        self.assertIn('S256', metadata['code_challenge_methods_supported'])

        def register(uri, method='client_secret_post'):
            return http.post('/register', json={
                'redirect_uris': [uri], 'grant_types': ['authorization_code', 'refresh_token'],
                'token_endpoint_auth_method': method, 'response_types': ['code'],
            })

        for disallowed in (
            'https://chatgpt.com',
            'https://chatgpt.com/other/path',
            REDIRECT + '?forward=https://other.example',
            REDIRECT + '#fragment',
            REDIRECT + '/extra',
            'https://chatgpt.com.evil.example/connector/oauth/test',
            'https://chatgpt.com:444/connector/oauth/test',
        ):
            with self.subTest(disallowed=disallowed):
                self.assertEqual(register(disallowed).status_code, 400)
        self.assertEqual(register('https://chatgpt.com/connector_platform_oauth_redirect').status_code, 201)
        registration = register(REDIRECT)
        self.assertEqual(registration.status_code, 201, registration.text)
        client = registration.json()['client_id']
        credentials = {'client_id': client, 'client_secret': registration.json()['client_secret']}

        def authorize(resource=config.resource):
            return http.get('/authorize', params={
                'client_id': client, 'redirect_uri': REDIRECT, 'response_type': 'code', 'state': 'client-state',
                'code_challenge': CHALLENGE, 'code_challenge_method': 'S256', 'resource': resource,
            })

        self.assertEqual(query(authorize('https://other.example/mcp'))['error'], 'invalid_request')

        def login(code):
            begin = authorize()
            google = http.get(begin.headers['location'])
            args = query(google)
            self.assertEqual(args['redirect_uri'], config.callback)
            self.assertEqual(args['code_challenge_method'], 'S256')
            nonce = args['state']
            self.assertEqual(http.get(CALLBACK, params={'code': code, 'state': nonce + 'x'}).status_code, 400)
            result = http.get(CALLBACK, params={'code': code, 'state': nonce})
            self.assertEqual(result.status_code, 303, result.text)
            self.assertEqual(query(result)['state'], 'client-state')
            self.assertEqual(http.get(CALLBACK, params={'code': code, 'state': nonce}).status_code, 400)
            return query(result)

        def token(code, verifier=VERIFIER, resource=config.resource):
            return http.post('/token', data={
                'grant_type': 'authorization_code', **credentials, 'code': code,
                'code_verifier': verifier, 'redirect_uri': REDIRECT, 'resource': resource,
            })

        for invalid in ('unknown@example.org', ALICE + ':nonce', ALICE + ':audience', ALICE + ':unverified'):
            with self.subTest(invalid=invalid):
                self.assertEqual(login(invalid)['error'], 'access_denied')

        code = login(ALICE)['code']
        self.assertEqual(token(code, 'n' * 43).json()['error'], 'invalid_grant')
        self.assertEqual(token(code, resource='https://other.example/mcp').json()['error'], 'invalid_target')
        alice_response = token(code)
        self.assertEqual(alice_response.status_code, 200, alice_response.text)
        self.assertEqual(token(code).json()['error'], 'invalid_grant')
        alice = alice_response.json()
        alice_access = alice['access_token']
        bob_access = token(login(BOB)['code']).json()['access_token']
        available = mcp('tools/list', access=alice_access).json()['result']['tools']
        self.assertEqual(available[0]['_meta']['securitySchemes'][0]['scopes'], [SCOPE])
        from time import monotonic, sleep
        for name in ('start_coverage_analysis', 'get_coverage_analysis'):
            definition = next(t for t in available if t['name'] == name)
            self.assertTrue(definition['annotations']['readOnlyHint'])
            self.assertEqual(definition['_meta']['securitySchemes'][0]['scopes'], [SCOPE])
            self.assertEqual(mcp('tools/call', {'name': name, 'arguments': {}}).status_code, 401)
        started = tool(alice_access, 'start_coverage_analysis', scope='inventory', inventory=[
            {'source':'ldraw', 'id':'3023', 'quantity':3},
            {'source':'rebrickable', 'id':'not-a-real-id', 'quantity':2}])['structuredContent']
        self.assertEqual(started['state'], 'running')
        key = started['analysis_id']
        self.assertEqual(tool(bob_access, 'get_coverage_analysis', analysis_id=key)['structuredContent'],
                         {'state':'not_found'})
        deadline = monotonic() + 30
        while monotonic() < deadline:
            coverage = tool(alice_access, 'get_coverage_analysis', analysis_id=key)['structuredContent']
            if coverage['state'] != 'running':
                break
            sleep(.1)
        self.assertEqual(coverage['state'], 'complete', coverage)
        self.assertEqual(coverage['summary']['quantity'], 5)
        detail = tool(alice_access, 'get_coverage_analysis', analysis_id=key, view='parts',
                      status='unknown_identity')['structuredContent']
        self.assertEqual([(r['id'], r['quantity']) for r in detail['rows']], [('not-a-real-id', 2)])
        # Browser identity and bearer identity share the same owner-bound job.
        state = query(http.get('/login'))['state']
        self.assertEqual(http.get(CALLBACK, params={'code': ALICE, 'state': state}).status_code, 303)
        portal_report = http.get('/coverage/' + key + '/json')
        self.assertEqual(portal_report.status_code, 200)
        self.assertEqual({k: portal_report.json()['summary'][k] for k in coverage['summary']}, coverage['summary'])
        state = query(http.get('/login'))['state']
        self.assertEqual(http.get(CALLBACK, params={'code': BOB, 'state': state}).status_code, 303)
        self.assertEqual(http.get('/coverage/' + key + '/json').status_code, 404)
        preview_tool = next(t for t in available if t['name'] == 'preview_model')
        self.assertTrue(preview_tool['annotations']['readOnlyHint'])
        self.assertEqual(preview_tool['_meta']['securitySchemes'][0]['scopes'], [SCOPE])
        self.assertEqual(mcp('tools/call', {'name': 'preview_model', 'arguments': {
            'model_id': 'unknown', 'expected_revision': 0}}).status_code, 401)
        part_tool = next(t for t in available if t['name'] == 'preview_part')
        self.assertTrue(part_tool['annotations']['readOnlyHint'])
        self.assertEqual(part_tool['_meta']['securitySchemes'][0]['scopes'], [SCOPE])
        args = {'part_id':'3829c01', 'quarter_turns':[0], 'views':['top'], 'show_connectors':True}
        self.assertEqual(mcp('tools/call', {'name':'preview_part', 'arguments':args}).status_code, 401)
        catalog_preview = tool(alice_access, 'preview_part', **args)
        self.assertFalse(catalog_preview.get('isError', False))
        meta, image = catalog_preview['content']
        self.assertEqual(json.loads(meta['text'])['connector_count'], 2)
        self.assertEqual(json.loads(meta['text'])['image_count'], 1)
        self.assertEqual(json.loads(meta['text'])['image_mime_type'], 'image/png')
        self.assertEqual(image['type'], 'image')
        self.assertEqual(image['mimeType'], 'image/png')
        self.assertEqual(read_png(b64decode(image['data'])).shape, (324,480,3))
        self.assertEqual(tool(bob_access, 'preview_part', **args)['content'], catalog_preview['content'])
        for access in (alice_access, bob_access):
            self.assertEqual(tool(access, 'list_models')['structuredContent']['result'], [])
        model_id = tool(alice_access, 'create_model', allowed_parts=['3023'], name='MCP-modell')['structuredContent']['model_id']
        for name, args in (
            ('list_model_revisions', {'model_id':model_id}),
            ('inspect_model', {'model_id':model_id,'submodel_id':'unknown','expected_revision':0}),
            ('copy_model_revision', {'model_id':model_id,'source_revision':0}),
            ('restore_model_revision', {'model_id':model_id,'expected_revision':0,'source_revision':0}),
        ):
            definition = next(t for t in available if t['name']==name)
            self.assertEqual(definition['_meta']['securitySchemes'][0]['scopes'],[SCOPE])
            self.assertEqual(mcp('tools/call', {'name':name,'arguments':args}).status_code,401)
            self.assertTrue(tool(bob_access,name,**args)['isError'])
        for name in ('resolve_inventory','preview_catalog_parts'):
            definition = next(t for t in available if t['name']==name)
            self.assertTrue(definition['annotations']['readOnlyHint'])
            self.assertEqual(definition['_meta']['securitySchemes'][0]['scopes'],[SCOPE])
            args = ({'rows':[{'source':'element','id':'302301','quantity':1}]}
                    if name=='resolve_inventory' else {'model_id':model_id})
            self.assertEqual(mcp('tools/call', {'name':name,'arguments':args}).status_code,401)
        self.assertTrue(tool(alice_access,'resolve_inventory',rows=[
            {'source':'element','id':'302301','quantity':1}])['structuredContent']['complete'])
        self.assertTrue(tool(bob_access,'preview_catalog_parts',model_id=model_id).get('isError',False))
        owner_preview = tool(alice_access,'preview_catalog_parts',model_id=model_id)
        self.assertFalse(owner_preview.get('isError',False))
        self.assertEqual(json.loads(owner_preview['content'][0]['text'])['rows'][0]['part_id'],'3023')

        frame_args = {'model_id':model_id, 'expected_revision':0, 'forward':'-z', 'up':'-y', 'right':'+x'}
        self.assertEqual(mcp('tools/call', {'name':'set_model_frame','arguments':frame_args}).status_code, 401)
        denied = tool(bob_access, 'set_model_frame', **frame_args)
        self.assertTrue(denied['isError'])
        self.assertIn('Unknown model', denied['content'][0]['text'])
        alice_model = tool(alice_access, 'build_step', model_id=model_id, expected_revision=0, dry_run=False,
                           parts=[{'ref':'seed','part_id':'3023'}])
        self.assertFalse(alice_model.get('isError', False))
        preview = tool(alice_access, 'preview_model', model_id=model_id, expected_revision=1)
        self.assertFalse(preview.get('isError', False))
        info, image = preview['content']
        metadata = json.loads(info['text'])
        self.assertEqual(metadata['revision'], 1)
        self.assertEqual(metadata['model_id'], model_id)
        self.assertEqual(image['type'], 'image')
        self.assertEqual(image['mimeType'], 'image/png')
        pixels = read_png(b64decode(image['data']))
        self.assertEqual(pixels.shape, (400, 640, 3))
        self.assertGreater(np.count_nonzero(np.any(pixels != BACKGROUND, axis=2)), 100)
        stale = tool(alice_access, 'preview_model', model_id=model_id, expected_revision=0)
        self.assertTrue(stale['isError'])
        self.assertIn('Stale revision', stale['content'][0]['text'])
        options = tool(alice_access, 'find_placements', model_id=model_id, expected_revision=1,
                       part_id='3023', color=4)['structuredContent']['candidates']
        candidate_id = options[0]['placement_id']
        comparison = tool(alice_access, 'preview_changes', model_id=model_id,
                          expected_revision=1, placement_ids=[candidate_id], views=['top'])
        self.assertFalse(comparison.get('isError', False))
        meta, image = comparison['content']
        metadata = json.loads(meta['text'])
        self.assertEqual(metadata['candidates'][0]['placement_id'], candidate_id)
        self.assertEqual(metadata['candidates'][0]['number'], 1)
        self.assertEqual(image['type'], 'image')
        self.assertEqual(image['mimeType'], 'image/png')
        self.assertEqual(read_png(b64decode(image['data'])).shape, (324, 480, 3))
        self.assertEqual(mcp('tools/call', {'name': 'preview_changes', 'arguments': {
            'model_id': model_id, 'expected_revision': 1, 'placement_ids': [candidate_id]}}).status_code, 401)
        self.assertEqual(tool(alice_access, 'list_models')['structuredContent']['result'],
                         [{'model_id': model_id, 'revision': 1, 'piece_count': 1, 'name': 'MCP-modell'}])
        self.assertEqual(tool(bob_access, 'list_models')['structuredContent']['result'], [])
        for name, args in (
            ('list_parts', {}), ('inspect_model', {}), ('build_step', {'expected_revision': 1, 'parts': [{'ref':'seed','part_id':'3023'}]}),
            ('find_placements', {'expected_revision': 1, 'part_id': '3023'}),
            ('add_part', {'expected_revision': 1, 'placement_id': 'other'}),
            ('transform_parts', {'expected_revision':1, 'changes':[{'instance_id':'other','rotate_y_deg':90}]}),
            ('replace_parts', {'expected_revision':1, 'changes':[{'instance_id':'other','color':4}]}),
            ('undo', {'expected_revision': 1}), ('export_model', {'expected_revision': 1}),
            ('preview_model', {'expected_revision': 1}),
            ('preview_model', {'expected_revision':1,'selection':{'highlight_recent':1}}),
            ('preview_changes', {'expected_revision':1,'alternatives':[[{'instance_id':'other','rotate_y_deg':90}]]}),
            ('preview_changes', {'expected_revision': 1, 'placement_ids': [candidate_id]}),
        ):
            with self.subTest(tool=name):
                denied = tool(bob_access, name, model_id=model_id, **args)
                self.assertTrue(denied['isError'])
                self.assertIn('Unknown model', denied['content'][0]['text'])
        self.assertIn('3023.dat', tool(alice_access, 'export_model', model_id=model_id,
                                      expected_revision=1)['structuredContent']['mpd'])

        refresh = {'grant_type': 'refresh_token', **credentials, 'refresh_token': alice['refresh_token']}
        renewed = http.post('/token', data=refresh)
        self.assertEqual(renewed.status_code, 200, renewed.text)
        self.assertEqual(http.post('/token', data=refresh).json()['error'], 'invalid_grant')
        self.assertEqual(mcp('tools/list', access=alice_access).status_code, 401)
        fresh = renewed.json()
        self.assertEqual(tool(fresh['access_token'], 'inspect_model', model_id=model_id)
                         ['structuredContent']['revision'], 1)
        revoked = http.post('/revoke', data={**credentials, 'token': fresh['refresh_token']})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(mcp('tools/list', access=fresh['access_token']).status_code, 401)
        persistent = token(login(ALICE)['code']).json()
        self.assertIn('refresh_token', persistent)
        return client, credentials, persistent, model_id

