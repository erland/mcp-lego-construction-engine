"""Read models and search placements for the portal's manual builder.

Positions come from the ordinary placement search and are mounted with the
ordinary add_part, or, for a part placed loose, judged and mounted by build_step,
so this module adds no mechanical rules of its own.
"""
from collections import OrderedDict
from dataclasses import replace
from math import isfinite
import struct
from weakref import WeakKeyDictionary

from app.connect import Pose, SpatialHash
from app.connect.spatial import placed_box
from app.mesh.flatten import part_mesh
import numpy as np

from . import drivetrain, gear_mesh, mechanism, model_edits, model_turn, motion, placement_search, swing
from .joint_graph import Graph
from .model_frame import AXES as FRAME_AXES
from .part_transform import PartReplacement
from .placement_search import SearchOptions
from .placement_validation import PlacementFilter, PositionPreference
from .preview import preview_snapshot, rigid_rows

# A step or click only looks at a small box, so these can exceed the MCP limits.
MAX_CANDIDATES = 256
POSE_BUDGET = 384
# High enough to rank every proposal around a point, also on a large baseplate.
PROPOSAL_BUDGET = 1_000_000
# Margins around the clicked point, added to the moving part's own extent.
SIDE_MARGIN = 30
HEIGHT_MARGIN = 32
# Steps beside each other try mostly the same poses; keep what was found for
# the last few parts and revisions.
CACHED_SEARCHES = 8
# A drag only wants the nearest place; a few more in case what follows does not fit.
DRAG_PLACES = 4
_checked = WeakKeyDictionary()  # engine -> {what was searched: {pose: result}}


def _checks(engine, *key):
    """Earlier check results for the same moving part and mounted pieces."""
    cache = _checked.setdefault(engine, OrderedDict())
    found = cache.setdefault(key, {})
    cache.move_to_end(key)
    while len(cache) > CACHED_SEARCHES:
        cache.popitem(last=False)
    return found


def _bounds(engine, ldraw_id):
    info = engine.mechanics.info(ldraw_id)
    if info.shape.bounds is None:
        raise ValueError('Part has no usable geometry')
    return info.shape.bounds


