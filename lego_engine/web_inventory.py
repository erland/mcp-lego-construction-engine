"""The portal's one table of the parts in a model and in its inventory."""
from collections import Counter, OrderedDict
from html import escape
from threading import Lock
from urllib.parse import quote

from .preview import PreviewUnavailable, preview_snapshot
from .thumbnail import thumbnail_from_mesh

IMAGE_WIDTH, IMAGE_HEIGHT = 128, 96
CACHED_IMAGES = 1024
ANY_COLOR = 16


def lots(engine, model_id, *, owner, historical_revision=None, instance_ids=None):
    """One row per part and color: mounted count and, with finite stock, what is left.

    With instance_ids only those pieces are listed, without stock.
    """
    rules = engine._inventory_rules
    with engine.lock:
        model = (engine._registry.get(model_id, owner=owner) if historical_revision is None else
                 engine._registry.get_revision(model_id, historical_revision, owner=owner))
        pieces = [p for p in model.pieces if instance_ids is None or p.id in instance_ids]
        stock = None if instance_ids is not None else rules.stock(model)

        def key(piece):
            if model.color_inventory is not None:
                return rules.stock_key(model, piece.part_id, piece.color)
            if stock is not None:
                return (piece.part_id, None)
            return (rules.catalog_part(model, piece.part_id).ldraw_id, piece.color)

        used = Counter(key(piece) for piece in pieces)
        total = ({} if stock is None else
                 {k if isinstance(k, tuple) else (k, None): count for k, count in stock.items()})
        rows = [_row(engine, model, part_id, color, used[part_id, color],
                     total.get((part_id, color)) if stock is not None else None)
                for part_id, color in used.keys() | total.keys()]
    return sorted(rows, key=lambda row: (row['name'].casefold(), row['number'], row['color_name']))


def _row(engine, model, part_id, color, used, total):
    rules = engine._inventory_rules
    part = rules.catalog_part(model, part_id)
    reference = model.mold_references.get(part_id)
    known = None if color in (None, ANY_COLOR) else engine.mechanics.library.colours().get(color)
    geometry_id = rules.geometry_id(model, part_id)
    geometry = engine.mechanics.catalog_part(geometry_id)
    return {'number': part_id.removeprefix('rebrickable:'),
            'name': (reference or {}).get('source_name') or (part.description if part else ''),
            'color': color,
            'color_name': (known.name.replace('_', ' ') if known else
                           'Valfri färg' if color is None else 'Standardfärg'),
            'hex': known.value if known else None,
            'image_id': geometry.part_id if geometry else geometry_id,
            'reference': reference['ldraw_id'] if reference else None,
            'used': used, 'total': total,
            'remaining': None if total is None else total - used}


def table(rows, *, stock):
    """The rows as HTML; stock adds the remaining column and its filter."""
    if not rows:
        return '<p>Inga delar.</p>'
    note = ('<p>≈ betyder approximativ gjutformsgeometri: fysisk passform är inte verifierad, '
            'och MPD använder referensgeometrin.</p>' if any(r['reference'] for r in rows) else '')
    choices = [('all', 'Alla'), ('used', 'I modellen')] + ([('remaining', 'Kvar')] if stock else [])
    radios = ''.join(f'<label><input type="radio" name="lot-show" value="{value}"'
                     f'{" checked" if value == "all" else ""}> {text}</label>' for value, text in choices)
    filters = ('<div class="lot-filter actions" hidden>'
               '<input type="text" class="lot-search" aria-label="Sök del, namn eller färg" '
               'placeholder="Sök del, namn eller färg">' + radios +
               '<span class="lot-count" role="status"></span></div>')
    head = ''.join(f'<th scope="col">{text}</th>' for text in
                   ['Bild', 'Del', 'Färg', 'I modellen'] + (['Kvar'] if stock else []))
    return (note + filters + f'<div class="table-wrap"><table class="lots"><thead><tr>{head}</tr></thead>'
            '<tbody>' + ''.join(_html(row, stock) for row in rows) + '</tbody></table></div>')


def _html(row, stock):
    number, name, color_name = (escape(row[k]) for k in ('number', 'name', 'color_name'))
    image_color = ANY_COLOR if row['color'] is None else row['color']
    swatch = f'<span class="swatch" style="background:{escape(row["hex"])}"></span>' if row['hex'] else ''
    facts = [('LDraw-färgkod', row['color']), ('Totalt', row['total']), ('LDraw-referens', row['reference'])]
    more = ''.join(f'<div>{label}: {escape(str(value))}</div>' for label, value in facts if value is not None)
    more = f'<details><summary>Mer</summary>{more}</details>' if more else ''
    search = escape(f'{row["number"]} {row["name"]} {row["color_name"]}'.casefold(), quote=True)
    remaining = f'<td>{row["remaining"]}</td>' if stock else ''
    return (f'<tr data-used="{row["used"]}" data-remaining="{row["remaining"] or 0}" data-search="{search}">'
            f'<td><img class="lot-picture" loading="lazy" decoding="async" width="64" height="48" alt="" '
            f'src="/parts/{quote(row["image_id"])}/image?color={image_color}"></td>'
            f'<td><strong>{number}</strong>{" ≈" if row["reference"] else ""}<br>{name}{more}</td>'
            f'<td>{swatch}{color_name}</td><td>{row["used"]}</td>{remaining}</tr>')


class PartImages:
    """Small pictures of single parts, drawn once and kept in memory."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def get(self, engine, part_id, color):
        part = engine.mechanics.catalog_part(part_id)
        if part is None:
            raise ValueError('Unknown part')
        engine._inventory_rules.validate_color(color)
        key = (part.ldraw_id, color)
        # One drawing at a time bounds the memory used by large meshes.
        with self.lock:
            if key not in self.items:
                piece = {'ldraw_id': part.ldraw_id, 'color': color, 'position_ldu': (0, 0, 0),
                         'rotation_ldraw': (1, 0, 0, 0, 1, 0, 0, 0, 1)}
                try:
                    mesh = preview_snapshot(engine, {'pieces': [piece]})
                    self.items[key] = thumbnail_from_mesh(mesh, 'isometric', IMAGE_WIDTH, IMAGE_HEIGHT)
                except PreviewUnavailable:
                    self.items[key] = None
                if len(self.items) > CACHED_IMAGES:
                    self.items.popitem(last=False)
            self.items.move_to_end(key)
            if self.items[key] is None:
                raise PreviewUnavailable('Delen kan inte visas.')
            return self.items[key]
