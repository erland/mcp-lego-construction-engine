"""Analyze an explicit inventory or the canonical LDraw catalog; no model required."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lego_engine.coverage import analyze_coverage
from lego_engine.mechanics import Mechanics
from lego_engine.set_inventory import analyze_set_coverage, SetInventoryError


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ldraw', required=True, type=Path)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--inventory', type=Path, help='JSON array of source/id/quantity records')
    scope.add_argument('--catalog', action='store_true', help='Slow full-catalog analysis')
    scope.add_argument('--set', dest='set_number', help='Rebrickable LEGO set number (requires imported CSV catalog)')
    parser.add_argument('--rebrickable-catalog', type=Path, help='Override local SQLite catalog path')
    parser.add_argument('--include-spares', action='store_true', help='Include spare parts in set inventory')
    parser.add_argument('--expectations', type=Path, help='Optional sourced connector family expectations')
    args = parser.parse_args()
    if args.include_spares and not args.set_number:
        parser.error('--include-spares requires --set')
    rows = json.loads(args.inventory.read_text()) if args.inventory else None
    if args.inventory and not isinstance(rows, list):
        parser.error('Inventory must be a JSON array')
    expected = json.loads(args.expectations.read_text()) if args.expectations else None
    with TemporaryDirectory() as cache:
        mechanics = Mechanics(args.ldraw.resolve(), Path(cache))
        try:
            if args.set_number:
                report = analyze_set_coverage(mechanics, args.set_number,
                                              database=args.rebrickable_catalog,
                                              include_spares=args.include_spares, expectations=expected)
            else:
                report = analyze_coverage(mechanics, rows, expectations=expected, database=args.rebrickable_catalog)
        except SetInventoryError as exc:
            parser.error(str(exc))
        print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
