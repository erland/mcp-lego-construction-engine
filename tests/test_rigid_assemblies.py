"""Fixed-pose shortcuts expose only verified, unobstructed external studs."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.mechanics import Mechanics
from lego_engine.rigid_assemblies import components
from lego_engine.coverage import analyze_coverage


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class RigidAssembliesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        base = Path(temp.name)
        source = Path(os.environ['LDRAW_ROOT'])
        root = base / 'ldraw'
        root.mkdir()
        (root / 'parts').mkdir()
        for filename in ('p', 'LDConfig.ldr'):
            original = next(p for p in source.iterdir() if p.name.lower() == filename.lower())
            (root / filename).symlink_to(original)
        for filename in ('s', '3024.dat', '3023.dat'):
            (root / 'parts' / filename).symlink_to(source / 'parts' / filename)
        identity = '1 0 0 0 1 0 0 0 1'

        def write(name, refs, org='Shortcut', title='Minifig Head Test Assembly'):
            (root / 'parts' / (name + '.dat')).write_text(
                f'0 {title}\n0 Name: {name}.dat\n0 !LDRAW_ORG {org} UPDATE 2026-01\n'
                '0 BFC CERTIFY CCW\n\n' + '\n'.join(refs) + '\n')

        def ref(name, xyz='0 0 0', matrix=identity):
            return f'1 16 {xyz} {matrix} {name}.dat'

        write('stack', [ref('3024'), ref('3024', '0 -8 0')])
        write('turn', [ref('stack', '40 0 0', '0 -1 0 1 0 0 0 0 1')])
        write('separated', [ref('3024'), ref('3024', '40 0 0')])
        # A part outside the catalog still obstructs an otherwise exposed stud.
        write('cover', [ref('3024', '0 -8 0')], org='Part', title='Figure Test Cover')
        write('blocked', [ref('3024'), ref('cover')])
        write('scaled', [ref('3024', matrix='2 0 0 0 1 0 0 0 1')])
        write('mirrored', [ref('3024', matrix='-1 0 0 0 1 0 0 0 1')])
        write('missing', [ref('3024'), ref('absent')])
        write('cyclic', [ref('cyclechild')])
        write('cyclechild', [ref('cyclic')])
        write('mixed', [ref('3024'), '3 16 0 0 0 1 0 0 0 0 1'])
        cls.m = Mechanics(root, base / 'cache')
        cls.real = Mechanics(source, base / 'real-cache')

    def contacts(self, name):
        return {(c.kind, c.position, c.axis) for c in self.m.info(name).connectors}

    def test_internal_pair_is_consumed_and_nested_rotation_preserved(self):
        self.assertEqual(self.contacts('stack'), {
            ('stud', (0,-8,0), (0,-1,0)), ('anti_stud', (0,8,0), (0,1,0))})
        self.assertEqual(self.contacts('turn'), {
            ('stud', (48,0,0), (1,0,0)), ('anti_stud', (32,0,0), (-1,0,0))})
        self.assertEqual(len(self.contacts('separated')), 4)

    def test_unknown_connector_does_not_make_sibling_transparent(self):
        self.assertEqual(self.contacts('blocked'), {('anti_stud',(0,8,0),(0,1,0))})

    def test_nonrigid_incomplete_and_cyclic_trees_rejected(self):
        walker, _ = self.m.service.walker()
        for name in ('scaled','mirrored','missing','cyclic','mixed'):
            with self.subTest(name=name):
                self.assertIsNone(components(self.m.root, walker, name+'.dat'))
                self.assertFalse(self.m.capabilities(name))

    def test_real_headwear_can_be_placed_as_one_part(self):
        m = self.real
        for part in ('11303c01','2544c01','30114c01','30175c01','4506c01','61189c01'):
            with self.subTest(part=part):
                self.assertEqual(m.capabilities(part), ('underside_stud_socket',))
                engine = Engine(m)
                model = engine.create_model()['model_id']
                anchor = engine.seed_part(model,0,'3626c')['instance_id']
                result = engine.find_placements(model,1,part,anchor_id=anchor,
                    placement_filter=PlacementFilter(position_ldu=(0,0,0),quarter_turns=[0]))
                self.assertEqual(len(result['candidates']),1,result)
                self.assertFalse(engine.diagnose_placement(model,1,part,
                    position_ldu=(20,0,0))['valid'])
                engine.add_part(model,1,result['candidates'][0]['placement_id'])
                self.assertEqual(engine.inspect_model(model)['pieces'][-1]['contacts'], (anchor,))

    def test_incomplete_support_remains_visible(self):
        m = self.real
        self.assertFalse(m.capabilities('76382'))
        self.assertFalse(m.capabilities('73200b-f1'))
        self.assertIsNone(m.catalog_part('3815c01'))
        report = analyze_coverage(m,[{'source':'ldraw','id':'30175c01','quantity':1}])
        self.assertEqual(report['parts'][0]['status'],'connections_detected')
        # Detected contacts are not proof that a particular head will fit.
        for part in ('6122c01','6122c02'):
            self.assertEqual(m.capabilities(part), ('underside_stud_socket',))
            engine = Engine(m)
            model = engine.create_model()['model_id']
            anchor = engine.seed_part(model,0,'3626c')['instance_id']
            result = engine.find_placements(model,1,part,anchor_id=anchor,
                placement_filter=PlacementFilter(position_ldu=(0,0,0),quarter_turns=[0]))
            self.assertFalse(result['candidates'])
