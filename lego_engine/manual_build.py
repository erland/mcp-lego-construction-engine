"""Read models and search placements for the portal's manual builder.

Positions come from the ordinary placement search and are mounted with the
ordinary add_part, so this module adds no mechanical rules of its own.
"""
from math import isfinite

from app.connect.spatial import placed_box

from . import placement_search
from .model_frame import AXES as FRAME_AXES
from .part_transform import PartReplacement
from .placement_search import SearchOptions
from .placement_validation import PlacementFilter
from .preview import preview_snapshot, rigid_rows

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
        pieces = []
        for p in model.pieces:
            ldraw_id = engine._catalog_part(model, p.part_id).ldraw_id
            # A posed one-piece joint is drawn as its two halves.
            halves = rigid_rows(engine, {'ldraw_id': ldraw_id, 'position_ldu': p.pose.translation,
                                         'rotation_ldraw': p.pose.rotation, 'joint_angle_deg': p.joint_angle})
            pieces.extend({'id': p.id, 'part_id': p.part_id, 'color': p.color, 'ldraw_id': ldraw_id,
                           'mesh': half['ldraw_id'] if p.joint_angle else p.part_id,
                           'position': half['position_ldu'], 'rotation': half['rotation_ldraw']}
                          for half in halves)
        # Where the model's front faces; LDraw models face -Z unless a frame says otherwise.
        frame = model.reference_frame
        front = FRAME_AXES[frame.forward] if frame else (0, 0, -1)
        return {'revision': model.revision, 'pieces': pieces, 'front': front}


AXES = {'x': (1, 0, 0), 'y': (0, 1, 0), 'z': (0, 0, 1)}
REFUSALS = {
    'collision': 'Något är i vägen i den vinkeln.',
    'joint_angle_blocked': 'Ledens halvor tar emot i den vinkeln.',
    'no_free_contact': 'Leden eller en del tappar fästet i den vinkeln.',
    'joint_bridged': 'Något annat håller ihop delarna på båda sidor om leden.',
    'joint_locked': 'Delarna sitter fast i mer än en punkt och kan inte vridas.',
    'not_connected': 'De två delarna sitter inte ihop.',
    'not_a_jointed_assembly': 'Delen har ingen egen led. Klicka på delen den sitter mot.',
    'detach_from_submodel_first': 'Lossa delen från delmodellen först.',
}


def turn(engine, model_id, expected_revision, moving, on, degrees, axis, *, owner):
    """Turn a joint: between two clicked parts, or inside one jointed part."""
    if not isfinite(degrees) or abs(degrees) > 360:
        raise ValueError('Invalid number')
    if axis not in AXES:
        raise ValueError('Unknown axis')
    with engine.lock:
        if moving == on:
            model = engine._registry.get(model_id, expected_revision, owner=owner)
            current = next((p.joint_angle or 0 for p in model.pieces if p.id == moving), 0)
            result = engine.set_joint_angle(model_id, expected_revision, moving,
                                            current + degrees, owner=owner)
        else:
            result = engine.swing_parts(model_id, expected_revision, moving, on, degrees, owner=owner)
            if (result.get('diagnostic') or {}).get('reason') == 'ball_joint_needs_axis':
                result = engine.swing_parts(model_id, expected_revision, moving, on, degrees,
                                            axis_ldraw=AXES[axis], owner=owner)
    if not result['valid']:
        reason = result['diagnostic'].get('reason')
        raise ValueError(REFUSALS.get(reason, f'Leden kan inte vridas så ({reason}).'))
    return result


def categories(engine, model_id, *, owner):
    """The LDraw categories that the model may build with."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        stock = engine._inventory_rules.stock(model)
        if stock is not None:
            ids = {key[0] if isinstance(key, tuple) else key for key in stock}
        else:
            ids = model.allowed
        parts = (engine.mechanics.catalog if ids is None else
                 (engine._catalog_part(model, part) for part in ids))
        return {'categories': sorted({part.category for part in parts if part is not None}),
                'finite': stock is not None}


def part_colours(engine, model_id, part_id, *, owner):
    """The colors of a part with their remaining stock; None when any color will do."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        if model.color_inventory is None:
            return {'colours': None}
        wanted = engine._inventory_rules.canonical_id(model, part_id)
        return {'colours': [{'code': row['color'], 'remaining': row['remaining']}
                            for row in engine._inventory_rules.inventory(model) if row['part_id'] == wanted]}


def remove(engine, model_id, expected_revision, instance_id, *, owner):
    with engine.lock:
        result = engine.remove_parts(model_id, expected_revision, [instance_id], owner=owner)
        if not result['valid']:
            diagnostic = result['diagnostic']
            if diagnostic['reason'] != 'no_free_contact':
                raise ValueError(REFUSALS.get(diagnostic['reason'], 'Delen kan inte tas bort.'))
            model = engine._registry.get(model_id, expected_revision, owner=owner)
            held = next(p.part_id for p in model.pieces if p.id == diagnostic['instance_id'])
            raise ValueError(f'Delen håller fast annat: {held} skulle hamna i luften. Ta bort den först.')
    return result


def recolour(engine, model_id, expected_revision, instance_id, color, *, owner):
    result = engine.replace_parts(model_id, expected_revision,
                                  [PartReplacement(instance_id=instance_id, color=color)], owner=owner)
    if not result['valid']:
        if result['diagnostic'].get('reason') == 'insufficient_inventory':
            raise ValueError('Delen finns inte kvar i den färgen.')
        raise ValueError('Delen kan inte byta till den färgen.')
    return result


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
        result = placement_search.search(
            engine, model_id, model, part_id, color, limit=MAX_CANDIDATES,
            options=SearchOptions(placement_filter=PlacementFilter(bounds_ldu=box)),
            anchors_override=anchors, pose_budget=POSE_BUDGET, max_results=MAX_CANDIDATES)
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
