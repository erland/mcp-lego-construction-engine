"""Source rules can be tested without motor connector extraction."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lego_engine.coverage_expectations import SourceExpectations


class SourceExpectationsTest(unittest.TestCase):
    def test_nested_orientation_scale_inversion_and_assembly_boundary(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            for path in ('parts/s', 'p'):
                (root / path).mkdir(parents=True)
            def write(path, content):
                (root / path).write_text(content)
            write('p/stud.dat', '0 Stud\n')
            write('parts/1.dat', '0 Test\n'
                  '1 16 0 0 0 0 -1 0 1 0 0 0 0 1 s\\nested.dat\n'
                  '1 16 0 0 0 2 0 0 0 2 0 0 0 2 stud.dat\n'
                  '0 BFC INVERTNEXT\n'
                  '1 16 0 0 0 1 0 0 0 1 0 0 0 1 stud.dat\n'
                  '1 16 0 0 0 1 0 0 0 1 0 0 0 1 2.dat\n'
                  '1 16 0 0 0 1 0 0 0 1 0 0 0 1 4-4cyli.dat\n')
            write('parts/s/nested.dat', '1 16 0 0 0 1 0 0 0 1 0 0 0 1 stud.dat\n')
            write('parts/2.dat', '1 16 0 0 0 1 0 0 0 1 0 0 0 1 stud.dat\n')
            evidence = SourceExpectations(root).infer('1', 'Test')
            self.assertEqual(set(evidence), {'side_stud'})
            self.assertEqual(evidence['side_stud']['path'],
                             ['parts/1.dat', 'parts/s/nested.dat', 'p/stud.dat'])

    def test_description_is_narrow(self):
        with TemporaryDirectory() as d:
            rules = SourceExpectations(Path(d))
            self.assertEqual(set(rules.infer('1', 'Plate  1 x  2')),
                             {'top_stud', 'underside_stud_socket'})
            self.assertEqual(rules.infer('1', 'Plate  1 x  2 with Clip'), {})
            self.assertEqual(rules.infer('1', 'Hinge  1 x  2 Base')['hinge_pivot']['kind'],
                             'part_description')
            self.assertEqual(rules.infer('1', 'Hinge Plate  1 x  2 Click'), {})
