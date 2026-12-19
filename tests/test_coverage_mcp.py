"""Read-only MCP paging, shared input validation and real offline set analysis."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from lego_engine.coverage_mcp import PAGE_BYTES, get_analysis, start_analysis
from lego_engine.coverage_portal import CoverageJobs, Job
from test_set_inventory import FIXTURE, FixtureMixin
from lego_engine.rebrickable_catalog import import_catalog


class CoverageMCPTest(unittest.TestCase):
    def test_validate_scope(self):
        jobs = CoverageJobs('/unused', '/unused')
        for args in [('inventory', None, [], False, None),
                     ('catalog', '42', None, False, None),
                     ('set', '42', [], False, None),
                     ('catalog', None, None, True, None),
                     ('catalog', None, None, False, {'3004': {'source': 'x'*70000}})]:
            with self.assertRaises(ValueError):
                start_analysis(jobs, 'alice', *args)

    def test_source_rows_and_byte_bound(self):
        counts = dict(unique_parts=1, quantity=60, unique_by_status={'partial':1},
                      quantity_by_status={'partial':60})
        report = dict(scope='inventory', formblocks_commit='a', ldraw_latest_part_update='b',
                      element_mapping_version='c', summary=counts, categories={'Brick':counts},
                      parts=[dict(part_id='3004', category='Brick', status='partial',
                                  connections=['stud'], missing_expected_connections=['bar'],
                                  completeness='not_verified', description='x'*3000,
                                  inputs=[dict(source='rebrickable', id=str(i), quantity=1, color=None,
                                               ldraw_candidates=['3004'], mechanical_reference={'method':'rebrickable_print_parent','ldraw_id':'3004'}, rebrickable_metadata={
                                                   'category_name':'A' if i < 30 else 'B'})
                                          for i in range(60)])])
        jobs = CoverageJobs('/unused', '/unused')
        jobs.jobs['key'] = Job('alice', 'inventory', 'test', 'complete', json.dumps(report).encode())
        def get(offset):
            return get_analysis(jobs,'alice','key','gaps','partial','Rebrickable: A',offset,50)
        offset, ids = 0, []
        while offset is not None:
            page = get(offset)
            self.assertEqual(page['total_rows'], 30)
            self.assertLessEqual(len(json.dumps(page, ensure_ascii=False).encode()), PAGE_BYTES)
            self.assertTrue(all(r['geometry_proxy'] and r['mechanical_reference']['method'] == 'rebrickable_print_parent' for r in page['rows']))
            ids.extend(r['id'] for r in page['rows'])
            offset = page['next_offset']
        self.assertEqual(ids, [str(i) for i in range(30)])
        self.assertEqual(get_analysis(jobs,'bob','key','summary',None,None,0,50), {'state':'not_found'})


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class CoverageMCPTransportTest(FixtureMixin, unittest.TestCase):
    def test_set_via_stdio(self):
        self.write_fixture(parts=FIXTURE['parts']+[('67688','Plate 2 x 2 Wheel Holder',1,'Plastic'),
                                                 ('4488','Plate 2 x 2 Wheel Holder',1,'Plastic')],
                           inventory_parts=FIXTURE['inventory_parts']+[(2,'67688',1,1,'False')],
                           part_relationships=FIXTURE['part_relationships']+[('M','67688','4488')])
        import_catalog(self.root,self.database)
        asyncio.run(self.exercise())

    async def exercise(self):
        params = StdioServerParameters(command=sys.executable,
            args=['-m','lego_engine.mcp_server','--ldraw',os.environ['LDRAW_ROOT'],'--cache',str(self.root/'cache')],
            env={'PYTHONPATH':os.environ['PYTHONPATH'], 'REBRICKABLE_CATALOG_PATH': str(self.database)})
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            async def call(name, **args):
                result = await session.call_tool(name,args)
                self.assertFalse(result.isError, result.content)
                return result.structuredContent
            started = await call('start_coverage_analysis', scope='set', set_number='42')
            key = started['analysis_id']
            for _ in range(300):
                report = await call('get_coverage_analysis', analysis_id=key)
                if report['state'] != 'running':
                    break
                await asyncio.sleep(.1)
            self.assertEqual(report['state'],'complete', report)
            self.assertEqual(report['summary']['quantity'], 11)
            self.assertIn('support',report['summary'])
            self.assertIn('expectation_rules_version', report['provenance'])
            self.assertTrue(report['gap_preview'])
            gaps = await call('get_coverage_analysis', analysis_id=key, view='gaps', limit=1)
            self.assertEqual(gaps['rows'][0]['id'], report['gap_preview'][0]['id'])
            self.assertTrue(all(r['support_status'] != 'likely_supported' for r in gaps['rows']))
            all_rows = await call('get_coverage_analysis', analysis_id=key, view='parts', limit=50)
            self.assertEqual(sum(r['quantity'] for r in all_rows['rows']),11)
            self.assertTrue(any(r.get('automatic_expectations') for r in all_rows['rows']))
            categories = await call('get_coverage_analysis', analysis_id=key, view='categories')
            self.assertIn('Rebrickable: Test parts', [r['category'] for r in categories['rows']])
            rows = await call('get_coverage_analysis', analysis_id=key, view='parts',
                              category='Rebrickable: Test parts', status='unknown_identity', limit=50)
            self.assertIn(('unknown', 1), [(r['id'], r['quantity']) for r in rows['rows']])
            self.assertIsNone(rows['next_offset'])
            approximations = await call('get_coverage_analysis', analysis_id=key, view='gaps',
                                        status='approximate_mold', support='approximate')
            self.assertEqual(len(approximations['rows']),1)
            row = approximations['rows'][0]
            self.assertEqual((row['id'],row['part_id'],row['support_status']),
                             ('67688','4488','approximate'))
            self.assertEqual(row['mechanical_reference']['relation'],'M')
            self.assertEqual((await call('list_models'))['result'], [])
