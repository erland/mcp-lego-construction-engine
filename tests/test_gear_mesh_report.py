"""Saying which gears engage, not only that they fit."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics
from mcp_test_support import MCPScenarioTestCase, mcp_scenario, seed_first

ACROSS = [0, 0, 1, 0, 1, 0, -1, 0, 0]


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class GearMeshReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cls.temporary.name))

    def differential(self):
        """A differential in a 5 x 7 frame with its drive shaft through one end."""
        engine = Engine(self.mechanics)
        model = engine.create_model()['model_id']
        engine.seed_part(model, 0, '64179')
        rows = [{'ref': ref, 'part_id': part, 'color': 0, 'position_ldu': position, 'rotation_ldraw': rotation}
                for ref, part, position, rotation in (
                    ('right', '3705', [50, 0, 0], [1, 0, 0, 0, 1, 0, 0, 0, 1]),
                    ('left', '3705', [-50, 0, 0], [1, 0, 0, 0, 1, 0, 0, 0, 1]),
                    ('case', '62821', [0, 0, 0], ACROSS),
                    ('drive', '3705', [0, 0, 65], ACROSS))]
        step = engine.build_step(model, 1, rows, dry_run=False)
        self.assertTrue(step['valid'], step)
        ids = {row['ref']: row['instance_id'] for row in step['parts']}
        return engine, model, step['revision'] if 'revision' in step else 2, ids

    def pinion(self, part):
        return {'ref': 'pinion', 'part_id': part, 'color': 0, 'position_ldu': [0, 0, 35],
                'rotation_ldraw': [1, 0, 0, 0, 1, 0, 0, 0, 1]}

    def test_the_twenty_tooth_pinion_drives_the_ring_and_the_twelve_does_not(self):
        engine, model, _, ids = self.differential()
        revision = engine.inspect_model(model)['revision']
        for part, partners in (('32269', [ids['case']]), ('32270', [])):
            with self.subTest(part=part):
                pose = self.pinion(part)
                found = engine.diagnose_placement(model, revision, part, position_ldu=pose['position_ldu'],
                                                  rotation_ldraw=pose['rotation_ldraw'])
                self.assertEqual((found['valid'], found['meshes_with']), (True, partners), found)
                step = engine.build_step(model, revision, [pose])
                self.assertEqual(step['parts'][0]['meshes_with'],
                                 [{'instance_id': i} for i in partners], step)

    def test_search_and_inspection_say_the_same_and_only_for_toothed_parts(self):
        engine, model, _, ids = self.differential()
        revision = engine.inspect_model(model)['revision']
        found = engine.find_placements(model, revision, '32269', color=0, limit=64)['candidates']
        self.assertTrue(any(c['meshes_with'] == [ids['case']] for c in found), found)
        self.assertTrue(any(c['meshes_with'] == [] for c in found), found)
        axles = engine.find_placements(model, revision, '3705', color=0)['candidates']
        self.assertFalse(any('meshes_with' in c for c in axles))

        engine.build_step(model, revision, [self.pinion('32269')], dry_run=False)
        rows = {p['instance_id']: p for p in engine.inspect_model(model)['pieces']}
        pinion = next(p for p in rows.values() if p['part_id'] == '32269')
        self.assertEqual(pinion['meshes_with'], [ids['case']])
        self.assertEqual(rows[ids['case']]['meshes_with'], [pinion['instance_id']])
        self.assertNotIn('meshes_with', rows[ids['drive']])


class GearMeshReportMCP(MCPScenarioTestCase):
    @mcp_scenario
    async def test_the_compact_views_keep_an_empty_list(self, call, session, ldraw):
        ref = {'model_id': (await call('create_model'))['model_id']}
        await seed_first(call, **ref, expected_revision=0, part_id='3647')
        pieces = (await call('inspect_model', **ref, compact=True))['pieces']
        self.assertEqual(pieces[0]['meshes_with'], [])


if __name__ == '__main__':
    unittest.main()
