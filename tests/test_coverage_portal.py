"""Portal Coverage job bounds, ownership, real set worker and exports."""
import csv
import io
import json
import os
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from lego_engine.coverage_portal import CoverageJobs, parse_job, run_job, csv_export, filter_parts
from lego_engine.coverage_views import render_result
from test_set_inventory import FixtureMixin


class CoveragePortalTest(unittest.TestCase):
    def test_validate_inventory_and_set(self):
        self.assertEqual(parse_job({'scope':['set'], 'set_number':['60383']})['set_number'], '60383-1')
        for form in ({'scope':['invalid']}, {'scope':['set'],'set_number':['../x']},
                     {'scope':['inventory'],'inventory':['[]']},
                     {'scope':['inventory'],'inventory':['[{"source":"ldraw","id":"3023","quantity":1000001}]']},
                     {'scope':['catalog'],'expectations':['[]']}):
            with self.assertRaises(ValueError):
                parse_job(form)

    def test_job_limit_owner_and_expiry(self):
        jobs = CoverageJobs('/unused', '/unused')
        started, release = Event(), Event()
        def fake(*args):
            started.set()
            release.wait(5)
            return b'{}'
        with patch('lego_engine.coverage_portal.run_job', side_effect=fake):
            try:
                key = jobs.start('alice', {'scope':'catalog'})
                self.assertTrue(started.wait(5))
                self.assertIsNone(jobs.start('bob', {'scope':'catalog'}))
                self.assertIsNone(jobs.get('bob', key))
                self.assertEqual(jobs.latest('bob'), [])
                self.assertEqual(jobs.get('alice', key).state, 'running')
            finally:
                release.set()
            deadline = monotonic()+5
            while jobs.get('alice', key).state == 'running' and monotonic() < deadline:
                sleep(.01)
            self.assertEqual(jobs.get('alice', key).state, 'complete')
            with patch('lego_engine.coverage_portal.REPORT_TTL_SECONDS', 0):
                self.assertIsNone(jobs.get('alice', key))

    def test_export_escape_and_filter(self):
        part = {'part_id':'x', 'description':'=FORMULA()', 'category':'<script>','quantity':3,
                'status':'unknown_identity','connections':[], 'missing_expected_connections':[],
                'inputs':[{'source':'ldraw','id':'<script>','quantity':3}],
                'expected_connections':['top_stud'], 'expectation_source':'LDraw',
                'automatic_expectations':{'top_stud':{'reference':'<script>'}},
                'mechanical_reference':{'method':'same_number_corroborated','ldraw_id':'x'}}
        report = {'scope':'inventory','summary':{'unique_parts':1,'quantity':3,
                    'unique_by_status':{'unknown_identity':1},'quantity_by_status':{'unknown_identity':3}},
                  'categories':{'<script>':{'unique_parts':1,'quantity':3,
                                              'quantity_by_status':{'unknown_identity':3}, 'unique_by_status':{'unknown_identity':1}}},
                  'formblocks_commit':'x','ldraw_latest_part_update':'x','element_mapping_version':'x',
                  'parts':[part]}
        self.assertEqual(filter_parts(report,'connections_detected'), [])
        self.assertEqual(filter_parts(report,category='LDraw: <script>'), [part])
        self.assertEqual(list(csv.reader(io.StringIO(csv_export([part]))))[1][1], "'=FORMULA()")
        html = render_result(report, 'abc')
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn('Automatisk LDraw-evidens', html)
        self.assertIn('Mekanisk referens', html)
        exported = next(csv.DictReader(io.StringIO(csv_export([part]))))
        self.assertEqual(exported['expected_connections'], 'top_stud')
        self.assertIn('top_stud', exported['automatic_expectations_json'])
        self.assertIn('same_number_corroborated', exported['mechanical_reference_json'])


    def test_support_focus_and_category_quantities(self):
        from lego_engine.coverage_support import support_summary
        def part(id, status, rows):
            return {'part_id':id,'category':'Brick','status':status,'connections':[],
                    'missing_expected_connections':[],'completeness':'not_verified',
                    'inputs': [dict(source='rebrickable',id=name,quantity=q,
                                    rebrickable_metadata={'name':name,'category_name':cat})
                               for name,q,cat in rows], 'quantity':sum(q for _,q,_ in rows)}
        parts = [part('likely-id','connections_detected',[('likely-source',9,'A')]),
                 part('partial-id','partial',[('partial-source',1,'A'),('other-source',4,'B')]),
                 part(None,'unknown_identity',[('unknown-source',2,'A')])]
        counts = dict(unique_parts=3, quantity=16,
                      unique_by_status={'connections_detected':1,'partial':1,'unknown_identity':1},
                      quantity_by_status={'connections_detected':9,'partial':5,'unknown_identity':2})
        report = dict(scope='inventory', summary=counts, categories={'Brick':counts}, parts=parts,
                      formblocks_commit='x',ldraw_latest_part_update='x',element_mapping_version='x')
        metrics = support_summary(counts)
        self.assertEqual(metrics['likely_supported_quantity_pct'],56.25)
        self.assertEqual(metrics['gap_quantity'],7)
        self.assertEqual(metrics['gap_unique_parts'],2)
        filtered = filter_parts(report, category='Rebrickable: A', support='gaps')
        self.assertEqual([p['quantity'] for p in filtered],[1,2])
        self.assertEqual([p['inputs'][0]['id'] for p in filtered],['partial-source','unknown-source'])
        html = render_result(report,'abc')
        self.assertIn('partial-source', html)
        self.assertNotIn('likely-source', html)
        self.assertIn('likely-source',render_result(report,'abc',support='all'))
        self.assertIn('likely-source',render_result(report,'abc',status='connections_detected'))
        self.assertIn('Sannolikt stöd', html)



@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class CoverageWorkerTest(FixtureMixin, unittest.TestCase):
    def test_real_set_worker(self):
        report = json.loads(run_job(Path(os.environ['LDRAW_ROOT']), self.database,
                                    {'scope':'set','set_number':'42-1','include_spares':False}))
        self.assertEqual(report['summary']['quantity'], 10)
        self.assertIn('rebrickable_categories', report)
        self.assertIn('Test parts', render_result(report, 'job'))

    def test_catalog_worker_with_small_ldraw_subset(self):
        source = Path(os.environ['LDRAW_ROOT']).resolve()
        root = self.root / 'ldraw'
        (root / 'parts').mkdir(parents=True)
        (root / 'LDConfig.ldr').symlink_to(source / 'LDConfig.ldr')
        (root / 'p').symlink_to(source / 'p', target_is_directory=True)
        (root / 'parts' / 's').symlink_to(source / 'parts' / 's', target_is_directory=True)
        for part in ('3004', '3023', '3023b', '86210'):
            (root / 'parts' / (part+'.dat')).symlink_to(source / 'parts' / (part+'.dat'))
        report = json.loads(run_job(root, self.database, {'scope':'catalog'}))
        self.assertEqual(report['scope'], 'canonical_ldraw_parts')
        self.assertEqual({p['part_id'] for p in report['parts']}, {'3004','3023b','86210'})