def state(engine, model_id, *, owner):
    """Instance poses only; geometry is fetched once per part and colour."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        meshes = gear_mesh.meshing(engine.mechanics, [model.index.get(p.id) for p in model.pieces])
        pieces = []
        for p in model.pieces:
            ldraw_id = engine._catalog_part(model, p.part_id).ldraw_id
            # A posed one-piece joint or pushed-together shock is drawn as its parts.
            halves = rigid_rows(engine, {'ldraw_id': ldraw_id, 'position_ldu': p.pose.translation,
                                         'rotation_ldraw': p.pose.rotation, 'joint_angle_deg': p.joint_angle,
                                         'compression_ldu': p.compression, 'bend_deg': p.bend})
            geometry_id = engine._inventory_rules.geometry_id(model, p.part_id)
            info = model.index.get(p.id).info
            telescope = engine.mechanics.telescope(geometry_id)
            posable = ({'shock': {'compression': p.compression or 0, 'travel': telescope.travel}} if telescope
                       else {'bend': list(p.bend or (0, 0))} if engine.mechanics.universal_joint(geometry_id)
                       else {})
            pieces.extend({'id': p.id, 'part_id': p.part_id, 'color': p.color, 'ldraw_id': ldraw_id,
                           'mesh': half['ldraw_id'] if p.joint_angle or p.compression or p.bend else p.part_id,
                           'position': half['position_ldu'], 'rotation': half['rotation_ldraw'],
                           **({'loose': True} if p.loose else {}), **posable,
                           **({'meshes_with': meshes[p.id]} if p.id in meshes else {}),
                           **({'drivable': True} if drivetrain.drivable(info, p.id in meshes) else {})}
                          for half in halves)
        # Where the model's front faces; LDraw models face -Z unless a frame says otherwise.
        frame = model.reference_frame
        front = FRAME_AXES[frame.forward] if frame else (0, 0, -1)
        return {'revision': model.revision, 'pieces': pieces, 'front': front,
                'mechanism': mechanism.describe(model)}


AXES = {'x': (1, 0, 0), 'y': (0, 1, 0), 'z': (0, 0, 1)}
REFUSALS = {
    'collision': 'Något är i vägen i den vinkeln.',
    'joint_angle_blocked': 'Ledens halvor tar emot i den vinkeln.',
    'shock_beyond_travel': 'Stötdämparen räcker inte så långt.',
    'no_free_contact': 'Leden eller en del tappar fästet i den vinkeln.',
    'joint_bridged': 'Något annat håller ihop delarna på båda sidor om leden.',
    'fixed_part_would_move': 'Vridningen skulle flytta en del som är fast.',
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


SLIDE_REFUSALS = {
    'beyond_travel': 'Delen har nått slutet av sin bana.',
    'collision': 'Något är i vägen.',
    'no_free_contact': 'En del skulle tappa fästet.',
    'held_by_fixed_part': 'Något som följer med sitter fast i en del som står still.',
    'link_cannot_follow': 'En länk kan inte följa med.',
    'link_side_locked': 'Sidan vid en länks andra ände kan inte vridas.',
    'link_end_is_fixed': 'En länks andra ände står still och länken räcker inte.',
    'shock_beyond_travel': 'Stötdämparen räcker inte så långt.',
    'fixed_part_would_move': 'Rörelsen skulle flytta en del som står still.',
    'not_a_slider': 'Delen är inte angiven som glidande.',
    'joint_bridged': 'Sidorna sitter ihop på annat håll också.',
    'detach_from_submodel_first': 'Lossa delen från delmodellen först.',
}


def declare(engine, model_id, expected_revision, instance_id, *, fixed=False, slider=None, owner):
    """Say that one part stands still, slides, or neither; the others keep what they have."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        mounted = {p.id for p in model.pieces}
        if instance_id not in mounted:
            raise ValueError('Unknown instance')
        still = [key for key in model.fixed if key in mounted and key != instance_id]
        sliders = [s.data() for s in model.sliders
                   if s.instance_id in mounted and s.instance_id != instance_id]
        if fixed:
            still.append(instance_id)
        if slider is not None:
            _finite(slider['axis_ldraw'], 3)
            _finite((slider['min_ldu'], slider['max_ldu']), 2)
            sliders.append({'instance_id': instance_id, **slider})
        return engine.set_mechanism(model_id, expected_revision, still, sliders, owner=owner)


def slide(engine, model_id, expected_revision, instance_id, amount, *, owner):
    """Move a sliding part, with whatever follows it."""
    _finite((amount,), 1)
    result = engine.swing_parts(model_id, expected_revision, instance_id, slide_ldu=amount, owner=owner)
    if not result['valid']:
        reason = result['diagnostic'].get('reason')
        raise ValueError(SLIDE_REFUSALS.get(reason, f'Delen kan inte skjutas så ({reason}).'))
    return result


BEND_REFUSALS = {
    **SLIDE_REFUSALS,
    'joint_bend_too_large': 'Knuten kan inte vinklas mer än 45° mellan axlarna.',
    'unsupported_joint_attachment': 'Något sitter över knutens båda ändar.',
}


def bend(engine, model_id, expected_revision, instance_id, angles, *, owner):
    """Bend a mounted universal joint; what is on its far end follows."""
    _finite(angles, 2)
    result = engine.set_joint_angle(model_id, expected_revision, instance_id, bend_deg=list(angles),
                                    owner=owner)
    if not result['valid']:
        reason = result['diagnostic'].get('reason')
        raise ValueError(BEND_REFUSALS.get(reason, f'Knuten kan inte vinklas så ({reason}).'))
    return result


