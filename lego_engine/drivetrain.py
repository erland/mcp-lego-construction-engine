"""Which parts turn together with a given part: its drive train.

Rotation passes between gears in mesh, through an axle in a cross hole, along a
driving ring's ridges and into the clutch gear it is pushed into, round a
differential, through a CV joint and from a rim to its tyre. A round hole passes
nothing, so bearings and frames stay out. This says what is connected, not which
way or how fast anything turns: a differential counts as one circuit.
"""
from app.connect import SpatialHash

from . import differentials, driving_rings, gear_mesh
from .joint_graph import Graph

PAIRS = tuple(map(frozenset, (
    ('axle', 'axle_hole'),
    (driving_rings.RING, driving_rings.RAIL),
    (differentials.BEVEL, differentials.SEAT),
    ('tyre_seat', 'tyre_bore'),
)))
# The one pair of ball-like parts that passes rotation on.
CV_JOINT = frozenset({'32494.dat', '92906.dat'})
KINDS = frozenset().union(*PAIRS)


def drivable(info, teeth):
    """Whether a part could be in a drive train at all."""
    return teeth or info.name in CV_JOINT or any(c.kind in KINDS for c in info.connectors)


def chain(engine, model, instance_id):
    """The instance ids that turn with this one, itself included, in model order."""
    mechanics = engine.mechanics
    graph = Graph(engine, model)
    if instance_id not in graph.pieces:
        raise ValueError('Unknown instance')
    shapes = {key: graph._shape(key)[:2] for key in graph.pieces}
    meshes = gear_mesh.meshing(mechanics, [model.index.get(key) for key in graph.pieces])

    def passes(first, second):
        """Whether two parts that touch turn together."""
        (name, info), (other_name, other) = shapes[first], shapes[second]
        if {info.name, other.name} == CV_JOINT:
            return True
        if not (drivable(info, False) and drivable(other, False)):
            return False
        index = SpatialHash()
        index.put(mechanics.placed(second, 0, other_name, graph.pieces[second].pose))
        matched = set()
        mechanics.check(name, graph.pieces[first].pose, index, matched_pairs=matched)
        return any(frozenset((info.connectors[held].kind, other.connectors[theirs].kind)) in PAIRS
                   for _, theirs, held in matched)

    def pushed_in(first, second):
        """A driving ring in a clutch gear's dogs, which no contact records."""
        return any(driving_rings.FAMILY.grips(mechanics, shapes[a][1], graph.pieces[a].pose,
                                              shapes[b][1], graph.pieces[b].pose)
                   for a, b in ((first, second), (second, first)))

    clutching = driving_rings.RINGS | driving_rings.CLUTCHES
    clutches = [key for key in graph.pieces if shapes[key][1].name in clutching]
    found, waiting = {instance_id}, [instance_id]
    while waiting:
        key = waiting.pop()
        turning = [*meshes.get(key, ()), *(other for other in graph.links[key] if other not in found
                                           and passes(key, other))]
        if key in clutches:
            turning += [other for other in clutches if other != key and pushed_in(key, other)]
        for other in turning:
            if other not in found:
                found.add(other)
                waiting.append(other)
    return [key for key in graph.pieces if key in found]


def describe(engine, model, instance_id):
    """The chain with a count of its gears, axles and other parts."""
    graph = Graph(engine, model)
    ids = chain(engine, model, instance_id)
    toothed = gear_mesh.meshing(engine.mechanics, [model.index.get(key) for key in ids])
    gears = sum(key in toothed for key in ids)
    axles = sum(key not in toothed and any(c.kind == 'axle' for c in graph._shape(key)[1].connectors)
                for key in ids)
    return {'instance_ids': ids, 'gears': gears, 'axles': axles, 'others': len(ids) - gears - axles}
