"""Inventory and catalog rules for a model, without lifecycle or storage access."""
from collections import Counter
from dataclasses import replace
from itertools import islice
from math import isfinite

from .inventory import ColorInventoryEntry

from . import joints, telescopic


def simple_order(part):
    """Ordinary plain parts first: Duplo and the like, then extras and prints, come later."""
    if part is None:
        return (True, True, True, '')
    name = part.description
    return (name.startswith(('~', '=', '_')), not name.startswith(part.category),
            ' with ' in name.lower() or 'pattern' in name.lower(), name)


class ModelInventory:
    def __init__(self, mechanics):
        self.mechanics = mechanics

    def prepare(self, allowed_parts, inventory, color_inventory, *,
                allow_mold_references=None, catalog_database=None):
        parts = None if allowed_parts is None else frozenset(allowed_parts)
        if inventory is not None and color_inventory is not None:
            raise ValueError('Choose inventory or color_inventory, not both')
        stock = None if inventory is None else dict(inventory)
        if stock is not None and any(type(count) is not int or count < 0 for count in stock.values()):
            raise ValueError('Inventory quantities must be non-negative integers')
        entries = None if color_inventory is None else [
            ColorInventoryEntry.model_validate(row) for row in color_inventory]
        declared = set(parts or ()) | set(stock or ()) | {row.part_id for row in entries or ()}
        mold_references = {}
        if allow_mold_references is None:
            allow_mold_references = entries is not None
        if allow_mold_references:
            if entries is None:
                raise ValueError('Mold references require finite color_inventory')
            from .mold_inventory import resolve_mold_references, source_id
            requested = {row.part_id for row in entries if source_id(row.part_id) is not None
                         and not self.mechanics.capabilities(row.part_id)}
            mold_references = resolve_mold_references(self.mechanics,
                [source_id(part) for part in requested], database=catalog_database)
        unsupported = sorted(part for part in declared if part not in mold_references
                             and not self.mechanics.capabilities(part))
        if unsupported:
            raise ValueError(f'Unsupported parts: {", ".join(unsupported)}')
        colored = None if entries is None else {}
        for row in entries or ():
            self.validate_color(row.color, physical=True)
            reference = mold_references.get(row.part_id,{})
            if 'required_ldraw_color' in reference and row.color!=reference['required_ldraw_color']:
                raise ValueError(f'Unsupported assembly color for {row.part_id}: {row.color}')
            key = (row.part_id if row.part_id in mold_references else self.mechanics.canonical_part_id(row.part_id), row.color)
            if key in colored:
                raise ValueError(f'Duplicate canonical color inventory entry: {key[0]} color {key[1]}')
            colored[key] = row.quantity
        return parts, stock, colored, mold_references

    def extended(self, model, rows, *, allow_mold_references=False, catalog_database=None):
        """The model's finite stock with more pieces, checked as at model creation."""
        if model.color_inventory is None:
            raise ValueError('add_inventory needs a model with color_inventory')
        rows = [ColorInventoryEntry.model_validate(row) for row in rows]
        from .mold_inventory import source_id
        # A row the model already approximates needs no new approval.
        approved = all(row.part_id in model.mold_references for row in rows
                       if source_id(row.part_id) is not None and not self.mechanics.capabilities(row.part_id))
        _, _, added, references = self.prepare(None, None, rows, catalog_database=catalog_database,
                                               allow_mold_references=allow_mold_references or approved)
        colored = dict(model.color_inventory)
        for key, quantity in added.items():
            colored[key] = colored.get(key, 0) + quantity
        allowed = None if model.allowed is None else model.allowed | {part for part, _ in added}
        return colored, {**references, **model.mold_references}, allowed

    @staticmethod
    def geometry_id(model, part_id):
        reference = model.mold_references.get(part_id)
        return reference['ldraw_id'] if reference else part_id

    def piece_geometry(self, model, piece):
        """Geometry of a mounted piece, including its joint angle."""
        part_id = self.geometry_id(model, piece.part_id)
        if piece.compression:
            return telescopic.geometry_id(part_id, piece.compression)
        return joints.geometry_id(part_id, piece.joint_angle)

    def canonical_id(self, model, part_id):
        return part_id if part_id in model.mold_references else self.mechanics.canonical_part_id(part_id)

    def catalog_part(self, model, part_id):
        part = self.mechanics.catalog_part(self.geometry_id(model, part_id))
        reference = model.mold_references.get(part_id)
        return replace(part, part_id=part_id, description=reference['source_name']) if part and reference else part

    @staticmethod
    def reference_fields(model, part_id):
        if part_id in model.mold_references:
            return {'mechanical_reference': model.mold_references[part_id], 'geometry_approximate': True}
        return {}

    @staticmethod
    def geometry_notice(model):
        return {'model_uses_mold_references': True,
                'validation_basis': 'related_geometry_for_approximate_parts',
                'physical_fit': 'not_verified'} if model.mold_references else {}

    def bom(self, model):
        totals = Counter(((self.canonical_id(model, piece.part_id) if model.color_inventory is not None
                           else self.catalog_part(model, piece.part_id).ldraw_id), piece.color)
                         for piece in model.pieces)
        return [{**self.reference_fields(model, part), 'part_id': part, 'color': color, 'quantity': count}
                for (part, color), count in sorted(totals.items())]

    @staticmethod
    def inventory_mode(model):
        return 'color' if model.color_inventory is not None else 'part' if model.inventory is not None else 'unlimited'

    def stock_key(self, model, part_id, color):
        return ((self.canonical_id(model, part_id), color)
                if model.color_inventory is not None else part_id)

    @staticmethod
    def stock(model):
        return model.color_inventory if model.color_inventory is not None else model.inventory

    @staticmethod
    def stock_fields(key):
        return {'part_id':key[0], 'color':key[1]} if isinstance(key, tuple) else {'part_id':key}

    def usage(self, model, pieces):
        return Counter(self.stock_key(model, p.part_id, p.color) for p in pieces)

    def inventory(self, model):
        stock = self.stock(model)
        if stock is None:
            return None
        used = self.usage(model, model.pieces)
        return [{**self.stock_fields(key), **self.reference_fields(model, key[0] if isinstance(key, tuple) else key), 'total': count, 'used': used[key],
                 'remaining': count - used[key]}
                for key, count in sorted(stock.items())]

    def part(self, model, part_id, color):
        if model.allowed is not None and part_id not in model.allowed:
            raise ValueError('Part is not allowed in this model')
        if not self.mechanics.capabilities(self.geometry_id(model, part_id)):
            raise ValueError('Part is unsupported for the current placement families')
        self.validate_color(color)

    def validate_color(self, color, *, physical=False):
        if (type(color) is not int or color == 24 or (physical and color == 16)
                or (color != 16 and self.mechanics.library.colours().get(color) is None)):
            raise ValueError('Unknown or invalid LDraw part color' + (' for color inventory' if physical else ''))

    def inventory_shortage(self, model, part_id, color, required):
        stock = self.stock(model)
        if stock is None:
            return None
        key = self.stock_key(model, part_id, color)
        remaining = stock.get(key, 0) - self.usage(model, model.pieces)[key]
        if remaining < required:
            return {**self.stock_fields(key), 'required': required, 'remaining': remaining}
        return None

    def require_inventory(self, model, part_id, color, required):
        shortage = self.inventory_shortage(model, part_id, color, required)
        if shortage is not None:
            raise ValueError(f'Insufficient inventory for {part_id} (color {color}): '
                             f'requires {required}, {shortage["remaining"]} remaining')

    def list_parts(self, model, query='', category=None, limit=32, offset=0, *,
                   required_connections=None, min_size_ldu=None, max_size_ldu=None,
                   allow_horizontal_rotation=True, minimum_quantity=None, color=None, simple_first=False,
                   _scan_budget=None, _scan_stats=None, _exact_part_id=None):
        if not 1 <= limit <= 64 or offset < 0:
            raise ValueError('Limit must be between 1 and 64 and offset must be nonnegative')
        if minimum_quantity is not None and (type(minimum_quantity) is not int or minimum_quantity < 1):
            raise ValueError('Minimum quantity must be a positive integer')
        for size in (min_size_ldu, max_size_ldu):
            if size is not None and (len(size) != 3 or any(not isfinite(v) or v < 0 for v in size)):
                raise ValueError('Size must contain three finite nonnegative LDU dimensions')
        if min_size_ldu is not None and max_size_ldu is not None and any(
            lo > hi for lo, hi in zip(min_size_ldu, max_size_ldu)
        ):
            raise ValueError('Minimum size must not exceed maximum size')
        if color is not None:
            self.validate_color(color, physical=True)
        required = set(required_connections or ())
        query = ' '.join(query.casefold().split())
        category = category.strip().casefold() if category else None
        stock = self.stock(model)
        used = self.usage(model, model.pieces) if stock is not None else None
        if model.color_inventory is not None:
            # A canonical stock row is listed once per color. Preserve an
            # explicit alias query/allowlist when selecting its lookup ID.
            ids = {}
            for part_id in sorted(model.allowed if model.allowed is not None
                                  else {part for part, _ in stock}):
                canonical = self.canonical_id(model, part_id)
                if canonical not in ids or part_id == canonical:
                    ids[canonical] = part_id
            match = self.catalog_part(model, query) if query else None
            if match is not None and (model.allowed is None or query in model.allowed):
                ids[self.canonical_id(model, query)] = query
            catalog = ((self.catalog_part(model, ids[part]), c, stock[(part, c)] - used[(part, c)])
                       for part, c in sorted(stock) if part in ids and (color is None or c == color))
        elif model.inventory is not None:
            ids = model.inventory.keys()
            if model.allowed is not None:
                ids = ids & model.allowed
            catalog = ((self.catalog_part(model, part), None, stock[part] - used[part])
                       for part in sorted(ids))
        elif model.allowed is not None:
            catalog = ((self.catalog_part(model, part), None, None) for part in sorted(model.allowed))
        elif query and (match := self.catalog_part(model, query)) is not None:
            catalog = ((match, None, None),)
        else:
            catalog = ((part, None, None) for part in self.mechanics.catalog)

        def size_matches(size):
            orientations = (size, (size[2], size[1], size[0])) if allow_horizontal_rotation else (size,)
            return any(
                (min_size_ldu is None or all(v >= lo - 0.01 for v, lo in zip(candidate, min_size_ldu)))
                and (max_size_ldu is None or all(v <= hi + 0.01 for v, hi in zip(candidate, max_size_ldu)))
                for candidate in orientations
            )

        if simple_first:
            catalog = sorted(catalog, key=lambda row: simple_order(row[0]))

        # Only the combined search supplies these internal controls.
        # Count raw catalog rows, not just matches requiring geometry.
        if _scan_budget is not None:
            catalog = islice(catalog, _scan_budget)
        def matching():
            for part, stock_color, remaining in catalog:
                if _scan_stats is not None:
                    _scan_stats['rows_seen'] += 1
                    if _scan_stats['rows_seen'] == _scan_budget:
                        _scan_stats['budget_reached'] = True
                if _exact_part_id is not None and (part is None or part.part_id != _exact_part_id):
                    continue
                if part is None or (category is not None and part.category.casefold() != category):
                    continue
                if query not in ' '.join(f'{part.part_id} {part.ldraw_id} {part.description} {model.mold_references.get(part.part_id, {}).get("source_id", "")}'.casefold().split()):
                    continue
                if minimum_quantity is not None and remaining is not None and remaining < minimum_quantity:
                    continue
                connections = self.mechanics.capabilities(self.geometry_id(model, part.part_id))
                if not connections or not required.issubset(connections):
                    continue
                size = self.mechanics.catalog_size(self.geometry_id(model, part.part_id))
                if not size_matches(size):
                    continue
                yield {**self.reference_fields(model, part.part_id), 'part_id': part.part_id, 'description': part.description, 'category': part.category,
                       'ldraw_id': part.ldraw_id, 'connections': connections, 'size_ldu': size,
                       **({'color': stock_color, 'canonical_part_id': self.canonical_id(model, part.part_id)}
                          if stock_color is not None else {}),
                       **({'quantity_remaining': remaining} if stock is not None else {})}

        return list(islice(matching(), offset, offset + limit))