AIM_REFUSALS = {
    **BEND_REFUSALS,
    'no_hole_points_at_joint': 'Den delen har inget hål som pekar mot knuten.',
    'not_a_universal_joint': 'Bara en universalknut kan riktas.',
    'already_connected': 'Delarna sitter redan ihop.',
}


def aim(engine, model_id, expected_revision, instance_id, target_id, *, owner):
    """Bend a joint towards another joint or a hole; say which axles then reach."""
    result = engine.set_joint_angle(model_id, expected_revision, instance_id,
                                    aim_instance_id=target_id, owner=owner)
    if not result['valid']:
        diagnostic = result['diagnostic']
        reason = diagnostic.get('reason')
        if reason == 'joint_bend_too_large' and 'needed_deg' in diagnostic:
            raise ValueError(f'Det kräver {diagnostic["needed_deg"]:g}°, men knuten klarar högst 45°.')
        raise ValueError(AIM_REFUSALS.get(reason, f'Knuten kan inte riktas dit ({reason}).'))
    return {'revision': result['revision'], 'distance': result['distance_ldu'],
            'axles': [{'part_id': a['part_id'], 'studs': a['length_studs'], 'placement': a['placement_id']}
                      for a in result.get('axles', [])]}


def drive(engine, model_id, instance_id, *, owner):
    """The parts that turn with one, for highlighting them."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        return drivetrain.describe(engine, model, instance_id)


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


def _drawn_parts(engine, model):
    """What the model's parts are drawn as when posed: rods and springs no catalog lists."""
    drawn = set()
    for p in model.pieces:
        telescope = engine.mechanics.telescope(engine._inventory_rules.geometry_id(model, p.part_id))
        compression = p.compression or (telescope.travel if telescope else 0)
        if p.joint_angle or compression or p.bend:
            drawn.update(row['ldraw_id'] for row in _halves(engine, model, p, p.pose, compression))
    return drawn


def _halves(engine, model, piece, pose, compression):
    """The rows one mounted part is drawn as at a pose."""
    return rigid_rows(engine, {
        'ldraw_id': engine._catalog_part(model, piece.part_id).ldraw_id,
        'position_ldu': pose.translation, 'rotation_ldraw': pose.rotation,
        'joint_angle_deg': piece.joint_angle, 'compression_ldu': compression, 'bend_deg': piece.bend})


DRIVE_REFUSALS = {
    'nothing_stands_still': 'Välj först vad som står still.',
    'part_is_fixed': 'Delen står still. Dra i en annan del.',
    'cannot_drive_a_shock_absorber': 'Dra i armen som stötdämparen sitter på i stället.',
    'no_joint': 'Delen har ingen led att vrida kring.',
    'several_joints': ('Delen kan röras på flera sätt. Peka på en färgad axel för att se vad som då rör sig '
                       'och klicka för att välja. En dubbelpil skjuter längs axeln. På pekskärm: tryck en gång '
                       'för att se och en gång till för att välja.'),
    'mechanism_locked': 'Delen går inte att vrida: den sitter fast i alla sina leder.',
    'too_many_parts': 'Modellen har för många delar för att testköras.',
}
STOPS = {'collision': 'delar tar i varandra', 'shock_beyond_travel': 'stötdämparen räcker inte längre',
         'mechanism_locked': 'leden tar emot', 'gears_locked': 'kugghjulen sitter fast i varandra',
         'off_the_rack': 'drevet lämnar kuggstången',
         'slider_at_end': 'glidleden är i ändläget', 'off_the_axle': 'delen lämnar axeln'}


# Degrees answered at once each way, so that the movement starts soon, and then per continuation.
FIRST_TURN = 30.0
CARRIED_TURN = 45.0


