"""Optional catalog-coverage audit; not a full-model assembly test."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lego_engine.mechanics import Mechanics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ldraw', required=True, type=Path)
    args = parser.parse_args()
    sets = json.loads((ROOT / 'tests/fixtures/reference-inventories.json').read_text())
    with TemporaryDirectory() as cache:
        mechanics = Mechanics(args.ldraw.resolve(), Path(cache))
        result = {}
        for set_id, inventory in sets.items():
            supported = 0
            unresolved, mappings = {}, {}
            for part_id, qty in inventory['parts'].items():
                if mechanics.capabilities(part_id):
                    supported += qty
                    ldraw_id = mechanics.catalog_part(part_id).ldraw_id
                    if ldraw_id != part_id:
                        mappings[part_id] = ldraw_id
                else:
                    unresolved[part_id] = qty
            result[set_id] = {'supported': supported, 'total': sum(inventory['parts'].values()),
                              'external_mappings': mappings, 'unresolved': unresolved}
        print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
