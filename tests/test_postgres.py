"""Integration with an actual isolated PostgreSQL database (CI service)."""
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from lego_engine.engine import Engine, PlacementFilter
from lego_engine.model_frame import ModelFrame
from lego_engine.part_transform import PartReplacement, PartTransform
from lego_engine.mechanics import Mechanics
from lego_engine.postgres import PostgresModels


class ConfigurationTest(unittest.TestCase):
    def test_explicit_config_required(self):
        self.assertIsNone(PostgresModels.from_env({}))
        with self.assertRaisesRegex(ValueError, 'Missing PostgreSQL settings'):
            PostgresModels.from_env({'PGHOST': 'host'})

    def test_production_commands_require_database(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
        for args in (['-m', 'lego_engine.migrate'],
                     ['-m', 'lego_engine.mcp_server', '--ldraw', 'unused', '--require-postgres']):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, *args], env=env, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('PostgreSQL configuration is required', result.stderr)



@unittest.skipUnless(os.environ.get('LEGO_TEST_POSTGRES') == '1', 'Requires isolated PostgreSQL test database')
class PostgresTest(unittest.TestCase):
    def test_revision_history_migration_cas_and_delete(self):
        # Isolate a v3-to-v4 migration from every other CI test using a schema.
        from psycopg import sql
        db = PostgresModels.from_env()
        schema = 'history_' + uuid4().hex
        with db.connect() as conn:
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            settings = {**db._settings, 'options': f'-c search_path={schema}'}
            legacy = PostgresModels(settings)
            snapshot = {'pieces':[], 'name':'Before'}
            model_id = uuid4().hex
            with legacy.connect() as conn:
                conn.execute("DROP TRIGGER lego_record_model_revision ON lego_models")
                conn.execute("DROP FUNCTION lego_record_model_revision()")
                conn.execute("DROP TABLE lego_model_revisions")
                conn.execute("DELETE FROM lego_schema_migrations WHERE version=4")
                conn.execute("INSERT INTO lego_models (model_id,owner,revision,snapshot) VALUES (%s,%s,7,%s)",
                             (model_id,'alice',legacy._json(snapshot)))
            migrated = PostgresModels(settings)
            self.assertEqual(migrated.load_revision(model_id,'alice',7)[0],snapshot)
            self.assertIsNone(migrated.load_revision(model_id,'alice',6))
            self.assertTrue(migrated.list_revisions(model_id,'alice',10)[0]['backfilled'])
            # New saves by an already running v3 worker are captured atomically.
            legacy.save(model_id,'alice',7,{**snapshot,'name':'After'})
            with self.assertRaisesRegex(ValueError,'Stale revision'):
                legacy.save(model_id,'alice',7,{**snapshot,'name':'Lost race'})
            self.assertEqual(migrated.load_revision(model_id,'alice',8)[0]['name'],'After')
            self.assertIsNone(migrated.load_revision(model_id,'alice',9))
            rows = migrated.list_revisions(model_id,'alice',10)
            self.assertEqual([r['revision'] for r in rows],[8,7])
            self.assertEqual([r['current'] for r in rows],[True,False])
            self.assertFalse(rows[0]['backfilled'])
            self.assertEqual(migrated.list_revisions(model_id,'alice',1,before_revision=8),rows[1:])
            self.assertIsNone(migrated.load_revision(model_id,'bob',8))
            with self.assertRaisesRegex(ValueError,'Unknown model'):
                migrated.list_revisions(model_id,'bob',10)
            with self.assertRaisesRegex(ValueError,'Unknown model'):
                migrated.list_revisions(model_id,'bob',10,before_revision=0)
            self.assertEqual(PostgresModels(settings).list_revisions(model_id,'alice',10),rows)
            # Direct transaction rollback must roll back history together with latest row.
            with self.assertRaises(RuntimeError):
                with migrated.connect() as conn:
                    conn.execute("UPDATE lego_models SET revision=9 WHERE model_id=%s",(model_id,))
                    raise RuntimeError('abort')
            self.assertIsNone(migrated.load_revision(model_id,'alice',9))
            self.assertEqual(migrated.load(model_id,'alice')[0],8)
            migrated.delete(model_id,'alice',8)
            self.assertIsNone(migrated.load_revision(model_id,'alice',7))
            with migrated.connect() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM lego_model_revisions").fetchone()[0],0)
            new = uuid4().hex
            migrated.create(new,None,snapshot)
            self.assertEqual(migrated.load_revision(new,None,0)[0],snapshot)
            self.assertIsNone(migrated.load_revision(new,'alice',0))
        finally:
            with db.connect() as conn:
                conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))

    def test_restore_and_copy_historical_revision_survive_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e = restart()
            mid = e.create_model(inventory={'3020':1,'3024':1},name='Initial',owner=owner)['model_id']
            e.seed_part(mid,0,'3020',owner=owner)
            before = e.inspect_model(mid,owner=owner)
            candidate = e.find_placements(mid,1,'3024',owner=owner)['candidates'][0]
            e.add_part(mid,1,candidate['placement_id'],owner=owner)
            e.rename_model(mid,2,'Later',owner=owner)
            later = e.inspect_model(mid,owner=owner)
            clone = e.copy_revision(mid,1,owner=owner)['model_id']
            self.assertEqual(e.inspect_model(mid,owner=owner),later)
            with self.assertRaisesRegex(ValueError,'Unknown model'):
                e.copy_revision(mid,1,owner='other')
            with self.assertRaisesRegex(ValueError,'Stale revision'):
                e.restore_revision(mid,2,1,owner=owner)
            self.assertEqual(e.restore_revision(mid,3,1,owner=owner),
                             {'revision':4,'restored_from_revision':1})
            e = restart()
            self.assertEqual(e.inspect_model(mid,owner=owner),{**before,'revision':4})
            self.assertEqual(e.inspect_model(mid,owner=owner,historical_revision=3),later)
            self.assertEqual(e.inspect_model(mid,owner=owner,historical_revision=1),before)
            self.assertEqual([r['revision'] for r in e.list_model_revisions(mid,owner=owner)], [4,3,2,1,0])
            self.assertEqual([r['revision'] for r in e.list_model_revisions(clone,owner=owner)],[0])
            copy = e.inspect_model(clone,owner=owner)
            self.assertEqual(copy['name'],'Initial (kopia rev 1)')
            self.assertEqual(copy['inventory'],before['inventory'])
            self.assertNotEqual(copy['pieces'][0]['instance_id'],before['pieces'][0]['instance_id'])
            e.delete_model(mid,4,owner=owner)
            self.assertEqual(e.inspect_model(clone,owner=owner),copy)
            e.delete_model(clone,0,owner=owner)

    def test_a_thumbnail_is_kept_for_the_owners_current_revision_only(self):
        db, owner, model_id = PostgresModels.from_env(), uuid4().hex, uuid4().hex
        db.create(model_id, owner, {'pieces': [], 'name': 'Picture'})
        try:
            self.assertIsNone(db.load_thumbnail(model_id, owner, 0, 1))
            db.save_thumbnail(model_id, 'other', 0, 1, b'stolen')
            self.assertIsNone(db.load_thumbnail(model_id, owner, 0, 1))
            db.save_thumbnail(model_id, owner, 0, 1, b'first')
            self.assertEqual(bytes(db.load_thumbnail(model_id, owner, 0, 1)[0]), b'first')
            self.assertIsNone(db.load_thumbnail(model_id, 'other', 0, 1))
            self.assertIsNone(db.load_thumbnail(model_id, owner, 0, 2))
            db.save(model_id, owner, 0, {'pieces': [], 'name': 'Picture'})
            self.assertIsNone(db.load_thumbnail(model_id, owner, 0, 1))
            db.save_thumbnail(model_id, owner, 0, 1, b'late')  # Drawn before the change.
            self.assertIsNone(db.load_thumbnail(model_id, owner, 1, 1))
            db.save_thumbnail(model_id, owner, 1, 1, None, 'too much')
            self.assertEqual(tuple(db.load_thumbnail(model_id, owner, 1, 1)), (None, 'too much'))
        finally:
            db.delete(model_id, owner, 1)
        with db.connect() as conn:
            self.assertIsNone(conn.execute('SELECT 1 FROM lego_thumbnails WHERE model_id=%s', (model_id,)).fetchone())

    def test_construction_space_survives_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e=restart()
            m=e.create_model(inventory={'3020':1,'3024':1},owner=owner)['model_id']
            e.seed_part(m,0,'3020',owner=owner)
            e.set_model_frame(m,1,ModelFrame('-z','-y','+x'),owner=owner)
            space={'reserved':[{'name':'protected','bounds_frame_ldu':[[0,4,-20],[20,24,0]]}]}
            self.assertTrue(e.set_construction_space(m,2,space,owner=owner)['applied'])
            e=restart()
            self.assertEqual(e.inspect_model(m,owner=owner)['construction_space']['reserved'],space['reserved'])
            blocked=e.build_step(m,3,[{'ref':'bad','part_id':'3024','position_ldu':[10,-8,10]}],
                                 dry_run=False,owner=owner)
            self.assertEqual(blocked['diagnostic']['reason'],'reserved_volume_overlap')
            self.assertEqual(len(restart().inspect_model(m,owner=owner)['pieces']),1)
            self.assertTrue(e.set_construction_space(m,3,None,owner=owner)['applied'])
            self.assertNotIn('construction_space',restart().inspect_model(m,owner=owner))
            e.delete_model(m,4,owner=owner)

    def test_build_step_survives_restart_and_group_undo(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e = restart()
            m = e.create_model(inventory={'3020':1,'3024':1},owner=owner)['model_id']
            parts=[{'ref':'base','part_id':'3020','position_ldu':[0,0,0]},
                   {'ref':'top','part_id':'3024','position_ldu':[10,-8,10],'anchor_ref':'base'}]
            result=e.build_step(m,0,parts,dry_run=False,owner=owner)
            self.assertTrue(result['applied'],result)
            mpd=e.export_model(m,1,owner=owner)
            e=restart()
            self.assertEqual(e.export_model(m,1,owner=owner),mpd)
            self.assertEqual(e.undo(m,1,owner=owner)['undone'],'build_step')
            self.assertEqual(e.inspect_model(m,owner=owner)['pieces'],[])
            e.delete_model(m,2,owner=owner)

    def test_nested_submodel_hierarchy_survives_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e = restart()
            root = e.create_model(inventory={'3031':1,'3023':1,'3024':1},owner=owner)['model_id']
            anchor = e.seed_part(root,0,'3031',owner=owner)['instance_id']
            outer = e.create_submodel(root,1,'Outer',owner=owner)['model_id']
            seed = e.seed_part(outer,0,'3023',owner=owner)['instance_id']
            inner = e.create_submodel(outer,1,'Inner',owner=owner)['model_id']
            sub = e.seed_part(inner,0,'3024',owner=owner)['instance_id']
            chosen = e.find_submodel_placements(outer,1,inner,1,seed,source_anchor_id=sub,limit=1,owner=owner)
            e.add_submodel(outer,1,chosen['candidates'][0]['placement_id'],owner=owner)
            chosen = e.find_submodel_placements(root,1,outer,2,anchor,source_anchor_id=seed,limit=1,owner=owner)
            mounted = e.add_submodel(root,1,chosen['candidates'][0]['placement_id'],owner=owner)
            before = e.export_model(root,2,owner=owner)
            e = restart()
            roles = {r['model_id']:r for r in e.list_portal_models(owner=owner)}
            self.assertIsNone(roles[root]['draft_origin'])
            self.assertFalse(roles[root]['mounted_source'])
            self.assertEqual(roles[outer]['draft_origin'],{'parent_model_id':root,'parent_revision':1})
            self.assertTrue(roles[outer]['mounted_source'])
            self.assertTrue(roles[inner]['mounted_source'])
            self.assertEqual(e.list_portal_models(owner='other-'+owner),[])
            # The portal searches names and ids and knows when a model changed.
            self.assertIsNotNone(roles[root]['updated_at'])
            self.assertEqual([r['model_id'] for r in e.list_portal_models(owner=owner,query='inne')],[inner])
            self.assertEqual([r['model_id'] for r in e.list_portal_models(owner=owner,query=root[:10].upper())],[root])
            self.assertEqual(e.list_portal_models(owner=owner,query='%'),[])
            # A source without draft provenance is still recognizable through mounted metadata.
            legacy = e.storage.load(outer,owner)[1]
            legacy.pop('draft_origin')
            e.storage.save(outer,owner,2,legacy)
            roles = {r['model_id']:r for r in e.list_portal_models(owner=owner)}
            self.assertIsNone(roles[outer]['draft_origin'])
            self.assertTrue(roles[outer]['mounted_source'])
            e.delete_model(outer,3,owner=owner)
            e.delete_model(inner,1,owner=owner)
            e = restart()
            self.assertEqual(e.export_model(root,2,owner=owner),before)
            view = e.mounted_submodel_view(root,mounted['submodel_id'],owner=owner,expected_revision=2)
            self.assertEqual(len(view['pieces']),2)
            self.assertEqual(len(view['submodels']),1)
            a,b = before['submodels']
            self.assertEqual(b['parent_submodel_id'],a['submodel_id'])
            self.assertTrue(e.detach_submodel(root,2,mounted['submodel_id'],owner=owner)['applied'])
            e = restart()
            e.undo(root,3,owner=owner)
            self.assertEqual(e.export_model(root,4,owner=owner),{**before,'revision':4})
            e.delete_model(root,4,owner=owner)

    def test_submodel_edits_survive_restart_and_undo(self):
        from lego_engine.part_transform import SubmodelTransform
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e=restart()
            model=e.create_model(inventory={'3031':1,'3023':1,'3024':1},owner=owner)['model_id']
            anchor=e.seed_part(model,0,'3031',owner=owner)['instance_id']
            child=e.create_submodel(model,1,'Modul',owner=owner)['model_id']
            seed=e.seed_part(child,0,'3023',owner=owner)['instance_id']
            option=e.find_placements(child,1,'3024',anchor_id=seed,owner=owner)['candidates'][0]
            e.add_part(child,1,option['placement_id'],owner=owner)
            option=e.find_submodel_placements(model,1,child,2,anchor,source_anchor_id=seed,
                placement_filter=PlacementFilter(position_ldu=(0,-8,-10),quarter_turns=[0]),owner=owner)['candidates'][0]
            group=e.add_submodel(model,1,option['placement_id'],owner=owner)['submodel_id']
            e.set_model_frame(model,2,ModelFrame('-z','-y','+x'),owner=owner)
            before=e.inspect_model(model,owner=owner)
            self.assertTrue(e.transform_submodel(model,3,group,SubmodelTransform(rotate_y_deg=180),owner=owner)['applied'])
            e=restart()
            self.assertEqual(e.undo(model,4,owner=owner)['undone'],'submodel_transform')
            self.assertEqual(e.inspect_model(model,owner=owner),{**before,'revision':5})
            self.assertTrue(e.detach_submodel(model,5,group,owner=owner)['applied'])
            e=restart()
            self.assertNotIn('submodels',e.inspect_model(model,owner=owner))
            self.assertEqual(e.undo(model,6,owner=owner)['undone'],'submodel_detach')
            self.assertEqual(e.inspect_model(model,owner=owner),{**before,'revision':7})
            e.delete_model(model,7,owner=owner)
            e.delete_model(child,2,owner=owner)

    def test_submodel_attachment_survives_restart_and_source_deletion(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache)),storage=PostgresModels.from_env())
            e=restart()
            model=e.create_model(inventory={'3031':1,'3023':1,'3024':1},owner=owner)['model_id']
            anchor=e.seed_part(model,0,'3031',owner=owner)['instance_id']
            child=e.create_submodel(model,1,'Modul',owner=owner)['model_id']
            seed=e.seed_part(child,0,'3023',owner=owner)['instance_id']
            option=e.find_placements(child,1,'3024',anchor_id=seed,owner=owner)['candidates'][0]
            e.add_part(child,1,option['placement_id'],owner=owner)
            option=e.find_submodel_placements(model,1,child,2,anchor,source_anchor_id=seed,limit=1,owner=owner)['candidates'][0]
            group=e.add_submodel(model,1,option['placement_id'],owner=owner)
            expected=e.export_model(model,2,owner=owner)
            e.delete_model(child,2,owner=owner)
            second=restart()
            self.assertEqual(second.export_model(model,2,owner=owner),expected)
            self.assertEqual(second.undo(model,2,owner=owner)['instance_ids'],group['instance_ids'])
            self.assertEqual(len(restart().inspect_model(model,owner=owner)['pieces']),1)
            second.delete_model(model,3,owner=owner)

    def test_mold_inventory_survives_restart_without_catalog(self):
        from lego_engine.rebrickable_catalog import import_catalog
        from test_set_inventory import FixtureMixin
        owner = uuid4().hex
        with TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = FixtureMixin()
            fixture.root = root
            fixture.write_fixture(parts=[
                ('67688','Plate Special 2 x 2 with Wheel Holder with Widened Center Pin',1,'Plastic'),
                ('4488','Plate Special 2 x 2 with Wheel Holder',1,'Plastic')
            ], inventory_parts=[(2,'67688',1,1,'False')], inventory_minifigs=[], inventory_sets=[],
                elements=[], part_relationships=[('M','67688','4488')])
            database = root/'catalog.sqlite3'
            import_catalog(root,database)
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']),root/'cache'),storage=PostgresModels.from_env())
            first = restart()
            part = 'rebrickable:67688'
            model = first.create_model(color_inventory=[{'part_id':part,'color':4,'quantity':1}],
                allow_mold_references=True,catalog_database=database,owner=owner)['model_id']
            first.seed_part(model,0,part,4,owner=owner)
            before = first.export_model(model,1,owner=owner)
            database.unlink()
            second = restart()
            self.assertEqual(second.export_model(model,1,owner=owner),before)
            self.assertEqual(second.inspect_model(model,owner=owner)['pieces'][0]['ldraw_id'],'4488')
            self.assertEqual(second.inspect_model(model,owner=owner)['inventory'][0]['remaining'],0)
            with self.assertRaisesRegex(ValueError,'Unknown model'):
                second.inspect_model(model,owner='other')
            second.delete_model(model,1,owner=owner)

    def test_color_inventory_survives_restart_and_legacy_snapshot(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)),
                              storage=PostgresModels.from_env())
            first = restart()
            stock = [{'part_id':'3020','color':7,'quantity':1},
                     {'part_id':'3023','color':4,'quantity':1},
                     {'part_id':'3023b','color':1,'quantity':1}]
            model = first.create_model(color_inventory=stock,owner=owner)['model_id']
            anchor = first.seed_part(model,0,'3020',7,owner=owner)['instance_id']
            candidate = first.find_placements(model,1,'3023',color=4,anchor_id=anchor,owner=owner)['candidates'][0]
            item = first.add_part(model,1,candidate['placement_id'],owner=owner)['instance_id']
            before = first.inspect_model(model,owner=owner)
            second = restart()
            self.assertEqual(second.inspect_model(model,owner=owner),before)
            exhausted = second.find_placements(model,2,'3023b',color=4,anchor_id=anchor,owner=owner)
            self.assertEqual(exhausted['diagnostic'],'insufficient_inventory')
            self.assertTrue(second.replace_parts(model,2,[PartReplacement(instance_id=item,color=1)],owner=owner)['applied'])
            third = restart()
            self.assertEqual(third.undo(model,3,owner=owner)['undone'],'replacement')
            self.assertEqual(restart().inspect_model(model,owner=owner),{**before,'revision':4})
            clone = third.duplicate_model(model,4,owner=owner)['model_id']
            self.assertEqual(restart().inspect_model(clone,owner=owner)['inventory'],before['inventory'])
            # Explicit old snapshot shape, without a color field.
            legacy = first.create_model(inventory={'3020':1},owner=owner)['model_id']
            revision, snapshot = first.storage.load(legacy,owner)
            self.assertNotIn('color_inventory',snapshot)
            self.assertEqual(revision,0)
            restart().seed_part(legacy,0,'3020',4,owner=owner)
            self.assertEqual(restart().inspect_model(legacy,owner=owner)['inventory'],
                             [{'part_id':'3020','total':1,'used':1,'remaining':0}])

    def test_frame_survives_restart_and_duplicate(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)),
                              storage=PostgresModels.from_env())
            first = restart()
            model = first.create_model(owner=owner)['model_id']
            frame = ModelFrame('+x','-y','+z',(20,0,-20))
            first.set_model_frame(model, 0, frame, owner=owner)
            second = restart()
            self.assertEqual(second.inspect_model(model, owner=owner)['reference_frame'], frame.data())
            clone = second.duplicate_model(model, 1, owner=owner)['model_id']
            self.assertEqual(restart().inspect_model(clone, owner=owner)['reference_frame'], frame.data())
            with self.assertRaisesRegex(ValueError, 'Unknown model'):
                second.set_model_frame(model, 1, frame, owner='other')

    def test_transform_undo_survives_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)), storage=PostgresModels.from_env())
            first = restart()
            model = first.create_model(inventory={'3020':1,'3024':1},owner=owner)['model_id']
            base = first.seed_part(model,0,'3020',owner=owner)['instance_id']
            opt = first.find_placements(model,1,'3024',anchor_id=base,owner=owner)['candidates'][0]
            item = first.add_part(model,1,opt['placement_id'],owner=owner)['instance_id']
            first.set_model_frame(model,2,ModelFrame('-z','-y','+x'),owner=owner)
            before = first.inspect_model(model,include_geometry=True,owner=owner)
            changes = [PartTransform(instance_id=item,rotate_y_deg=90)]
            self.assertTrue(first.transform_parts(model,3,changes,owner=owner)['applied'])
            second = restart()
            self.assertEqual(second.inspect_model(model,owner=owner)['revision'],4)
            with self.assertRaisesRegex(ValueError,'Stale revision'):
                second.transform_parts(model,3,changes,owner=owner)
            with self.assertRaisesRegex(ValueError,'Unknown model'):
                second.undo(model,4,owner='other')
            copied = second.duplicate_model(model,4,owner=owner)['model_id']
            result = restart().undo(copied,0,owner=owner)
            self.assertNotIn('undone',result) # copy does not inherit undo history
            result = second.undo(model,4,owner=owner)
            self.assertEqual(result['undone'],'transform')
            self.assertEqual(result['instance_ids'],[item])
            self.assertEqual(restart().inspect_model(model,include_geometry=True,owner=owner),{**before,'revision':5})

    def test_pivot_rotation_survives_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)),
                              storage=PostgresModels.from_env())
            first = restart()
            model = first.create_model(inventory={'4070':1,'3069b':1},owner=owner)['model_id']
            anchor = first.seed_part(model,0,'4070',owner=owner)['instance_id']
            opts = first.find_placements(model,1,'3069b',anchor_id=anchor,side_studs_only=True,
                placement_filter=PlacementFilter(position_ldu=(0,0,-14),rotation_ldraw=(0,0,-1,-1,0,0,0,1,0)),
                owner=owner)['candidates']
            item = first.add_part(model,1,opts[0]['placement_id'],owner=owner)['instance_id']
            first.set_model_frame(model,2,ModelFrame('-z','-y','+x'),owner=owner)
            before = first.inspect_model(model,include_geometry=True,owner=owner)
            result = first.transform_parts(model,3,[PartTransform(instance_id=item,rotate_z_deg=90,
                                           pivot_local_ldu=(-10,8,0))],owner=owner)
            self.assertTrue(result['applied'],result)
            second = restart()
            self.assertEqual(second.inspect_model(model,owner=owner)['pieces'][1]['position_ldu'],(10,10,-14))
            self.assertEqual(second.undo(model,4,owner=owner)['instance_ids'],[item])
            self.assertEqual(restart().inspect_model(model,include_geometry=True,owner=owner),{**before,'revision':5})

    def test_replacement_undo_survives_restart(self):
        owner = uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)),
                              storage=PostgresModels.from_env())
            first = restart()
            model = first.create_model(inventory={'3020':1,'3023':1,'3710':1},owner=owner)['model_id']
            base = first.seed_part(model,0,'3020',owner=owner)['instance_id']
            options = first.find_placements(model,1,'3023',anchor_id=base,owner=owner)['candidates']
            item = first.add_part(model,1,options[0]['placement_id'],owner=owner)['instance_id']
            before = first.inspect_model(model,include_geometry=True,owner=owner)
            changes = [PartReplacement(instance_id=item,part_id='3710',color=4)]
            result = first.replace_parts(model,2,changes,owner=owner)
            self.assertTrue(result['applied'],result)
            second = restart()
            state = second.inspect_model(model,owner=owner)
            self.assertEqual(state['revision'],3)
            self.assertEqual(state['pieces'][1]['part_id'],'3710')
            self.assertEqual(state['pieces'][1]['color'],4)
            self.assertEqual(second.undo(model,3,owner=owner)['undone'],'replacement')
            self.assertEqual(restart().inspect_model(model,include_geometry=True,owner=owner),{**before,'revision':4})

    def test_model_restart_and_revision(self):
        owner, other = uuid4().hex, uuid4().hex
        with TemporaryDirectory() as cache:
            def restart():
                return Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache)),
                              storage=PostgresModels.from_env())

            first = restart()
            ref = first.create_model(['3020', '3024'], inventory={'3020': 1, '3024': 3}, owner=owner)
            model = ref['model_id']
            seed = first.seed_part(model, 0, '3020', 7, owner=owner)
            anchor = seed['instance_id']
            pairs = first.find_symmetric_placements(model, 1, '3024', anchor, color=4, owner=owner)
            self.assertTrue(pairs['candidates'])
            pair = first.add_placement_pair(model, 1, pairs['candidates'][0]['pair_id'], owner=owner)
            self.assertEqual(pair['revision'], 2)
            before = first.inspect_model(model, include_geometry=True, owner=owner)
            mpd = first.export_model(model, 2, owner=owner)
            pending = first.find_placements(model, 2, '3024', anchor_id=anchor, owner=owner)
            self.assertTrue(pending['candidates'])
            placement = pending['candidates'][0]['placement_id']

            # New store/connection and empty process-local cache.
            second = restart()
            self.assertEqual(second.list_models(owner=owner),
                             [{'model_id': model, 'revision': 2, 'piece_count': 3}])
            self.assertEqual(second.list_models(owner=other), [])
            self.assertEqual(second.list_models(owner=None), [])
            with self.assertRaisesRegex(ValueError, 'Unknown model'):
                second.inspect_model(model, owner=other)
            self.assertEqual(second.inspect_model(model, include_geometry=True, owner=owner), before)
            self.assertEqual(second.export_model(model, 2, owner=owner), mpd)
            with self.assertRaisesRegex(ValueError, 'Unknown placement'):
                second.add_part(model, 2, placement, owner=owner)

            undo = second.undo(model, 2, owner=owner)
            self.assertEqual(undo['revision'], 3)
            with self.assertRaisesRegex(ValueError, 'Stale revision'):
                first.add_part(model, 2, placement, owner=owner)
            # Even a concurrent writer that loaded the old snapshot cannot overwrite the revision.
            with self.assertRaisesRegex(ValueError, 'Stale revision'):
                first.storage.save(model, owner, 2, {})
            third = restart()
            remaining = {row['part_id']: row['remaining']
                         for row in third.inspect_model(model, owner=owner)['inventory']}
            self.assertEqual(remaining, {'3020': 0, '3024': 2})
            choices = third.find_placements(model, 3, '3024', anchor_id=anchor, owner=owner)
            self.assertTrue(choices['candidates'])
            added = third.add_part(model, 3, choices['candidates'][0]['placement_id'], owner=owner)
            self.assertEqual(added['revision'], 4)
            self.assertEqual(restart().export_model(model, 4, owner=owner),
                             third.export_model(model, 4, owner=owner))

