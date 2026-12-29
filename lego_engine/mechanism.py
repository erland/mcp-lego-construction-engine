"""What a model declares about its movement: parts that stand still and parts that slide.

A sliding joint cannot be read from the contacts, since a rack may have nothing
that guides it, so it is declared with its travel. Travel is counted from where
the part was when it was declared.
"""
from dataclasses import dataclass, replace
from math import isfinite

from app.connect import Pose
from app.connect.vec import add, dot, length, scale, sub

from .joint_graph import snapped
from .linkage import Linkage
from . import telescopic

MAX_SLIDERS, MAX_TRAVEL, PLAY = 32, 1000, 1e-6


@dataclass(frozen=True)
class Slider:
    instance_id: str
    axis: tuple[float, float, float]
    low: float
    high: float
    origin: tuple[float, float, float]

    def offset(self, pose):
        return round(dot(sub(pose.translation, self.origin), self.axis), 3) + 0.0

    def data(self):
        return {'instance_id': self.instance_id, 'axis_ldraw': list(self.axis),
                'min_ldu': self.low, 'max_ldu': self.high, 'origin_ldu': list(self.origin)}

    @classmethod
    def restore(cls, row):
        return cls(row['instance_id'], tuple(row['axis_ldraw']), row['min_ldu'], row['max_ldu'],
                   tuple(row['origin_ldu']))


def _declared(fixed, sliders):
    """Both lists, or neither key when nothing is declared."""
    return {**({'fixed': fixed} if fixed else {}), **({'sliders': sliders} if sliders else {})}


def data(model):
    """The stored form."""
    return _declared(list(model.fixed), [s.data() for s in model.sliders])


def declare(model, fixed, sliders):
    """Check a new declaration; a slider kept unchanged keeps its zero point."""
    pieces = {p.id: p for p in model.pieces}
    fixed = tuple(fixed)
    if len(set(fixed)) != len(fixed) or not set(fixed) <= set(pieces):
        raise ValueError('fixed takes distinct mounted instance IDs')
    if len(sliders) > MAX_SLIDERS:
        raise ValueError(f'At most {MAX_SLIDERS} sliders')
    before = {s.instance_id: s for s in model.sliders}
    result = []
    for row in sliders:
        key, axis = row['instance_id'], tuple(float(v) for v in row['axis_ldraw'])
        low, high = float(row['min_ldu']), float(row['max_ldu'])
        if key not in pieces or key in fixed or key in {s.instance_id for s in result}:
            raise ValueError('A slider takes a mounted instance ID, once, that is not fixed')
        if not all(isfinite(v) for v in (*axis, low, high)) or length(axis) < 1e-9:
            raise ValueError('A slider needs a finite, non-zero axis_ldraw and travel')
        if not -MAX_TRAVEL <= low <= 0 <= high <= MAX_TRAVEL or low == high:
            raise ValueError('Travel is counted from where the part is: min_ldu <= 0 <= max_ldu, not both 0')
        axis = tuple(round(v / length(axis), 12) + 0.0 for v in axis)
        kept = before.get(key)
        if kept and (kept.axis, kept.low, kept.high) == (axis, low, high):
            result.append(kept)
        else:
            result.append(Slider(key, axis, low, high, tuple(pieces[key].pose.translation)))
    return fixed, tuple(result)


def describe(model):
    """What is declared about mounted parts, with where each slider stands."""
    pieces = {p.id: p for p in model.pieces}
    fixed = [key for key in model.fixed if key in pieces]
    sliders = []
    for slider in model.sliders:
        if slider.instance_id in pieces:
            row = slider.data()
            del row['origin_ldu']
            sliders.append({**row, 'offset_ldu': slider.offset(pieces[slider.instance_id].pose)})
    return _declared(fixed, sliders)