def sweep(engine, model_id, expected_revision, piece, *, line=None, fixed=(), resume=None, backward=False,
          along=False, owner):
    """Everything a model does as one of its joints is driven, ready to draw. Nothing is saved.

    resume carries a turning joint on past where an earlier answer ended, forward or backward.
    """
    with engine.lock:
        to = None if resume is None else resume['value'] + (-CARRIED_TURN if backward else CARRIED_TURN)
        found = motion.drive(engine, model_id, expected_revision, piece, to, line=line,
                             fixed=list(fixed), resume=resume, owner=owner, reach=FIRST_TURN, along=along)
        refusal = found.get('diagnostic')
        if refusal:
            return {'refused': refusal['reason'], 'message': DRIVE_REFUSALS.get(refusal['reason'], refusal['reason']),
                    'choices': refusal.get('choices', [])}
        model = engine._model(model_id, owner=owner)
        pieces = {p.id: p for p in model.pieces}
        frames = []
        for frame in found['frames']:
            rows = {}
            for key, values in frame['poses'].items():
                mounted = pieces[key]
                pose = Pose.from_ldraw(values[:3], values[3:])
                compression = frame.get('compression_ldu', {}).get(key, mounted.compression)
                split = mounted.joint_angle or compression or mounted.bend
                rows[key] = [{'mesh': half['ldraw_id'] if split else mounted.part_id,
                              'position': half['position_ldu'], 'rotation': half['rotation_ldraw']}
                             for half in _halves(engine, model, mounted, pose, compression)]
            frames.append({'value': frame['value'], 'pieces': rows})
        def described(stop):
            return {'message': STOPS.get(stop['reason'], stop['reason']), 'instance_ids': stop['instance_ids']}

        answer = {'drive': found['drive'], 'frames': frames}
        if resume is None:
            return {**answer, 'start': found['start'], 'resume': found['resume'],
                    'stopped': {side: described(stop) for side, stop in found['stopped'].items() if stop}}
        side = 'backward' if backward else 'forward'
        if backward:  # Frames always run towards rising values.
            frames.reverse()
        return {**answer, 'resume': {side: found['resume']},
                'stopped': {side: described(found['stopped'])} if found['stopped'] else {}}


def geometry(engine, model_id, part_id, color, *, owner):
    """One part at the origin: the binary preview format, then its edge lines.

    The lines are a count of end points followed by their float32 coordinates.
    """
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        part = engine._catalog_part(model, part_id)
        if part is None and part_id not in _drawn_parts(engine, model):
            raise ValueError('Unknown or unsupported catalog part')
        engine._validate_color(color)
        ldraw_id = part.ldraw_id if part else part_id
    piece = {'ldraw_id': ldraw_id, 'color': color, 'position_ldu': (0, 0, 0),
             'rotation_ldraw': (1, 0, 0, 0, 1, 0, 0, 0, 1)}
    body = preview_snapshot(engine, {'pieces': [piece]})
    # LDraw's drawn edges show studs and tubes also seen straight from above or below.
    edges = np.asarray(part_mesh(engine.mechanics.library, ldraw_id).edges, dtype='<f4').reshape(-1, 3)
    return body + struct.pack('<I', len(edges)) + edges.tobytes()


class _Nearest:
    """Enough places turned as the dragged part is."""

    def __init__(self, rotation):
        self.rotation, self.found, self.met = rotation, 0, False

    def __call__(self, pose):
        self.found += all(abs(a - b) < 1e-3 for a, b in zip(pose.rotation, self.rotation))
        self.met = self.found >= DRAG_PLACES
        return self.met


def placements(engine, model_id, expected_revision, part_id, color, point, *, rotation=None, owner):
    """Verified placements whose origin lies in a box around an LDraw point.

    With a rotation, as for a dragged part, only the nearest places are sought.
    """
    _finite(point, 3)
    if rotation is not None:
        _finite(rotation, 9)
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        engine._inventory_rules.part(model, part_id, color)
        checks = _checks(engine, model_id, model.revision, part_id)
        return _around(engine, model_id, model, part_id, color, point, checks, rotation)


def _finite(values, count):
    if len(values) != count or not all(map(isfinite, values)) or any(abs(v) > 1e6 for v in values):
        raise ValueError(f'Expected {count} finite numbers')


