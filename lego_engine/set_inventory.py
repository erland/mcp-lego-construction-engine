"""Optional, bounded Rebrickable set inventory lookup for coverage diagnostics."""
from collections import defaultdict
import json
import os
from re import fullmatch
from time import sleep

import httpx

API = 'https://rebrickable.com/api/v3/lego/sets/'
PAGE_SIZE = 1000
MAX_PAGES = 20
MAX_BODY = 8 * 1024 * 1024


class SetInventoryError(ValueError):
    """Safe diagnostic; never includes credentials or upstream response bodies."""


def normalize_set_number(value):
    value = value.strip()
    if not fullmatch(r'[0-9]{1,10}(?:-[1-9][0-9]{0,2})?', value):
        raise SetInventoryError('Enter a numeric LEGO set number, optionally with its variant (e.g. 60383-1)')
    return value if '-' in value else f'{value}-1'


def _read_page(client, url, key, page):
    try:
        with client.stream('GET', url, headers={'Authorization': f'key {key}'},
                           params={'page': page, 'page_size': PAGE_SIZE,
                                   'inc_minifig_parts': 1, 'inc_part_details': 1,
                                   'inc_color_details': 0}) as response:
            if response.status_code != 200:
                messages = {401: 'Rebrickable API key rejected', 403: 'Rebrickable access denied',
                            404: 'Set inventory not found', 429: 'Rebrickable rate limit reached; retry later'}
                raise SetInventoryError(messages.get(response.status_code,
                                                    f'Rebrickable returned HTTP {response.status_code}'))
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > MAX_BODY:
                    raise SetInventoryError('Rebrickable response exceeds size limit')
                body.extend(chunk)
        return json.loads(body)
    except (httpx.HTTPError, UnicodeError, json.JSONDecodeError):
        raise SetInventoryError('Rebrickable inventory request failed or returned invalid JSON') from None


def _part_record(item):
    if not isinstance(item, dict) or not isinstance(item.get('part'), dict):
        raise SetInventoryError('Invalid Rebrickable inventory row')
    part = item['part']
    number, quantity, spare = part.get('part_num'), item.get('quantity'), item.get('is_spare')
    if (not isinstance(number, str) or not number.strip() or len(number) > 80
            or type(quantity) is not int or not 1 <= quantity <= 100000
            or type(spare) is not bool):
        raise SetInventoryError('Invalid Rebrickable part number, quantity or spare flag')
    external = part.get('external_ids', {})
    if not isinstance(external, dict):
        raise SetInventoryError('Invalid Rebrickable external IDs')
    ldraw = external.get('LDraw', [])
    if not isinstance(ldraw, list) or not all(isinstance(p, str) and 1 <= len(p) <= 80 for p in ldraw):
        raise SetInventoryError('Invalid Rebrickable LDraw references')
    # Non-native names (e.g. composed/subpart paths) are retained as evidence
    # rather than silently discarded or followed as filesystem paths.
    ldraw = sorted({p.strip().casefold().removesuffix('.dat') for p in ldraw})
    description = part.get('name')
    category = part.get('part_cat_id')
    if not isinstance(description, str) or len(description) > 500 or type(category) is not int:
        raise SetInventoryError('Invalid Rebrickable part metadata')
    return number.strip().casefold(), quantity, spare, ldraw, description, category


def fetch_set_inventory(set_number, *, api_key=None, include_spares=False, transport=None):
    """Return all requested set rows, exact identity evidence and source scope.

    Credential is server configuration, never a request parameter. No persistent
    third-party data cache, no bulk catalog crawl and no per-part HTTP calls.
    """
    set_number = normalize_set_number(set_number)
    key = api_key if api_key is not None else os.environ.get('REBRICKABLE_API_KEY', '')
    if not isinstance(key, str) or not fullmatch(r'[!-~]{1,256}', key):
        raise SetInventoryError('Configure REBRICKABLE_API_KEY on the server')
    url = f'{API}{set_number}/parts/'
    quantities = defaultdict(int)
    metadata = {}
    seen_rows, excluded_quantity, count = 0, 0, None
    with httpx.Client(timeout=10.0, follow_redirects=False, trust_env=False, transport=transport) as client:
        for page in range(1, MAX_PAGES + 1):
            if page > 1:
                sleep(1)
            data = _read_page(client, url, key, page)
            if (not isinstance(data, dict) or type(data.get('count')) is not int
                    or not 0 <= data['count'] <= PAGE_SIZE * MAX_PAGES
                    or not isinstance(data.get('results'), list) or 'next' not in data
                    or (data['next'] is not None and
                        (not isinstance(data['next'], str) or not data['next']))):
                raise SetInventoryError('Invalid or oversized Rebrickable inventory page')
            if count is None:
                count = data['count']
            results = data['results']
            if data['count'] != count or len(results) > PAGE_SIZE or seen_rows + len(results) > count:
                raise SetInventoryError('Rebrickable inventory changed during pagination')
            seen_rows += len(results)
            for item in results:
                number, quantity, spare, ldraw, name, category = _part_record(item)
                if spare and not include_spares:
                    excluded_quantity += quantity
                    continue
                quantities[number] += quantity
                details = metadata.setdefault(number, {'name': name, 'part_cat_id': category,
                                                        'ldraw_ids': []})
                if details['name'] != name or details['part_cat_id'] != category:
                    raise SetInventoryError('Conflicting Rebrickable metadata for one part')
                details['ldraw_ids'] = sorted(set(details['ldraw_ids']) | set(ldraw))
            if data['next'] is None:
                if seen_rows != count:
                    raise SetInventoryError('Incomplete Rebrickable inventory')
                break
            if not results or seen_rows >= count:
                raise SetInventoryError('Invalid Rebrickable pagination')
            # Never follow upstream URLs; increment a bounded page on the fixed host.
        else:
            raise SetInventoryError('Rebrickable inventory exceeds page limit')
    return {'set_number': set_number, 'source': 'rebrickable', 'source_url': url,
            'include_minifig_parts': True, 'include_spares': include_spares,
            'excluded_spare_quantity': excluded_quantity, 'source_rows': seen_rows,
            'rows': [{'source': 'rebrickable', 'id': p, 'quantity': quantities[p]}
                     for p in sorted(quantities)],
            'part_metadata': {p: metadata[p] for p in sorted(metadata)}}


def analyze_set_coverage(mechanics, set_number, *, api_key=None, include_spares=False,
                         expectations=None, transport=None):
    """Analyze the retrieved set through the same inventory coverage service."""
    from .coverage import analyze_coverage

    inventory = fetch_set_inventory(set_number, api_key=api_key, include_spares=include_spares,
                                    transport=transport)
    report = analyze_coverage(mechanics, inventory['rows'], expectations=expectations,
                             rebrickable_metadata=inventory['part_metadata'])
    report['scope'] = 'set_inventory'
    report['set_inventory'] = {k: v for k, v in inventory.items() if k not in ('rows', 'part_metadata')}
    return report