def plan_slide(engine, model, instance_id, slide_ldu):
    """Return {edits, axis, offset, carried, solved} or {reason}.

    Everything that hangs together with the sliding part goes along, up to the
    fixed parts. The sliding part may rub a fixed part, which guides it; another
    carried part that holds on to one would be torn off it. With fixed parts
    declared, a link between two balls does not carry its far end along: the
    side there turns on the fixed parts to stay a link's length away.
    """
    pieces = {p.id: p for p in model.pieces}
    slider = next((s for s in model.sliders if s.instance_id == instance_id), None)
    if instance_id not in pieces:
        raise ValueError('Unknown instance')
    if not isfinite(slide_ldu):
        raise ValueError('slide_ldu must be finite')
    if slider is None:
        linkage = Linkage(engine, model)
        if instance_id in linkage.shocks:
            return _plan_push(model, linkage, instance_id, slide_ldu)
        return {'reason': 'not_a_slider'}
    offset = slider.offset(pieces[instance_id].pose)
    target = offset + slide_ldu
    if not slider.low - PLAY <= target <= slider.high + PLAY:
        return {'reason': 'beyond_travel', 'offset_ldu': offset,
                'min_ldu': slider.low, 'max_ldu': slider.high}
    linkage = Linkage(engine, model)
    if not model.fixed:
        linkage.links = {}  # nothing for a far side to turn on: all of it goes along
    moving = linkage.body(instance_id)
    held = {key for key in moving - {instance_id}
            if any(other in model.fixed for other in linkage.graph.links[key])}
    if held:
        return {'reason': 'held_by_fixed_part',
                'held_instance_ids': [p.id for p in model.pieces if p.id in held]}
    move = scale(slider.axis, slide_ldu)
    poses = {key: snapped(Pose(pieces[key].pose.rotation, add(pieces[key].pose.translation, move)))
             for key in moving} if slide_ldu else {}
    result = _followed(model, linkage, instance_id, moving, poses)
    if 'reason' in result:
        return result
    return {**result, 'axis': slider.axis, 'offset': round(target, 3) + 0.0}


def _followed(model, linkage, instance_id, moving, poses, squeeze=None):
    """The edits for driven poses, with everything that follows them."""
    pieces = linkage.pieces
    solved, squeezed = [], {}
    if poses:
        poses, solved, squeezed = linkage.follow(poses)
        if poses is None:
            return solved
    squeezed.update(squeeze or {})
    changed = {*poses, *squeezed}
    if any(pieces[key].submodel_id for key in {*moving, *changed}):
        return {'reason': 'detach_from_submodel_first'}
    edits = {p.id: replace(p, pose=poses.get(p.id, p.pose),
                           compression=squeezed.get(p.id, p.compression))
             for p in model.pieces if p.id in changed}
    return {'edits': edits, 'solved': solved,
            'carried': [p.id for p in model.pieces if p.id in {*moving, *changed} and p.id != instance_id]}


def _plan_push(model, linkage, shock, slide_ldu):
    """Change a shock's length, keeping the end that the fixed or earlier parts hold."""
    pieces = linkage.pieces
    piece = pieces[shock]
    compression = (piece.compression or 0) - slide_ldu
    ends, travel = linkage.shocks[shock][:2], linkage.shocks[shock][2]
    if not -PLAY <= compression <= travel + PLAY:
        return {'reason': 'shock_beyond_travel', 'compression_ldu': piece.compression or 0.0,
                'max_compression_ldu': travel}
    compression = round(min(travel, max(0.0, compression)), 3) or None
    holders = [end[2] for end in ends]
    sides = [linkage.body(holder) if holder else set() for holder in holders]
    if sides[0] & sides[1]:
        return {'reason': 'joint_bridged'}
    order = {p.id: number for number, p in enumerate(model.pieces)}
    rank = [(holder is None, holder not in model.fixed and not any(
        other in model.fixed for key in side for other in linkage.graph.links[key]),
        order.get(holder, len(order))) for holder, side in zip(holders, sides)]
    still = 0 if rank[0] <= rank[1] else 1
    moving = sides[1 - still]
    held = {key for key in moving if any(other in model.fixed for other in linkage.graph.links[key])}
    holder = holders[1 - still]
    if holder in model.fixed or held:
        return {'reason': 'held_by_fixed_part',
                'held_instance_ids': [p.id for p in model.pieces if p.id in held or p.id == holder]}
    axis = piece.pose.direction((0, 1, 0))  # the way the sliding end leaves
    move = scale(axis, slide_ldu if still == 0 else -slide_ldu)
    poses = {key: snapped(Pose(pieces[key].pose.rotation, add(pieces[key].pose.translation, move)))
             for key in moving} if slide_ldu else {}
    if still == 1 and slide_ldu:  # the part's origin is on the standing side
        poses[shock] = snapped(Pose(piece.pose.rotation, add(piece.pose.translation, move)))
    # The pushed shock is placed here; the others follow the parts that moved.
    others = {key: value for key, value in linkage.shocks.items() if key != shock}
    linkage.shocks = others
    result = _followed(model, linkage, shock, moving | {shock}, poses, {shock: compression})
    if 'reason' in result:
        return result
    return {**result, 'axis': axis, 'compression': compression or 0.0}
