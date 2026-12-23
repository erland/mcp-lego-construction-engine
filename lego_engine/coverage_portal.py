"""Bounded, owner-isolated web jobs for the existing read-only Coverage Engine."""
from dataclasses import dataclass, replace
from collections import OrderedDict
import csv
import io
import json
import logging
import os
from pathlib import Path
from secrets import token_urlsafe
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic

from .part_references import InventoryReference
from .set_inventory import normalize_set_number
from .coverage_support import matches_support, priority_key, support_status

MAX_FORM_BYTES = 64 * 1024
MAX_INPUT_ROWS = 256
MAX_QUANTITY = 1_000_000
MAX_REPORT_BYTES = 32 * 1024 * 1024
JOB_TIMEOUT_SECONDS = 30 * 60
REPORT_TTL_SECONDS = 60 * 60
MAX_REPORTS = 3
PAGE_SIZE = 50

STATUS_LABELS = {
    'connections_detected': 'Kopplingar detekterade',
    'approximate_mold': 'Relaterad gjutvariant',
    'partial': 'Delvis stöd (belagt)',
    'no_supported_connections': 'Inga stödda kopplingar',
    'unsupported_category': 'Kategori stöds inte',
    'unresolved_geometry': 'Geometri ej upplöst',
    'missing_ldraw_reference': 'LDraw-referens saknas',
    'unknown_identity': 'Okänd identitet',
    'ambiguous_identity': 'Tvetydig identitet',
}


def parse_job(form):
    def one(name, default=''):
        values = form.get(name, [default])
        if len(values) != 1:
            raise ValueError('Ogiltig formulärparameter')
        return values[0].strip()

    scope = one('scope')
    if scope not in ('set', 'inventory', 'catalog'):
        raise ValueError('Välj analysomfattning')
    spec = {'scope': scope}
    if scope == 'set':
        spec['set_number'] = normalize_set_number(one('set_number'))
        spec['include_spares'] = one('include_spares') == '1'
    elif scope == 'inventory':
        try:
            rows = json.loads(one('inventory'))
            if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_INPUT_ROWS:
                raise ValueError(f'Ange 1–{MAX_INPUT_ROWS} inventeringsrader')
            rows = [InventoryReference.model_validate(row).model_dump() for row in rows]
            if any(not row['id'].strip() for row in rows) or not 0 < sum(r['quantity'] for r in rows) <= MAX_QUANTITY:
                raise ValueError('Ogiltigt inventarium eller antal')
        except (ValueError, TypeError, RecursionError) as exc:
            raise ValueError('Inventariet måste vara en JSON-lista med 1–256 giltiga rader och totalt högst 1 000 000 delar') from exc
        spec['rows'] = rows
    raw = one('expectations')
    if raw:
        try:
            expectations = json.loads(raw)
            if not isinstance(expectations, dict) or len(expectations) > MAX_INPUT_ROWS:
                raise ValueError()
            for key, evidence in expectations.items():
                if (not key or len(key) > 80 or not isinstance(evidence, dict)
                        or not isinstance(evidence.get('source'), str) or not evidence['source'].strip()
                        or len(evidence['source']) > 500 or not isinstance(evidence.get('connections'), list)
                        or not 1 <= len(evidence['connections']) <= 32
                        or not all(isinstance(c, str) and 1 <= len(c) <= 80 for c in evidence['connections'])):
                    raise ValueError()
        except (ValueError, TypeError, RecursionError) as exc:
            raise ValueError('Förväntningar måste vara källbelagd JSON enligt Coverage-formatet') from exc
        spec['expectations'] = expectations
    return spec


@dataclass(frozen=True)
class Job:
    owner: str
    scope: str
    label: str
    state: str = 'running'
    report: bytes | None = None
    error: str | None = None
    finished: float | None = None


