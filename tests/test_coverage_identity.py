"""Geometry proxies do not loosen identity or transform validation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from app.library.headers import Header
from lego_engine.coverage import _canonical_geometry
from lego_engine.coverage_identity import fallback


class GeometryIdentityTest(unittest.TestCase):
    def test_physical_colour_shortcut_requires_identity_transform_and_one_reference(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root / 'parts').mkdir()
            header = Header(description='_Colour', org_type='Shortcut', qualifiers=['Physical_Colour'])
            target = Header(description='Brick  1 x  2', org_type='Part')
            mechanics = SimpleNamespace(root=root, catalog_headers={'100':header,'200':target})
            file = root / 'parts/100.dat'
            valid = '1 4 0 0 0 1 0 0 0 1 0 0 0 1 200.dat'
            for line in (valid.replace('4 0 0 0','4 1 0 0'), valid.replace('1 4','1 16'),
                         valid+'\n'+valid, valid+'\n2 24 0 0 0 1 0 0'):
                file.write_text('0 _Colour\n'+line+'\n')
                self.assertIsNone(fallback(mechanics,'test',{},None,'100',_canonical_geometry))
            file.write_text('0 _Colour\n'+valid+'\n')
            reference, evidence = fallback(mechanics,'test',{},None,'100',_canonical_geometry)
            self.assertEqual(reference,'200')
            self.assertEqual(evidence['method'],'physical_colour_shortcut')

    def test_conflicting_explicit_candidates_never_use_fallback(self):
        self.assertIsNone(fallback(None, '100', {}, 'ambiguous_identity', None, _canonical_geometry))

    def test_named_family_normalization_keeps_distinguishing_features(self):
        from lego_engine.coverage_identity import _matching_named_family
        matches = (
            ('Panel 1 x 2 x 1 [Rounded Corners]', 'Panel  1 x  2 x  1 with Rounded Corners'),
            ('Panel 1 x 2 x 1 with Rounded Corners and Central Divider',
             'Panel 1 x 2 x 1 with Thin Central Divider and Rounded Corners'),
            ('Door Frame 1 x 4 x 6 Type 2', 'Door 1 x 4 x 6 Frame'),
            ('Trash Can with 4 Cover Holders', 'Container 2 x 2 Rubbish Bin with 4 Cover Holders'),
            ('Minifig Head [Plain] [Hollow Stud]', 'Minifig Head with Hollow Stud'),
        )
        for source, target in matches:
            with self.subTest(source=source):
                self.assertTrue(_matching_named_family(source, target))
        mismatches = (
            ('Panel 1 x 2 x 3 [Rounded Corners]', matches[0][1]),
            ('Panel 1 x 2 x 1 with Central Divider', matches[0][1]),
            ('Panel 1 x 2 x 1 with Sharp Corners', matches[0][1]),
            ('Door Frame 1 x 4 x 6 Type 2', 'Door 1 x 4 x 6 Frame Type 1'),
            ('Door Frame 1 x 4 x 6', 'Window 1 x 4 x 6 Frame'),
            ('Door Frame 1 x 4 x 6', 'Door 1 x 4 x 5 Frame'),
            ('Trash Can with 2 Cover Holders', matches[3][1]),
            ('Container 4 x 4 Rubbish Bin with 4 Cover Holders', matches[3][1]),
            ('Minifig Head [Plain] [Hollow Stud]', 'Minifig Head with Blocked Hollow Stud'),
            ('Minifig Head [Plain] [Solid Stud]', matches[4][1]),
            ('Minidoll Head, Narrow Jawline [Plain]', 'Figure Friends Head without Pattern'),
        )
        for source, target in mismatches:
            with self.subTest(source=source, target=target):
                self.assertFalse(_matching_named_family(source, target))

    def test_new_family_does_not_follow_moved_or_shortcut_number(self):
        target = Header(description='Door 1 x 4 x 6 Frame', org_type='Part')
        alias = Header(description='~Moved to 200', org_type='Part', first_reference='200.dat')
        shortcut = Header(description='Door 1 x 4 x 6 Frame', org_type='Shortcut')
        mechanics = SimpleNamespace(catalog_headers={'100':alias,'200':target,'300':shortcut})
        metadata = {'name':'Door Frame 1 x 4 x 6 Type 2'}
        self.assertIsNone(fallback(mechanics,'100',metadata,'unknown_identity',None,lambda h,p:'200'))
        self.assertIsNone(fallback(mechanics,'300',metadata,'unknown_identity',None,_canonical_geometry))
