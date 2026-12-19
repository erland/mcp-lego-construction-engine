"""Rebrickable adapter: bounded API, exact source evidence, no live key required."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from lego_engine.set_inventory import (SetInventoryError, analyze_set_coverage,
                                       fetch_set_inventory, normalize_set_number)


def row(part, qty=1, spare=False, ldraw=()):
    return {'part': {'part_num': part, 'name': f'Part {part}', 'part_cat_id': 3,
                     'external_ids': {'LDraw': list(ldraw)}},
            'quantity': qty, 'is_spare': spare}


def page(rows, count=None, next_url=None):
    return {'count': len(rows) if count is None else count, 'next': next_url, 'results': rows}


def transport(*pages):
    responses = iter(pages)
    return httpx.MockTransport(lambda request: httpx.Response(200, json=next(responses)))


class SetInventoryTest(unittest.TestCase):
    def test_set_number_normalization_and_invalid_input(self):
        self.assertEqual(normalize_set_number(' 60383 '), '60383-1')
        self.assertEqual(normalize_set_number('60383-2'), '60383-2')
        for bad in ('', '../sets', '60383-0', '60383?key=x', '60383/parts', '６０３８３'):
            with self.subTest(bad=bad), self.assertRaises(SetInventoryError):
                normalize_set_number(bad)

    def test_pages_credentials_minifigs_and_spares(self):
        requests = []
        def handle(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json=page([
                    row('foo', 2, ldraw=['3023.dat']), row('foo', 1, spare=True)],
                    count=4, next_url='https://invalid.example/steal'))
            return httpx.Response(200, json=page([
                row('foo', 3, ldraw=['3023b']), row('bar', 4)], count=4))
        with patch('lego_engine.set_inventory.sleep') as wait:
            result = fetch_set_inventory('60383', api_key='test-secret',
                                         transport=httpx.MockTransport(handle))
        self.assertEqual(result['set_number'], '60383-1')
        self.assertEqual(result['rows'], [{'source': 'rebrickable', 'id': 'bar', 'quantity': 4},
                                          {'source': 'rebrickable', 'id': 'foo', 'quantity': 5}])
        self.assertEqual(result['excluded_spare_quantity'], 1)
        self.assertEqual(result['source_rows'], 4)
        self.assertEqual(result['part_metadata']['foo']['ldraw_ids'], ['3023', '3023b'])
        wait.assert_called_once_with(1)
        for i, request in enumerate(requests, 1):
            self.assertEqual(request.url.host, 'rebrickable.com')
            self.assertEqual(request.url.path, '/api/v3/lego/sets/60383-1/parts/')
            self.assertEqual(request.url.params['page'], str(i))
            self.assertEqual(request.url.params['inc_minifig_parts'], '1')
            self.assertEqual(request.url.params['inc_part_details'], '1')
            self.assertEqual(request.headers['Authorization'], 'key test-secret')
            self.assertNotIn('test-secret', str(request.url))
        self.assertNotIn('test-secret', str(result))
        result = fetch_set_inventory('60383', api_key='test', include_spares=True,
                                     transport=transport(page([row('foo', 1, spare=True)])))
        self.assertEqual(result['rows'][0]['quantity'], 1)
        self.assertEqual(result['excluded_spare_quantity'], 0)

    def test_missing_key_and_http_errors_are_safe(self):
        with patch.dict(os.environ, {'REBRICKABLE_API_KEY': ''}):
            with self.assertRaisesRegex(SetInventoryError, 'Configure REBRICKABLE_API_KEY'):
                fetch_set_inventory('60383', transport=transport())
        for status in (301, 401, 403, 404, 429, 500):
            def handle(request):
                return httpx.Response(status, text='test-secret',
                                      headers={'Location': 'https://other.invalid/'})
            with self.subTest(status=status), self.assertRaises(SetInventoryError) as err:
                fetch_set_inventory('60383', api_key='test-secret', transport=httpx.MockTransport(handle))
            self.assertNotIn('test-secret', str(err.exception))

    def test_incomplete_or_invalid_pages_never_return_partial_inventory(self):
        cases = [
            [page([row('x')], count=2)],
            [page([], count=2, next_url='next')],
            [page([row('x')], count=1, next_url='next')],
            [page([row('x')], count=20001)],
            [page([row('x', 0)])],
            [page([row('x', ldraw=[3])])],
            [page([row('x')], count=2, next_url='next'), page([row('y')], count=3)],
        ]
        for pages in cases:
            with self.subTest(pages=pages), patch('lego_engine.set_inventory.sleep'):
                with self.assertRaises(SetInventoryError):
                    fetch_set_inventory('60383', api_key='test', transport=transport(*pages))

    def test_non_json_and_response_limit(self):
        for body in (b'not-json', b' ' * 65):
            with patch('lego_engine.set_inventory.MAX_BODY', 64):
                with self.assertRaises(SetInventoryError):
                    fetch_set_inventory('60383', api_key='test', transport=httpx.MockTransport(
                        lambda request: httpx.Response(200, content=body)))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class SetCoverageTest(unittest.TestCase):
    def test_set_coverage_uses_exact_mapping_and_reports_ambiguity(self):
        from lego_engine.mechanics import Mechanics
        with TemporaryDirectory() as cache:
            mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(cache))
            has_3004_keyword = bool(mechanics.external_ids.get(('rebrickable', '3004')))
            report = analyze_set_coverage(mechanics, '60383', api_key='test',
                transport=transport(page([
                    row('external-alias', 4, ldraw=['3023', '3023b']),
                    row('external-conflict', 2, ldraw=['3004', '3023b']),
                    row('external-missing', 3, ldraw=['no-such-part']),
                    row('external-unmapped', 5),
                    row('3004', 1),  # same numeric spelling is not itself a mapping
                    row('64567', 1, ldraw=['3004']),  # conflicts with local Rebrickable keyword
                    row('external-one-missing', 1, ldraw=['3004', 'no-such-part']),
                    row('external-unsupported', 1, ldraw=['86210']),
                    row('external-spare', 3, spare=True, ldraw=['3004']),
                ])))
        self.assertEqual(report['scope'], 'set_inventory')
        self.assertEqual(report['set_inventory']['excluded_spare_quantity'], 3)
        self.assertEqual(report['summary']['quantity'], 18)
        parts = {p['inputs'][0]['id']: p for p in report['parts']}
        self.assertEqual(parts['external-alias']['part_id'], '3023b')
        self.assertEqual(parts['external-alias']['status'], 'connections_detected')
        self.assertEqual(parts['external-alias']['inputs'][0]['rebrickable_metadata']['ldraw_ids'],
                         ['3023', '3023b'])
        self.assertEqual(parts['external-conflict']['status'], 'ambiguous_identity')
        self.assertEqual(parts['external-missing']['status'], 'missing_ldraw_reference')
        self.assertEqual(parts['external-unmapped']['status'], 'unknown_identity')
        self.assertEqual(parts['64567']['status'], 'ambiguous_identity')
        if not has_3004_keyword:
            self.assertEqual(parts['3004']['status'], 'unknown_identity')
        self.assertEqual(parts['external-one-missing']['status'], 'ambiguous_identity')
        self.assertNotEqual(parts['external-unsupported']['category'], 'Unknown')
