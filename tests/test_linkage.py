"""A steering rack moves its links, and the hubs turn to stay a link away."""
from math import dist
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

DOWN = [0, -1, 0, 1, 0, 0, 0, 0, 1]      # a part's local +X turned to point down
ALONG_X = [0, 0, 1, 0, 1, 0, -1, 0, 0]
SINE, COSINE = .3125, (1 - .3125 ** 2) ** .5


def yaw(sine):
    cosine = (1 - sine * sine) ** .5
    return [cosine, 0, sine, 0, 1, 0, -sine, 0, cosine]


def link_pose(start, end):
    """A link runs its local +Z from socket to socket, its sockets opening along Y."""
    u = [(b - a) / 100 for a, b in zip(start, end)]
    x = [u[2], 0, -u[0]]
    return list(start), [x[0], 0, u[0], x[1], 1, u[1], x[2], 0, u[2]]


def steering():
    """(ref, part, position, rotation): rack first, then links, hubs, kingpins and a frame."""
    rows = [('rack', '87761', [0, 0, 0], None)]
    rows += [(f'rball{n}', '6628', [s * 60, -10, 0], DOWN) for n, s in (('L', -1), ('R', 1))]
    for n, s in (('L', -1), ('R', 1)):
        arm = (s * (140 + 40 * SINE), -20, 40 * COSINE)
        rows.append((f'link{n}', '2739a', *link_pose((s * 60, -20, 0), arm)))
        rows.append((f'aball{n}', '6628', [arm[0], -10, arm[2]], DOWN))
        rows.append((f'hub{n}', '32523', [s * 140 + 20 * s * SINE, 0, 20 * COSINE], yaw(s * SINE)))
        rows.append((f'pin{n}', '2780', [s * 140, 10, 0], DOWN))
    rows.append(('frame', '32278', [0, 20, 0], ALONG_X))
    return [{'ref': ref, 'part_id': part, 'color': 0, 'position_ldu': position,
             **({'rotation_ldraw': rotation} if rotation else {})}
            for ref, part, position, rotation in rows]


def travel(instance_id, most=20):
    return [{'instance_id': instance_id, 'axis_ldraw': [1, 0, 0], 'min_ldu': -most, 'max_ldu': most}]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class Steering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.m = self.e.create_model()['model_id']
        rows = steering()
        self.e.seed_part(self.m, 0, rows[0]['part_id'], color=0)
        step = self.e.build_step(self.m, 1, rows[1:], dry_run=False)
        self.assertTrue(step['valid'], step)
        pieces = self.e.inspect_model(self.m)['pieces']
        self.ids = dict(zip((r['ref'] for r in rows), (p['instance_id'] for p in pieces)))

    def revision(self):
        return self.e.inspect_model(self.m)['revision']

    def declare(self, *fixed):
        self.e.set_mechanism(self.m, self.revision(), [self.ids[r] for r in fixed or ('frame',)],
                             travel(self.ids['rack']))

    def slide(self, amount, **options):
        return self.e.swing_parts(self.m, self.revision(), self.ids['rack'], slide_ldu=amount, **options)

    def pieces(self):
        return {p['instance_id']: p for p in self.e.inspect_model(self.m)['pieces']}

    def assert_linked(self):
        pieces = self.pieces()
        model = self.e._model(self.m)
        for n in 'LR':
            link = model.index.get(self.ids[f'link{n}'])
            sockets = [link.pose.point(c.position) for c in link.info.connectors if c.kind == 'ball_socket']
            for name, socket in zip((f'rball{n}', f'aball{n}'), sockets):
                ball = model.index.get(self.ids[name])
                point, = (ball.pose.point(c.position) for c in ball.info.connectors if c.kind == 'ball')
                self.assertLess(dist(point, socket), .01, name)
            self.assertIn(self.ids[f'link{n}'], pieces)

    def test_one_call_steers_both_hubs_and_the_frame_stays(self):
        self.declare()
        frame = self.pieces()[self.ids['frame']]['position_ldu']
        for amount in (10, -20, 10):
            before = self.pieces()[self.ids['hubL']]['position_ldu']
            moved = self.slide(amount)
            self.assertTrue(moved['applied'], moved)
            self.assertEqual(len(moved['solved']), 2, moved)
            self.assertNotIn(self.ids['frame'], moved['carried_instance_ids'])
            self.assertNotEqual(self.pieces()[self.ids['hubL']]['position_ldu'], before)
            self.assertEqual(self.pieces()[self.ids['frame']]['position_ldu'], frame)
            self.assert_linked()
        self.assertEqual(moved['offset_ldu'], 0.0)

    def test_a_side_with_no_joint_to_turn_on_is_refused(self):
        # Both ends of the left link are held: its hub is declared fixed.
        self.declare('frame', 'aballL')
        refused = self.slide(10)
        self.assertEqual((refused['valid'], refused['diagnostic']['reason']),
                         (False, 'link_end_is_fixed'), refused)
        # Further than the arm can follow: the link does not reach.
        self.e.set_mechanism(self.m, self.revision(), [self.ids['frame']], travel(self.ids['rack'], 60))
        short = self.slide(50)['diagnostic']
        self.assertEqual((short['reason'], short['needed_ldu']), ('link_cannot_reach', 100.0), short)
        self.assertLess(short['max_ldu'], 100)


class SteeringMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_steering_through_the_tools(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        rows = steering()
        await seed_first(call, **ref, expected_revision=0, part_id=rows[0]['part_id'])
        built = await call('build_step', **ref, expected_revision=1, parts=rows[1:], dry_run=False)
        self.assertTrue(built['valid'], built)
        ids = [p['instance_id'] for p in (await call('inspect_model', **ref))['pieces']]
        named = dict(zip((r['ref'] for r in rows), ids))
        await call('set_mechanism', **ref, expected_revision=2, fixed=[named['frame']],
                   sliders=travel(named['rack']))
        moved = await call('swing_parts', **ref, expected_revision=3, instance_id=named['rack'],
                           slide_ldu=10)
        self.assertEqual((moved['applied'], len(moved['solved'])), (True, 2), moved)


if __name__ == '__main__':
    unittest.main()
