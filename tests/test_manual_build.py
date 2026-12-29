"""The portal builder mounts only what the ordinary search has verified."""
import math
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from starlette.testclient import TestClient

from lego_engine import manual_build
from lego_engine.auth import Config, GoogleOAuth
from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.mcp_server import http_app
from lego_engine.preview import HEADER
from lego_engine.web import Portal, SESSION_COOKIE
from test_auth import ORIGIN, SignedIdentity


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class ManualBuildTest(unittest.TestCase):
    def test_the_page_is_told_which_gears_engage(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            engine.seed_part(model, 0, '3647', color=0, owner='alice')
            # Two eight-tooth gears a stud apart mesh; a third far away drives nothing.
            step = engine.build_step(model, 1, [
                {'ref': 'b', 'part_id': '3647', 'color': 0, 'position_ldu': [20, 0, 0], 'loose': True},
                {'ref': 'c', 'part_id': '3647', 'color': 0, 'position_ldu': [200, 0, 0], 'loose': True},
                {'ref': 'brick', 'part_id': '3005', 'color': 0, 'position_ldu': [0, -100, 0], 'loose': True},
            ], dry_run=False, owner='alice')
            self.assertTrue(step['valid'], step)
            a, b, c, brick = manual_build.state(engine, model, owner='alice')['pieces']
            self.assertEqual((a['meshes_with'], b['meshes_with'], c['meshes_with']), ([b['id']], [a['id']], []))
            self.assertNotIn('meshes_with', brick)
            self.assertTrue(a['drivable'])
            self.assertNotIn('drivable', brick)
            turning = manual_build.drive(engine, model, b['id'], owner='alice')
            self.assertEqual((turning['instance_ids'], turning['gears']), ([a['id'], b['id']], 2))
            with self.assertRaisesRegex(ValueError, 'Unknown'):
                manual_build.drive(engine, model, b['id'], owner='bob')

    def test_a_part_is_placed_loose_and_moved(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(inventory={'6636': 1, '3004': 2}, owner='alice')['model_id']
            upright = [1, 0, 0, 0, 1, 0, 0, 0, 1]

            def put(revision, position, **kwargs):
                return manual_build.place_loose(engine, model, revision, '3004', 16, position, upright,
                                                owner='alice', **kwargs)

            with self.assertRaisesRegex(ValueError, 'första delen'):
                put(0, [0, -24, 0])
            engine.seed_part(model, 0, '6636', owner='alice')
            self.assertFalse(put(1, [-30, -24, 0], dry_run=True)['applied'])
            revision = put(1, [-30, -24, 0])['revision']
            door = manual_build.state(engine, model, owner='alice')['pieces'][1]
            self.assertTrue(door['loose'])
            with self.assertRaisesRegex(ValueError, 'i vägen'):
                put(revision, [-30, -24, 0])
            # A loose part may be moved into the open; the mounted rules still refuse collisions.
            moved = manual_build.move(engine, model, revision, door['id'], [50, -100, 0], upright, owner='alice')
            revision = put(moved['revision'], [-30, -24, 0])['revision']
            with self.assertRaisesRegex(ValueError, 'slut'):
                put(revision, [200, -24, 0])
            with self.assertRaisesRegex(ValueError, 'Invalid rotation'):
                manual_build.place_loose(engine, model, revision, '3004', 16, [200, -24, 0],
                                         [-1, 0, 0, 0, 1, 0, 0, 0, 1], owner='alice')
            with self.assertRaisesRegex(ValueError, 'Unknown'):
                manual_build.place_loose(engine, model, revision, '3004', 16, [200, -24, 0], upright, owner='bob')

    def test_a_part_is_declared_still_or_sliding_and_slid(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            # A door: a brick resting on a tile, another on top of it, and a post in the way.
            engine.seed_part(model, 0, '6636', color=0, owner='alice')
            step = engine.build_step(model, 1, [
                {'ref': 'door', 'part_id': '3004', 'color': 0, 'position_ldu': [-30, -24, 0], 'loose': True},
                {'ref': 'top', 'part_id': '3004', 'color': 0, 'position_ldu': [-30, -48, 0]},
                {'ref': 'post', 'part_id': '3005', 'color': 0, 'position_ldu': [50, -24, 0], 'loose': True},
            ], dry_run=False, owner='alice')
            self.assertTrue(step['valid'], step)
            ids = [p['instance_id'] for p in engine.inspect_model(model, owner='alice')['pieces']]
            tile, door, top = ids[:3]

            revision = manual_build.declare(engine, model, 2, tile, fixed=True, owner='alice')['revision']
            slider = {'axis_ldraw': [1, 0, 0], 'min_ldu': 0, 'max_ldu': 60}
            revision = manual_build.declare(engine, model, revision, door, slider=slider,
                                            owner='alice')['revision']
            stored = manual_build.state(engine, model, owner='alice')['mechanism']
            self.assertEqual(stored['fixed'], [tile])  # declaring one part keeps the other
            self.assertEqual(stored['sliders'][0]['offset_ldu'], 0)

            moved = manual_build.slide(engine, model, revision, door, 20, owner='alice')
            state = manual_build.state(engine, model, owner='alice')
            self.assertEqual(state['mechanism']['sliders'][0]['offset_ldu'], 20)
            self.assertEqual([p['position'][0] for p in state['pieces'] if p['id'] in (door, top)], [-10, -10])
            for amount, message in ((50, 'slutet av sin bana'), (40, 'i vägen')):
                with self.assertRaisesRegex(ValueError, message):
                    manual_build.slide(engine, model, moved['revision'], door, amount, owner='alice')
            with self.assertRaisesRegex(ValueError, 'Unknown'):
                manual_build.declare(engine, model, moved['revision'], door, fixed=True, owner='bob')

            revision = manual_build.declare(engine, model, moved['revision'], door, owner='alice')['revision']
            self.assertNotIn('sliders', manual_build.state(engine, model, owner='alice')['mechanism'])

    def test_build_flow_authorization_and_revisions(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({'alice@example.org'}), frozenset())
            oauth = GoogleOAuth(config, Path(cache)/'oauth', SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(inventory={'3001': 2, '3024': 1}, owner='alice')['model_id']
            base = f'/models/{model}/build'
            with patch.object(Portal, 'identity', new=AsyncMock(return_value=('alice', 'alice@example.org'))) as identity:
                with TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False) as http:
                    http.cookies.set(SESSION_COOKIE, 'session-test')
                    csrf = Portal.csrf('session-test')

                    def post(operation, revision, **fields):
                        return http.post(f'{base}/{operation}', data={'csrf': csrf, 'revision': revision, **fields})

                    page = http.get(base)
                    self.assertEqual(page.status_code, 200)
                    self.assertIn('/static/builder.js', page.text)
                    self.assertIn('data-action="pick"', page.text)
                    self.assertIn("connect-src 'self'", page.headers['content-security-policy'])
                    self.assertIn(base, http.get(f'/models/{model}').text)
                    script = http.get('/static/builder.js')
                    self.assertEqual(script.status_code, 200)
                    modules = re.findall(r'from "\./(builder/\w+\.js)"', script.text)
                    self.assertGreater(len(modules), 3)
                    for module in modules:
                        self.assertEqual(http.get(f'/static/{module}').status_code, 200, module)
                    self.assertEqual(http.get('/static/builder/missing.js').status_code, 404)
                    listed = http.get(base+'/parts?q=3001').json()['parts']
                    self.assertEqual([(p['part_id'], p['quantity_remaining']) for p in listed], [('3001', 2)])
                    mesh = http.get(base+'/geometry?part=3001&color=4')
                    self.assertEqual(mesh.status_code, 200)
                    self.assertEqual(HEADER.unpack_from(mesh.content)[0], b'LEGO')
                    # The edge lines follow the triangles: end points in pairs, three floats each.
                    end = HEADER.size + 28*HEADER.unpack_from(mesh.content)[1]
                    points = int.from_bytes(mesh.content[end:end+4], 'little')
                    self.assertTrue(points and points % 2 == 0)
                    self.assertEqual(len(mesh.content), end + 4 + 12*points)
                    self.assertEqual(http.get(base+'/geometry?part=3001&color=x').status_code, 400)

                    self.assertEqual(post('seed', 0, part='3001', color=4).json(), {'revision': 1})
                    seed = http.get(base+'/state').json()
                    self.assertEqual((seed['revision'], len(seed['pieces'])), (1, 1))

                    # A click on the top of the seed brick offers the placements the engine verifies.
                    found = post('search', 1, part='3001', color=1, x=0, y=0, z=0).json()
                    self.assertTrue(found['candidates'])
                    self.assertTrue(found['complete'])
                    chosen = next(c for c in found['candidates']
                                  if c['position'] == [0, -24, 0] and c['rotation'][0] == 1)
                    self.assertEqual(chosen['center'][1], -14)
                    direct = engine.find_placements(model, 1, '3001', 1, owner='alice', limit=64,
                                                    placement_filter=PlacementFilter(position_ldu=(0, -24, 0)))
                    self.assertIn(chosen['id'], {c['placement_id'] for c in direct['candidates']})
                    # A one-stud step sideways is among the same results.
                    self.assertIn([20, -24, 0], [c['position'] for c in found['candidates']])

                    asked = post('loose', 1, part='3001', color=1, position='200,0,0',
                                 rotation='1,0,0,0,1,0,0,0,1', dry_run=1)
                    self.assertEqual(asked.json(), {'revision': 1})
                    self.assertEqual(len(http.get(base+'/state').json()['pieces']), 1)
                    self.assertEqual(post('add', 1, placement='invented').status_code, 409)
                    self.assertEqual(post('add', 0, placement=chosen['id']).status_code, 409)
                    self.assertEqual(post('add', 1, placement=chosen['id']).json(), {'revision': 2})
                    self.assertEqual(len(http.get(base+'/state').json()['pieces']), 2)
                    exhausted = post('search', 2, part='3001', color=1, x=0, y=-24, z=0).json()
                    self.assertEqual((exhausted['candidates'], exhausted['reason']), ([], 'inventory'))
                    self.assertEqual(post('undo', 2).json(), {'revision': 3})
                    self.assertEqual(len(http.get(base+'/state').json()['pieces']), 1)

                    self.assertEqual(post('search', 3, part='3001', color=1, x='nan', y=0, z=0).status_code, 400)
                    self.assertIn('data-action="remove"', page.text)
                    piece = http.get(base+'/state').json()['pieces'][0]['id']
                    self.assertEqual(post('colour', 3, piece=piece, color=1).json(), {'revision': 4})
                    self.assertEqual(post('remove', 4, piece=piece).json(), {'revision': 5})
                    self.assertEqual(http.get(base+'/state').json()['pieces'], [])
                    self.assertEqual(post('undo', 5).json(), {'revision': 6})
                    self.assertEqual(post('explode', 3).status_code, 400)
                    self.assertIn('data-action="joint"', page.text)
                    bad = http.post(base+'/undo', data={'csrf': 'wrong', 'revision': 6})
                    self.assertEqual(bad.status_code, 403)
                    identity.return_value = ('bob', 'bob@example.org')
                    self.assertEqual(http.get(base).status_code, 404)
                    self.assertEqual(http.get(base+'/state').status_code, 404)
                    self.assertEqual(post('undo', 6).status_code, 404)
                    identity.return_value = None
                    self.assertEqual(http.get(base+'/state').status_code, 401)
                    self.assertEqual(post('undo', 6).status_code, 401)
                    self.assertEqual(engine.inspect_model(model, owner='alice')['revision'], 6)

    def test_browsing_parts(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({'alice@example.org'}), frozenset())
            oauth = GoogleOAuth(config, Path(cache)/'oauth', SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            free = engine.create_model(owner='alice')['model_id']
            stocked = engine.create_model(inventory={'3001': 1, '3024': 1}, owner='alice')['model_id']
            engine.seed_part(stocked, 0, '3001', color=4, owner='alice')
            with patch.object(Portal, 'identity', new=AsyncMock(return_value=('alice', 'alice@example.org'))):
                with TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False) as http:
                    def get(model, path):
                        return http.get(f'/models/{model}/build/{path}')

                    found = get(free, 'categories').json()
                    self.assertFalse(found['finite'])
                    self.assertIn('Brick', found['categories'])
                    first = get(free, 'parts?category=Brick').json()
                    # Plain bricks lead, one page at a time.
                    self.assertEqual(first['parts'][0]['part_id'], '3005')
                    self.assertEqual((len(first['parts']), first['more']), (24, True))
                    second = get(free, 'parts?category=Brick&offset=24').json()
                    self.assertFalse({p['part_id'] for p in first['parts']} & {p['part_id'] for p in second['parts']})
                    self.assertEqual(get(free, 'parts?offset=x').status_code, 400)

                    self.assertEqual(get(stocked, 'categories').json(),
                                     {'categories': ['Brick', 'Plate'], 'finite': True})
                    listed = lambda query: [p['part_id'] for p in get(stocked, 'parts?' + query).json()['parts']]
                    self.assertEqual(listed(''), ['3001', '3024'])
                    self.assertEqual(listed('remaining=1'), ['3024'])
                    self.assertEqual(listed('category=Brick'), ['3001'])
                    self.assertEqual(get(stocked, 'state').json()['front'], [0, 0, -1])
                    self.assertEqual(get(stocked, 'colours?part=3001').json(), {'colours': None})
                    coloured = engine.create_model(owner='alice', color_inventory=[
                        {'part_id': '3001', 'color': 4, 'quantity': 2},
                        {'part_id': '3001', 'color': 1, 'quantity': 1},
                        {'part_id': '3024', 'color': 14, 'quantity': 1}])['model_id']
                    engine.seed_part(coloured, 0, '3001', color=1, owner='alice')
                    self.assertEqual(get(coloured, 'colours?part=3001').json()['colours'],
                                     [{'code': 1, 'remaining': 0}, {'code': 4, 'remaining': 2}])

    def test_moving_a_mounted_part(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            revision = engine.seed_part(model, 0, '3001', color=4, owner='alice')['revision']
            add = lambda part, point: manual_build.placements(engine, model, revision, part, 1, point, owner='alice')
            found = add('3024', (-30, -8, 0))
            revision = engine.add_part(model, found['revision'], found['candidates'][0]['id'], owner='alice')['revision']
            base, plate = (p['id'] for p in manual_build.state(engine, model, owner='alice')['pieces'])

            places = manual_build.move_placements(engine, model, revision, plate, (10, -8, 10), owner='alice')
            spot = next(c for c in places['candidates'] if tuple(c['position']) == (30.0, -8.0, 10.0))
            moved = manual_build.move(engine, model, revision, plate, list(spot['position']),
                                      list(spot['rotation']), owner='alice')
            pieces = manual_build.state(engine, model, owner='alice')['pieces']
            self.assertEqual([p['id'] for p in pieces], [base, plate])
            self.assertEqual(tuple(pieces[1]['position']), (30.0, -8.0, 10.0))
            revision = moved['revision']

            identity = [1, 0, 0, 0, 1, 0, 0, 0, 1]
            for position, rotation in (((30, -80, 10), identity), ((30, -8, 10), [2, 0, 0, 0, 1, 0, 0, 0, 1])):
                with self.assertRaises(ValueError):
                    manual_build.move(engine, model, revision, plate, list(position), rotation, owner='alice')
            with self.assertRaises(ValueError):
                manual_build.move_placements(engine, model, revision, plate, (0, 0, 0), owner='bob')
            undone = engine.undo(model, revision, owner='alice')
            self.assertEqual(undone['undone'], 'move')
            pieces = manual_build.state(engine, model, owner='alice')['pieces']
            self.assertNotEqual(tuple(pieces[1]['position']), (30.0, -8.0, 10.0))

    def test_what_hangs_on_a_part_follows_it(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            revision = engine.seed_part(model, 0, '3001', color=4, owner='alice')['revision']
            for part, point in (('3001', (0, -24, 0)), ('3024', (-10, -32, -10))):
                found = manual_build.placements(engine, model, revision, part, 1, point, owner='alice')
                # Unturned, so that a move to another unturned place is a pure shift.
                choice = min((c for c in found['candidates'] if c['rotation'][0] == 1),
                             key=lambda c: sum(abs(a - b) for a, b in zip(c['position'], point)))
                revision = engine.add_part(model, revision, choice['id'], owner='alice')['revision']
            positions = lambda: {p['id']: tuple(p['position'])
                                 for p in manual_build.state(engine, model, owner='alice')['pieces']}
            base, brick, plate = positions()
            start = positions()
            self.assertNotEqual(start[brick][0], 20)
            self.assertEqual(manual_build.joint_partners(engine, model, brick, owner='alice')['carried'], [plate])

            def shift(alone):
                places = manual_build.move_placements(engine, model, revision, brick, (20, -24, 0),
                                                      alone=alone, owner='alice')
                spot = next(c for c in places['candidates']
                            if tuple(c['position']) == (20.0, -24.0, 0.0) and c['rotation'][0] == 1)
                # A dry run only answers whether it would fit.
                tried = manual_build.move(engine, model, revision, brick, list(spot['position']),
                                          list(spot['rotation']), alone=alone, dry_run=True, owner='alice')
                self.assertEqual((tried['valid'], tried['applied'], tried['revision']), (True, False, revision))
                self.assertEqual(positions(), start)
                return manual_build.move(engine, model, revision, brick, list(spot['position']),
                                         list(spot['rotation']), alone=alone, owner='alice')

            for alone in (False, True):
                revision = shift(alone)['revision']
                self.assertEqual(positions()[brick][0], 20)
                follows = 0 if alone else 20 - start[brick][0]
                self.assertEqual(positions()[plate][0], start[plate][0] + follows)
                revision = engine.undo(model, revision, owner='alice')['revision']
                self.assertEqual(positions(), start)

            # Alone, the brick may not leave the plate in the air.
            rotation = [1, 0, 0, 0, 1, 0, 0, 0, 1]
            with self.assertRaises(ValueError):
                manual_build.move(engine, model, revision, brick, [60, -24, 0], rotation,
                                  alone=True, owner='alice')
            self.assertEqual(positions(), start)

    def test_parts_that_can_turn(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            revision = engine.seed_part(model, 0, '3001', color=4, owner='alice')['revision']
            for point in ((-30, -8, 0), (20, -8, 0)):
                part = '3024' if point[0] < 0 else '3022'
                found = manual_build.placements(engine, model, revision, part, 1, point, owner='alice')
                choice = min(found['candidates'], key=lambda c: abs(c['position'][0] - point[0]))
                revision = engine.add_part(model, revision, choice['id'], owner='alice')['revision']
            base, single, double = (p['id'] for p in manual_build.state(engine, model, owner='alice')['pieces'])
            # A plate on one stud turns about it; a plate on four studs does not.
            self.assertEqual(manual_build.joint_partners(engine, model, single, owner='alice'),
                             {'joints': [{'id': base, 'ball': False}], 'carried': []})
            self.assertEqual(manual_build.joint_partners(engine, model, double, owner='alice'),
                             {'joints': [], 'carried': []})
            # Turning the base instead would swing the model around the small plate.
            self.assertEqual(manual_build.joint_partners(engine, model, base, owner='alice')['joints'], [])

    def test_turning_joints(self):
        with TemporaryDirectory() as cache:
            config = Config(ORIGIN, 'test-client', 'test-secret', frozenset({'alice@example.org'}), frozenset())
            oauth = GoogleOAuth(config, Path(cache)/'oauth', SignedIdentity(config))
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            base = f'/models/{model}/build'
            hinge = engine.seed_part(model, 0, '73983', owner='alice')['instance_id']
            with patch.object(Portal, 'identity', new=AsyncMock(return_value=('alice', 'alice@example.org'))):
                with TestClient(http_app(engine, oauth), base_url=ORIGIN, follow_redirects=False) as http:
                    http.cookies.set(SESSION_COOKIE, 'session-test')

                    def turn(revision, degrees, on=hinge):
                        return http.post(f'{base}/turn', data={
                            'csrf': Portal.csrf('session-test'), 'revision': revision,
                            'moving': hinge, 'on': on, 'degrees': degrees, 'axis': 'y'})

                    self.assertEqual(turn(1, 22.5).json(), {'revision': 2})
                    self.assertEqual(turn(2, 22.5).json(), {'revision': 3})
                    pieces = http.get(base+'/state').json()['pieces']
                    # One instance, drawn as its two posed halves.
                    self.assertEqual({(p['id'], p['part_id']) for p in pieces}, {(hinge, '73983')})
                    self.assertEqual([p['mesh'] for p in pieces], ['2429', '2430'])
                    self.assertEqual(engine.inspect_model(model, owner='alice')['pieces'][0]['joint_angle_deg'], 45)
                    blocked = turn(3, -90)
                    self.assertEqual(blocked.status_code, 400)
                    self.assertIn('halvor', blocked.json()['error'])
                    self.assertEqual(turn(3, 'nan').status_code, 400)
                    self.assertEqual(turn(2, 22.5).status_code, 409)

    def test_reused_checks_match_fresh_ones_and_end_with_the_revision(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            engine.seed_part(model, 0, '3001', color=4, owner='alice')

            def near(revision, point):
                return manual_build.placements(engine, model, revision, '3001', 1, point, owner='alice')

            def fresh(revision, point):
                manual_build._checked.clear()
                return near(revision, point)

            expected = fresh(1, (20, -24, 0))
            fresh(1, (0, -24, 0))
            with patch.object(engine.mechanics, 'check', wraps=engine.mechanics.check) as check:
                self.assertEqual(near(1, (20, -24, 0)), expected)  # One stud over.
                reused = check.call_count
                check.reset_mock()
                self.assertEqual(fresh(1, (20, -24, 0)), expected)
                self.assertLess(reused, check.call_count)

            chosen = next(c for c in near(1, (0, -24, 0))['candidates'] if c['position'] == (0, -24, 0))
            engine.add_part(model, 1, chosen['id'], owner='alice')
            # The place just filled is free no longer.
            after = near(2, (0, -24, 0))
            self.assertNotIn((0, -24, 0), [c['position'] for c in after['candidates']])
            self.assertEqual(after, fresh(2, (0, -24, 0)))

    def test_leaving_out_distant_studs_keeps_every_pose_in_the_box(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            engine.seed_part(model, 0, '3811', color=2, owner='alice')  # A baseplate: many studs.
            found = manual_build.placements(engine, model, 1, '3001', 4, (0, -24, 0), owner='alice')
            chosen = next(c for c in found['candidates'] if c['position'] == (0, -24, 0))
            engine.add_part(model, 1, chosen['id'], owner='alice')
            anchors = engine._model(model, owner='alice').index.all()
            box = ((-60, -90, -50), (70, 20, 80))
            # Bricks, a plate, a part with side studs, one with a bar and an axle.
            for part in ('3001', '3024', '87087', '3957', '3705'):
                for side in (False, True):
                    with self.subTest(part=part, side=side):
                        def poses(**options):
                            return [p for p in engine.mechanics.typed_proposals(
                                        part, anchors, side_studs_only=side, **options)
                                    if all(lo <= v <= hi for v, lo, hi in zip(p.pose.translation, *box))]
                        self.assertEqual(poses(box=box), poses())

    def test_a_drag_finds_the_same_nearest_places_sooner(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model(owner='alice')['model_id']
            engine.seed_part(model, 0, '3811', color=2, owner='alice')
            unturned = (1, 0, 0, 0, 1, 0, 0, 0, 1)

            def nearest(found, point):
                turned = [c for c in found['candidates']
                          if all(abs(a - b) < 1e-3 for a, b in zip(c['rotation'], unturned))]
                turned.sort(key=lambda c: math.dist(c['position'], point))  # Stable, as in the page.
                return [c['id'] for c in turned[:manual_build.DRAG_PLACES]]

            for point in ((0, -24, 0), (53, -24, -31), (130, -60, 90)):
                with self.subTest(point=point):
                    def search(**options):
                        manual_build._checked.clear()
                        with patch.object(engine.mechanics, 'check', wraps=engine.mechanics.check) as check:
                            return (manual_build.placements(
                                engine, model, 1, '3001', 4, point, owner='alice', **options), check.call_count)
                    full, all_checks = search()
                    short, few_checks = search(rotation=unturned)
                    self.assertTrue(short['partial'])
                    self.assertNotIn('partial', full)
                    self.assertEqual(len(nearest(full, point)), manual_build.DRAG_PLACES)
                    self.assertEqual(nearest(short, point), nearest(full, point))
                    self.assertLess(few_checks, all_checks / 3)


if __name__ == '__main__':
    unittest.main()
