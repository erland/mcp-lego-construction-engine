"""Mounting a submodel by a chosen part and connector."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelConnectorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache.name))

    def add(self, model, revision, part, anchor, choose):
        found = self.e.find_placements(model, revision, part, 0, anchor_id=anchor, limit=64)
        chosen = next(c for c in found['candidates'] if choose(c['position_ldu']))
        return self.e.add_part(model, revision, chosen['placement_id'])['instance_id']

    def rows(self, model, instance):
        piece, = self.e.inspect_model(model, instance_ids=[instance], include_connectors=True)['pieces']
        return piece['connectors']

    def setUp(self):
        self.e = Engine(self.mechanics)
        self.model = self.e.create_model()['model_id']
        self.beam = self.e.seed_part(self.model, 0, '32316', 0)['instance_id']  # 5L, holes along Z
        # The draft is a beam carrying a pin near each end.
        self.draft = self.e.create_submodel(self.model, 1, 'two pins')['model_id']
        carrier = self.e.seed_part(self.draft, 0, '32316', 0)['instance_id']
        self.near = self.add(self.draft, 1, '2780', carrier, lambda p: p[2] == -40)
        self.far = self.add(self.draft, 2, '2780', carrier, lambda p: p[2] == 40)

    def requirement(self, pin, hole):
        target = self.rows(self.model, self.beam)[hole]
        return {'source_instance_id': pin, 'target_instance_id': self.beam,
                'target_connector_id': target['connector_id'],
                'target_profile_version': target['profile_version']}

    def search(self, **kwargs):
        return self.e.find_submodel_placements(self.model, 1, self.draft, 3, self.beam, limit=16, **kwargs)

    def test_the_named_pin_goes_into_the_named_hole(self):
        holes = self.rows(self.model, self.beam)
        end = max(range(len(holes)), key=lambda i: holes[i]['position_ldu'][2])
        found = self.search(connector_requirements=[self.requirement(self.near, end)])
        self.assertTrue(found['candidates'], found)
        self.assertTrue(all(c['connector_requirements']['satisfied'] for c in found['candidates']))
        mounted = self.e.add_submodel(self.model, 1, found['candidates'][0]['placement_id'])
        # Instance IDs keep the draft's build order: carrier, near pin, far pin.
        pieces = {p['instance_id']: p for p in self.e.inspect_model(self.model)['pieces']}
        near, far = (pieces[i] for i in mounted['instance_ids'][1:])
        self.assertIn(self.beam, near['contacts'])
        self.assertAlmostEqual(near['position_ldu'][2], holes[end]['position_ldu'][2], delta=10)

    def test_two_pins_need_holes_that_far_apart(self):
        holes = self.rows(self.model, self.beam)
        order = sorted(range(len(holes)), key=lambda i: holes[i]['position_ldu'][2])
        apart = self.search(connector_requirements=[self.requirement(self.near, order[0]),
                                                    self.requirement(self.far, order[-1])])
        self.assertTrue(apart['candidates'], apart)
        # The pins are four studs apart, so neighbouring holes cannot take both.
        beside = self.search(connector_requirements=[self.requirement(self.near, order[0]),
                                                     self.requirement(self.far, order[1])])
        self.assertEqual(beside['candidates'], [])

    def test_wrong_addresses_are_refused(self):
        row = self.requirement(self.near, 0)
        for change, message in (({'source_instance_id': self.beam}, 'source instance'),
                                ({'target_instance_id': self.near}, 'target instance'),
                                ({'target_profile_version': '0' * 64}, 'Stale target')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                self.search(connector_requirements=[dict(row, **change)])


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SubmodelConnectorMCPTest(MCPScenarioTestCase):
    @mcp_scenario
    async def test_requirement_from_inspection_to_mount(self, call, session, ldraw):
        parent = (await call('create_model'))['model_id']
        beam = (await seed_first(call, model_id=parent, expected_revision=0, part_id='32316'))['instance_id']
        draft = (await call('create_submodel', model_id=parent, expected_revision=1))['model_id']
        pin = (await seed_first(call, model_id=draft, expected_revision=0, part_id='2780'))['instance_id']
        inspected = await call('inspect_model', model_id=parent, include_connectors=True)
        hole = inspected['pieces'][0]['connectors'][0]
        args = dict(model_id=parent, expected_revision=1, submodel_id=draft, submodel_revision=1, anchor_id=beam)
        requirement = {'source_instance_id': pin, 'target_instance_id': beam,
                       'target_connector_id': hole['connector_id'],
                       'target_profile_version': hole['profile_version']}
        found = await call('find_submodel_placements', **args, connector_requirements=[requirement])
        self.assertTrue(found['candidates'], found)
        self.assertTrue(found['candidates'][0]['connector_requirements']['satisfied'])
        await call('add_part', model_id=parent, expected_revision=1,
                   placement_id=found['candidates'][0]['placement_id'])
        await call('find_submodel_placements', **args, connector_requirements=[requirement], expect_error='Stale revision')


if __name__ == '__main__':
    unittest.main()