def run_job(root, database, spec):
    """Run separately from MCP; bound duration and retained report size."""
    with TemporaryDirectory(prefix='lego-coverage-') as directory:
        payload = json.dumps({'root': str(root), 'database': str(database), 'spec': spec,
                              'cache': str(Path(directory) / 'geometry')}).encode()
        output = Path(directory) / 'report.json'
        with output.open('wb') as stream:
            try:
                result = subprocess.run([sys.executable, '-m', 'lego_engine.coverage_portal'],
                                        input=payload, stdout=stream, stderr=subprocess.DEVNULL,
                                        timeout=JOB_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired as exc:
                raise ValueError('Analysen överskred tidsgränsen (30 minuter). Använd CLI för längre körningar.') from exc
        if result.returncode:
            raise ValueError('Analysen misslyckades. Kontrollera katalogen eller använd CLI för diagnostik.')
        if output.stat().st_size > MAX_REPORT_BYTES:
            raise ValueError('Rapporten överskred storleksgränsen. Använd CLI för större rapporter.')
        envelope = json.loads(output.read_bytes())
        if 'error' in envelope:
            raise ValueError(envelope['error'])
        return json.dumps(envelope['report'], ensure_ascii=False, separators=(',', ':')).encode()


class CoverageJobs:
    """One running job per HTTP process; only its owner can retrieve a report."""
    def __init__(self, root, database):
        self.root, self.database = root, database
        self.lock = Lock()
        self.jobs = OrderedDict()

    def _prune(self):
        for key, job in list(self.jobs.items()):
            if job.finished is not None and monotonic() - job.finished >= REPORT_TTL_SECONDS:
                del self.jobs[key]

    def start(self, owner, spec):
        with self.lock:
            self._prune()
            if any(j.state == 'running' for j in self.jobs.values()):
                return None
            while len(self.jobs) >= MAX_REPORTS:
                self.jobs.popitem(last=False)
            key = token_urlsafe(24)
            label = spec.get('set_number') or ('LDraw-katalog' if spec['scope'] == 'catalog' else 'Inventarium')
            self.jobs[key] = Job(owner, spec['scope'], label)
            try:
                Thread(target=self._run, args=(key, spec), daemon=True, name='lego-coverage').start()
            except RuntimeError:
                del self.jobs[key]
                return None
            return key

    def _run(self, key, spec):
        report, error = None, None
        try:
            report = run_job(self.root, self.database, spec)
        except ValueError as exc:
            error = str(exc)
        except Exception:
            logging.getLogger(__name__).exception('Coverage job failed')
            error = 'Analysen misslyckades. Försök igen eller använd CLI.'
        with self.lock:
            self.jobs[key] = replace(self.jobs[key], state='failed' if error else 'complete',
                                     report=report, error=error, finished=monotonic())

    def get(self, owner, key):
        with self.lock:
            self._prune()
            job = self.jobs.get(key)
            return job if job and job.owner == owner else None

    def latest(self, owner):
        with self.lock:
            self._prune()
            return [(key, job.label, job.state) for key, job in self.jobs.items() if job.owner == owner]


def category_keys(part):
    yield 'LDraw: ' + part['category']
    for row in part['inputs']:
        if row.get('rebrickable_metadata'):
            yield 'Rebrickable: ' + row['rebrickable_metadata']['category_name']


def filter_parts(report, status='', category='', support='all'):
    selected = []
    for part in report['parts']:
        if (status and part['status'] != status) or not matches_support(part['status'], support):
            continue
        if category and category not in category_keys(part):
            continue
        if category.startswith('Rebrickable: '):
            # A canonical group can contain multiple source categories. Only
            # include matching source quantities in the filtered view/export.
            inputs = [r for r in part['inputs'] if 'Rebrickable: ' +
                      r.get('rebrickable_metadata', {}).get('category_name', '') == category]
            part = {**part, 'inputs': inputs, 'quantity': sum(r['quantity'] for r in inputs)}
        selected.append(part)
    return sorted(selected, key=priority_key)


def csv_export(parts):
    """Flat result; retain source evidence and protect spreadsheet formulas."""
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(['part_id', 'description', 'ldraw_category', 'quantity', 'status',
                     'connections', 'missing_expected_connections', 'inputs_json', 'support_status', 'completeness',
                     'expected_connections', 'expectation_source', 'automatic_expectations_json', 'mechanical_reference_json'])
    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value
    for part in parts:
        writer.writerow([cell(value) for value in (
            part['part_id'] or '', part.get('description', ''), part['category'], part['quantity'],
            part['status'], ', '.join(part['connections']), ', '.join(part['missing_expected_connections']),
            json.dumps(part['inputs'], ensure_ascii=False), support_status(part['status']),
            part.get('completeness', 'not_verified'), ', '.join(part.get('expected_connections', [])),
            part.get('expectation_source', ''), json.dumps(part.get('automatic_expectations', {}), ensure_ascii=False),
            json.dumps(part.get('mechanical_reference', {}), ensure_ascii=False))])
    return output.getvalue()


def worker():
    from .coverage import analyze_coverage
    from .mechanics import Mechanics
    from .set_inventory import analyze_set_coverage, SetInventoryError

    # Lower scheduling priority so an explicit catalog run does not monopolize MCP.
    if hasattr(os, 'nice'):
        try:
            os.nice(10)
        except OSError:
            pass
    payload = json.load(sys.stdin)
    spec = payload['spec']
    mechanics = Mechanics(Path(payload['root']), Path(payload['cache']))
    try:
        if spec['scope'] == 'set':
            report = analyze_set_coverage(mechanics, spec['set_number'], database=payload['database'],
                                          include_spares=spec['include_spares'],
                                          expectations=spec.get('expectations'))
        else:
            report = analyze_coverage(mechanics, spec.get('rows'), expectations=spec.get('expectations'), database=payload['database'])
        json.dump({'report': report}, sys.stdout, ensure_ascii=False, separators=(',', ':'))
    except SetInventoryError as exc:
        json.dump({'error': str(exc)}, sys.stdout)
    except ValueError:
        json.dump({'error': 'Ogiltig analysdata eller förväntningar. Kontrollera indata.'}, sys.stdout)


if __name__ == '__main__':
    worker()
