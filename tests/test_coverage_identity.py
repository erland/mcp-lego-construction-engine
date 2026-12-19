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