def _around(engine, model_id, model, part_id, color, point, checks, rotation=None):
        """Search a held model near a point."""
        low, high = _bounds(engine, engine._geometry_id(model, part_id))
        side = max(abs(low[0]), abs(high[0]), abs(low[2]), abs(high[2]))
        horizontal = side + SIDE_MARGIN
        vertical = high[1] - low[1] + HEIGHT_MARGIN
        reach = (horizontal, vertical, horizontal)
        box = (tuple(v - r for v, r in zip(point, reach)), tuple(v + r for v, r in zip(point, reach)))
        # Only parts that a placement inside the box could touch can anchor it.
        anchors = model.index.placements_near(box, margin=side + HEIGHT_MARGIN)
        nearest = None if rotation is None else _Nearest(rotation)
        result = placement_search.search(
            engine, model_id, model, part_id, color, limit=MAX_CANDIDATES,
            # Check the places closest to the point first: in a dense model the
            # budget would otherwise run out before reaching them.
            options=SearchOptions(placement_filter=PlacementFilter(bounds_ldu=box),
                                  position_preference=PositionPreference(raw=tuple(point))),
            proposal_budget=PROPOSAL_BUDGET,
            anchors_override=anchors, pose_budget=POSE_BUDGET, max_results=MAX_CANDIDATES, checks=checks,
            prune=True, enough=nearest)
        rows = []
        for row in result['candidates']:
            pose = model.candidates[row['placement_id']].pose
            lower, upper = placed_box(pose, (low, high))
            rows.append({'id': row['placement_id'], 'position': pose.translation, 'rotation': pose.rotation,
                         'center': [(a + b) / 2 for a, b in zip(lower, upper)]})
        response = {'revision': model.revision, 'candidates': rows, 'complete': result.get('complete', False)}
        if 'inventory' in result or result.get('diagnostic') == 'insufficient_inventory':
            response['reason'] = 'inventory'
        if nearest is not None and nearest.met:
            response['partial'] = True  # There may be places farther away.
        return response


def _upright(rotation):
    """Refuse a matrix that would mirror or shear a part."""
    _finite(rotation, 9)
    rows = [rotation[i:i + 3] for i in (0, 3, 6)]
    square = all(abs(sum(a * b for a, b in zip(x, y)) - (i == j)) < 1e-4
                 for i, x in enumerate(rows) for j, y in enumerate(rows))
    a, b, c = rows
    mirrored = sum(a[i] * (b[(i + 1) % 3] * c[(i + 2) % 3] - b[(i + 2) % 3] * c[(i + 1) % 3])
                   for i in range(3)) < 0
    if not square or mirrored:
        raise ValueError('Invalid rotation')


LOOSE_REFUSALS = {
    'collision': 'Något är i vägen.',
    'collision_unknown': 'Krockkontrollen kan inte avgöra om delen får plats där.',
    'insufficient_inventory': 'Delen är slut i dellistan.',
}


def place_loose(engine, model_id, expected_revision, part_id, color, position, rotation, *,
                dry_run=False, owner):
    """Put a part where the user says without it having to touch anything.

    The engine still refuses collisions and parts that are not in the list.
    """
    _finite(position, 3)
    _upright(rotation)
    with engine.lock:
        if not engine._registry.get(model_id, expected_revision, owner=owner).pieces:
            raise ValueError('Montera den första delen innan du placerar löst.')
        result = engine.build_step(model_id, expected_revision, [
            {'ref': 'part', 'part_id': part_id, 'color': color, 'position_ldu': list(position),
             'rotation_ldraw': list(rotation), 'loose': True}], dry_run=dry_run, owner=owner)
    if not result['valid']:
        reason = result['diagnostic'].get('reason')
        raise ValueError(LOOSE_REFUSALS.get(reason, f'Delen kan inte placeras så ({reason}).'))
    return result


