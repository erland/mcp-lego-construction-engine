#!/usr/bin/env python3
"""Record every catalog part's connectors and show what a change does to them.

``check`` compares the current code with tests/fixtures/catalog-connectors.txt
and fails on any difference; ``update`` accepts the differences. With
``--mount`` a 1x1 plate is also tried on every added underside seat. ``check
--shard 2/4`` compares one quarter, so that CI can run the parts side by side.
Takes the same environment as the tests; a full run needs about six minutes on
four cores.
"""
import argparse
from collections import Counter
from multiprocessing import Pool
import os
from pathlib import Path
import sys
from tempfile import mkdtemp
from zlib import crc32

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lego_engine.engine import Engine  # noqa: E402
from lego_engine.mechanics import Mechanics  # noqa: E402

BASELINE = ROOT / 'tests' / 'fixtures' / 'catalog-connectors.txt'
PROBE = '3024'
SHOWN = 40
engine = None


def start():
    global engine
    engine = Engine(Mechanics(Path(os.environ['LDRAW_ROOT']), Path(mkdtemp())))


def numbers(values):
    # Adding zero turns -0.0 into 0.0.
    return ','.join(f'{round(v, 3) + 0.0:g}' for v in values)


def describe(part_id):
    """One part as (part_id, sorted "kind source axis position" entries)."""
    try:
        connectors = engine.mechanics.info(part_id).connectors
    except Exception as error:  # A part that cannot be read is part of the record.
        return part_id, [f'error {type(error).__name__} - -']
    return part_id, sorted(f'{c.kind} {c.source or "-"} {numbers(c.axis)} {numbers(c.position)}'
                           for c in connectors)


def write(rows):
    """One line per part, connectors that share kind, source and axis together."""
    lines = []
    for part_id, entries in sorted(rows.items()):
        groups = {}
        for entry in entries:
            head, position = entry.rsplit(' ', 1)
            groups.setdefault(head, []).append(position)
        lines.append('\t'.join([part_id, *(f'{head} {";".join(found)}' for head, found in groups.items())]))
    return '\n'.join(lines) + '\n'


def read(text):
    rows = {}
    for line in text.splitlines():
        part_id, *groups = line.split('\t')
        rows[part_id] = [f'{head} {position}' for head, found in (g.rsplit(' ', 1) for g in groups)
                         for position in found.split(';')]
    return rows


def compare(before, after):
    """{part_id: (added, removed)} for every part that differs."""
    changes = {}
    for part_id in sorted(before.keys() | after.keys()):
        old, new = Counter(before.get(part_id, ())), Counter(after.get(part_id, ()))
        if old != new or (part_id in before) != (part_id in after):
            changes[part_id] = (sorted((new - old).elements()), sorted((old - new).elements()))
    return changes


def in_shard(part_id, shard):
    """Whether shard (number, count) covers a part; hashing spreads heavy families."""
    number, count = shard
    return crc32(part_id.encode()) % count == number - 1


def parse_shard(text):
    number, count = (int(value) for value in text.split('/'))
    if not 1 <= number <= count:
        raise argparse.ArgumentTypeError('expected NUMBER/COUNT, such as 2/4')
    return number, count


def mount(job):
    """Try the probe plate on each added upward-opening seat of one part."""
    part_id, positions = job
    try:
        model = engine.create_model([part_id, PROBE])['model_id']
        revision = engine.seed_part(model, 0, part_id)['revision']
        results = []
        for position in positions:
            found = engine.diagnose_placement(model, revision, PROBE, position_ldu=position)
            results.append('mounted' if found['valid'] else found['reasons'][0])
    except Exception as error:
        results = [f'not tried ({type(error).__name__})'] * len(positions)
    return part_id, results


def seats(entries):
    split = (entry.split(' ') for entry in entries)
    return [tuple(float(v) for v in position.split(','))
            for kind, _, axis, position in split if kind == 'anti_stud' and axis == '0,1,0']


def report(changes, before, after):
    added = sum(len(a) for a, _ in changes.values())
    removed = sum(len(r) for _, r in changes.values())
    print(f'{len(changes)} parts differ: {added} connectors added, {removed} removed')
    lost = [part for part, (a, r) in changes.items() if len(r) > len(a)]
    if lost:
        print(f'{len(lost)} parts have fewer connectors: {" ".join(lost[:SHOWN])}')
    for part_id, (a, r) in list(changes.items())[:SHOWN]:
        state = ' (new part)' if part_id not in before else ' (gone)' if part_id not in after else ''
        print(f'{part_id}{state}')
        for sign, entries in (('-', r), ('+', a)):
            for entry in entries[:8]:
                print(f'  {sign} {entry}')
            if len(entries) > 8:
                print(f'  {sign} ... {len(entries) - 8} more')
    if len(changes) > SHOWN:
        print(f'... {len(changes) - SHOWN} more parts')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('check', 'update'))
    parser.add_argument('--mount', action='store_true')
    parser.add_argument('--shard', type=parse_shard, default=(1, 1), metavar='NUMBER/COUNT')
    arguments = parser.parse_args()
    if arguments.command == 'update' and arguments.shard != (1, 1):
        parser.error('update rewrites the whole record and takes no --shard')
    catalog = Mechanics(Path(os.environ['LDRAW_ROOT']), Path(mkdtemp())).catalog
    wanted = [p.part_id for p in catalog if in_shard(p.part_id, arguments.shard)]
    with Pool(os.cpu_count(), start) as pool:
        after = dict(pool.imap_unordered(describe, wanted, chunksize=8))
        before = read(BASELINE.read_text()) if BASELINE.exists() else {}
        before = {part: entries for part, entries in before.items() if in_shard(part, arguments.shard)}
        changes = compare(before, after)
        if before and changes:
            report(changes, before, after)
            jobs = [(part, found) for part, (a, _) in changes.items() if (found := seats(a))]
            if arguments.mount and jobs:
                outcomes = Counter()
                failed = []
                for part_id, results in pool.imap_unordered(mount, jobs, chunksize=2):
                    outcomes.update(results)
                    if set(results) != {'mounted'}:
                        failed.append(part_id)
                print(f'Plate {PROBE} on the added seats: {dict(outcomes)}')
                if failed:
                    print(f'Parts with a seat that failed: {" ".join(sorted(failed)[:SHOWN])}')
    if arguments.command == 'update':
        BASELINE.write_text(write(after))
        print(f'Wrote {len(after)} parts to {BASELINE.relative_to(ROOT)}')
    elif changes:
        sys.exit('Connectors differ from the record. If intended, run '
                 'python scripts/catalog-connectors.py update and commit the file.')
    else:
        print(f'{len(after)} parts match the record')


if __name__ == '__main__':
    main()
