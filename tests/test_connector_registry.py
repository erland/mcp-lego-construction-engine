"""Every registered family reaches the engine through the shared hooks."""
import unittest

from lego_engine import connector_registry
from lego_engine.connector_profiles import PIVOT_PAIRS


class ConnectorRegistry(unittest.TestCase):
    def test_family_pairs_are_mating_kinds(self):
        for family in connector_registry.FAMILIES:
            for pair in family.pairs:
                self.assertIn(frozenset(pair), PIVOT_PAIRS)
            self.assertLessEqual(family.mounts, {kind for pair in family.pairs for kind in pair})
            self.assertEqual(bool(family.grips), bool(family.refinement))


if __name__ == '__main__':
    unittest.main()