def _lifted(model, instance_id, alone):
    """The part, what follows it and the model that stays put."""
    piece = next((p for p in model.pieces if p.id == instance_id), None)
    if piece is None:
        raise ValueError('Unknown instance')
    carried = [] if alone else model_edits.carried_by(model, instance_id)
    if any(p.submodel_id for p in model.pieces if p.id == instance_id or p.id in carried):
        raise ValueError(REFUSALS['detach_from_submodel_first'])
    if piece.compression:
        raise ValueError('Fäll ut stötdämparen innan den flyttas.')
    if piece.bend:
        raise ValueError('Räta ut universalknuten innan den flyttas.')
    if piece.joint_angle:
        raise ValueError('Vrid tillbaka leden till rakt läge innan delen flyttas.')
    staying = [p for p in model.pieces if p.id != instance_id and p.id not in carried]
    return piece, carried, staying


def move_placements(engine, model_id, expected_revision, instance_id, point, *, alone=False,
                    rotation=None, owner):
    """Where a mounted part could go instead, near an LDraw point."""
    _finite(point, 3)
    if rotation is not None:
        _finite(rotation, 9)
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        piece, _, staying = _lifted(model, instance_id, alone)
        if not staying:
            raise ValueError('Det finns ingen annan del att fästa den mot.')
        index = SpatialHash()
        for order, other in enumerate(staying):
            index.put(engine.mechanics.placed(
                other.id, order, engine._inventory_rules.piece_geometry(model, other), other.pose))
        without = replace(model, pieces=staying, index=index, candidates={})
        checks = _checks(engine, model_id, model.revision, piece.part_id, instance_id, alone)
        return _around(engine, model_id, without, piece.part_id, piece.color, point, checks, rotation)


def move(engine, model_id, expected_revision, instance_id, position, rotation, *, alone=False,
         dry_run=False, owner):
    _finite(position, 3)
    _upright(rotation)
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        _lifted(model, instance_id, alone)
        result = engine.move_part(model_id, expected_revision, instance_id,
                                  Pose.from_ldraw(position, rotation), alone=alone,
                                  dry_run=dry_run, owner=owner)
    if not result['valid']:
        raise ValueError('Delarna kan inte sitta så: något krockar eller skulle hamna i luften.')
    return result


def seed(engine, model_id, expected_revision, part_id, color, *, owner):
    """Mount the first part, a studless beam on its side rather than lying flat."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        engine._inventory_rules.part(model, part_id, color)
        info = engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id))
        return engine.seed_part(model_id, expected_revision, part_id, color, owner=owner,
                                pose=model_turn.standing(info))


def turn_model(engine, model_id, expected_revision, rotation, *, owner):
    _upright(rotation)
    result = model_turn.turn(engine, model_id, expected_revision, rotation, owner=owner)
    if not result['valid']:
        reason = result['diagnostic']['reason']
        raise ValueError(REFUSALS.get(reason, 'Modellen ryms inte så inom byggytan.'))
    return result


def joint_partners(engine, model_id, instance_id, *, owner):
    """What a mounted part can be turned about: its own joint, or a neighbour."""
    with engine.lock:
        model = engine._model(model_id, owner=owner)
        graph = Graph(engine, model)
        if instance_id not in graph.pieces:
            raise ValueError('Unknown instance')
        found = [{'id': instance_id, 'ball': False}] if graph.joint(instance_id) else []
        first = model.pieces[0].id
        for other in sorted(graph.links[instance_id]):
            plan = swing.plan(engine, model, instance_id, other, 0)
            reason = plan.get('reason')
            # The marked part turns; a joint that would instead swing the part
            # first mounted, and with it the model, is not offered.
            if (reason in (None, 'ball_joint_needs_axis')
                    and not {first, *model.fixed} & {instance_id, *plan.get('carried', ())}):
                found.append({'id': other, 'ball': reason is not None})
        return {'joints': found, 'carried': model_edits.carried_by(model, instance_id)}


def colours(engine):
    swatches = engine.mechanics.library.colours().swatches()
    return [{'code': c.code, 'name': c.label, 'hex': c.value}
            for c in sorted(swatches, key=lambda c: c.code)]
