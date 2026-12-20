"""Model lifecycle guarantees independent of a running PostgreSQL server."""
import json
import unittest
from types import SimpleNamespace

from lego_engine.engine import Engine, Model, Piece
from lego_engine.model_frame import ModelFrame


class MemoryStorage:
    """JSON round-trip and compare-and-save, with optional uncertain commit."""
    def __init__(self):
        self.rows = {}
        self.fail_after_save = False

    def create(self, model_id, owner, snapshot):
        self.rows[(model_id, owner)] = (0, json.loads(json.dumps(snapshot)))

    def load(self, model_id, owner):
        row = self.rows.get((model_id, owner))
        return json.loads(json.dumps(row)) if row is not None else None

    def save(self, model_id, owner, revision, snapshot):
        if self.rows[(model_id, owner)][0] != revision:
            raise ValueError('Stale revision')
        self.rows[(model_id, owner)] = (revision + 1, json.loads(json.dumps(snapshot)))
        if self.fail_after_save:
            raise OSError('Commit outcome unknown')

    def delete(self, model_id, owner, revision):
        if self.rows[(model_id, owner)][0] != revision:
            raise ValueError('Stale revision')
        del self.rows[(model_id, owner)]


class ModelStateContractTest(unittest.TestCase):
    def setUp(self):
        self.mechanics = SimpleNamespace(
            capabilities=lambda part: ['stud'] if part in ('a', 'alias') else [],
            canonical_part_id=lambda part: 'a' if part == 'alias' else part,
            library=SimpleNamespace(colours=lambda: {4: 'red', 7: 'gray'}))
        self.storage = MemoryStorage()
        self.e = Engine(self.mechanics, self.storage)

    def test_owner_revision_reload_and_uncertain_commit(self):
        e = self.e
        model = e.create_model(name=' Initial ', owner='alice')['model_id']
        state = e._model(model, 0, owner='alice')
        state.candidates['a'] = object()
        state.pair_candidates['b'] = object()
        state.submodel_candidates['c'] = object()
        with self.assertRaisesRegex(ValueError, 'Unknown model'):
            e.rename_model(model, 0, 'intruder', owner='bob')
        self.assertEqual(e.rename_model(model, 0, 'Updated', owner='alice'), {'revision': 1})
        self.assertEqual((state.candidates, state.pair_candidates, state.submodel_candidates), ({}, {}, {}))
        other = Engine(self.mechanics, self.storage)
        other.rename_model(model, 1, 'External', owner='alice')
        with self.assertRaisesRegex(ValueError, 'Stale revision: current revision is 2'):
            e.rename_model(model, 1, 'Stale', owner='alice')
        self.assertEqual(e._model(model, 2, owner='alice').name, 'External')
        self.storage.fail_after_save = True
        with self.assertRaisesRegex(OSError, 'Commit outcome unknown'):
            e.rename_model(model, 2, 'Committed', owner='alice')
        self.assertNotIn(model, e.models)
        self.assertEqual(e._model(model, 3, owner='alice').name, 'Committed')

    def test_snapshot_clone_draft_and_noop_frame(self):
        e = self.e
        model = e.create_model(allowed_parts=['a', 'alias'], color_inventory=[
            {'part_id':'alias', 'color':4, 'quantity':2}], owner='alice', name='Root')['model_id']
        frame = ModelFrame('-z','-y','+x')
        e.set_model_frame(model, 0, frame, owner='alice')
        state = e._model(model, 1, owner='alice')
        state.candidates['saved'] = object()
        self.assertEqual(e.set_model_frame(model, 1, frame, owner='alice')['revision'], 1)
        self.assertIn('saved', state.candidates)
        rev, snapshot = self.storage.load(model, 'alice')
        self.assertEqual(rev, 1)
        self.assertEqual(set(snapshot), {'allowed','inventory','color_inventory','name','reference_frame','pieces','transform_undo'})
        self.assertEqual(snapshot['color_inventory'], [{'part_id':'a','color':4,'quantity':2}])
        clone = e.duplicate_model(model, 1, owner='alice')['model_id']
        child = e.create_submodel(model, 1, owner='alice')['model_id']
        copy = e._model(clone, 0, owner='alice')
        draft = e._model(child, 0, owner='alice')
        self.assertIsInstance(copy, Model)
        self.assertEqual(copy.reference_frame, frame)
        self.assertIsNone(draft.reference_frame)
        self.assertEqual(copy.color_inventory, state.color_inventory)
        self.assertEqual(draft.color_inventory, state.color_inventory)
        copy.color_inventory[('a',4)] = 0
        self.assertEqual(state.color_inventory[('a',4)], 2)
        e.delete_model(clone, 0, owner='alice')
        with self.assertRaisesRegex(ValueError, 'Unknown model'):
            e._model(clone, owner='alice')

    def test_stock_modes_and_validation_order(self):
        e = self.e
        with self.assertRaisesRegex(ValueError, 'Choose inventory'):
            e.create_model(inventory={}, color_inventory=[])
        with self.assertRaisesRegex(ValueError, 'Unsupported parts: missing'):
            e.create_model(allowed_parts=['missing'], name='x'*101)
        with self.assertRaisesRegex(ValueError, 'Duplicate canonical color inventory'):
            e.create_model(color_inventory=[{'part_id':p, 'color':4, 'quantity':1} for p in ('a','alias')])
        for options, mode, stock in [({}, 'unlimited', None), ({'inventory':{}}, 'part', []),
                                      ({'color_inventory':[]}, 'color', [])]:
            with self.subTest(mode=mode):
                m = e.create_model(**options)['model_id']
                details = e.model_details(m)
                self.assertEqual((details['inventory_mode'], details['inventory']), (mode, stock))


if __name__ == '__main__':
    unittest.main()
