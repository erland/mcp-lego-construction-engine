"""Read models and search placements for the portal's manual builder.

Positions come from the ordinary placement search and are mounted with the
ordinary add_part, so this module adds no mechanical rules of its own.
"""
from math import isfinite

from app.connect.spatial import placed_box

from .placement_validation import PlacementFilter
from .preview import preview_snapshot

# A step or click only looks at a small box, so these can exceed the MCP limits.
MAX_CANDIDATES = 256
POSE_BUDGET = 768
# Margins around the clicked point, added to the moving part's own extent.
SIDE_MARGIN = 30
HEIGHT_MARGIN = 32


def _bounds(engine, ldraw_id):
    info = engine.mechanics.info(ldraw_id)
    if info.shape.bounds is None:
        raise ValueError('Part has no usable geometry')
    return info.shape.bounds


def state(engine, model_id, *, owner):
    """Instance poses only; geometry is fetched once per part and colour."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        pieces = [{'id': p.id, 'part_id': p.part_id, 'color': p.color,
                   'ldraw_id': engine._catalog_part(model, p.part_id).ldraw_id,
                   'position': p.pose.translation, 'rotation': p.pose.rotation}
                  for p in model.pieces]
        return {'revision': model.revision, 'pieces': pieces}


def geometry(engine, model_id, part_id, color, *, owner):
    """One part at the origin in the binary preview format."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        part = engine._catalog_part(model, part_id)
        if part is None:
            raise ValueError('Unknown or unsupported catalog part')
        engine._validate_color(color)
        ldraw_id = part.ldraw_id
    piece = {'ldraw_id': ldraw_id, 'color': color, 'position_ldu': (0, 0, 0),
             'rotation_ldraw': (1, 0, 0, 0, 1, 0, 0, 0, 1)}
    return preview_snapshot(engine, {'pieces': [piece]})


def placements(engine, model_id, expected_revision, part_id, color, point, *, owner):
    """Verified placements whose origin lies in a box around an LDraw point."""
    if len(point) != 3 or not all(map(isfinite, point)) or any(abs(v) > 1e6 for v in point):
        raise ValueError('Point must contain three finite LDU coordinates')
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        engine._inventory_rules.part(model, part_id, color)
        low, high = _bounds(engine, engine._geometry_id(model, part_id))
        side = max(abs(low[0]), abs(high[0]), abs(low[2]), abs(high[2]))
        horizontal = side + SIDE_MARGIN
        vertical = high[1] - low[1] + HEIGHT_MARGIN
        reach = (horizontal, vertical, horizontal)
        box = (tuple(v - r for v, r in zip(point, reach)), tuple(v + r for v, r in zip(point, reach)))
        # Only parts that a placement inside the box could touch can anchor it.
        anchors = model.index.placements_near(box, margin=side + HEIGHT_MARGIN)
        result = engine._find_placements(
            model_id, model, part_id, color, limit=MAX_CANDIDATES,
            placement_filter=PlacementFilter(bounds_ldu=box),
            _anchors=anchors, _pose_budget=POSE_BUDGET, _max_results=MAX_CANDIDATES)
        rows = []
        for row in result['candidates']:
            pose = model.candidates[row['placement_id']].pose
            lower, upper = placed_box(pose, (low, high))
            rows.append({'id': row['placement_id'], 'position': pose.translation, 'rotation': pose.rotation,
                         'center': [(a + b) / 2 for a, b in zip(lower, upper)]})
        response = {'revision': model.revision, 'candidates': rows, 'complete': result.get('complete', False)}
        if 'inventory' in result or result.get('diagnostic') == 'insufficient_inventory':
            response['reason'] = 'inventory'
        return response


def colours(engine):
    swatches = engine.mechanics.library.colours().swatches()
    return [{'code': c.code, 'name': c.label, 'hex': c.value}
            for c in sorted(swatches, key=lambda c: c.code)]
