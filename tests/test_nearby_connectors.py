"""Narrowing neighbors to nearby connectors must not change any contact result."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.connect import Pose

from lego_engine import mechanical_contacts
from lego_engine.engine import Engine
from lego_engine.mechanics import Mechanics


class NearbyConnectorTest(unittest.TestCase):
    def test_same_evidence_with_and_without_narrowing(self):
        with TemporaryDirectory() as cache:
            engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)))
            model = engine.create_model()['model_id']
            engine.seed_part(model, 0, '3811')  # A baseplate with 1024 studs.
            index = engine._model(model).index

            def check(pose):
                evidence, pairs = {}, set()
                result = engine.mechanics.check('3001', pose, index, evidence=evidence, matched_pairs=pairs)
                return result, evidence, pairs

            upright = (1, 0, 0, 0, 1, 0, 0, 0, 1)
            seated = 0
            for position in ((0, -24, 0), (280, -24, 300), (10, -24, 0), (0, -20, 0), (400, -24, 0)):
                pose = Pose.from_ldraw(position, upright)
                narrowed = check(pose)
                with patch.object(mechanical_contacts, 'MANY_CONNECTORS', 10**9):
                    self.assertEqual(narrowed, check(pose), position)
                seated += bool(narrowed[0][0])
            self.assertEqual(seated, 2)
