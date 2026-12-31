"""Test drive a model: where every part stands as one joint is moved.

Bodies and joints come from the model's verified contacts: the connector mate
says what may move. Nothing is changed or saved.
"""
from math import dist

import numpy as np

from app.connect import Pose, SpatialHash
from app.connect.spatial import placed_box

from . import axle_engagement, axle_slide, driving_rings, engine_cylinders, gear_mesh, linkage
from .joint_graph import Graph, on_line, snapped
from .motion_solver import GRIP, GROUND, TOLERANCE, Joint, Mesh, Rail, Reach, Side, State, solve

# The largest step of the driven joint between two frames.
TURN_STEP, SLIDE_STEP = 5.0, 2.0
MAX_TURN, MAX_PIECES = 360.0, 250
# How far a whole sweep turns a joint each way.
SWEEP_TURN = 180.0
# How far a joint further in must take a part, turned one step, to be offered for it.
CARRIED = 1.0
# A part is offered to be slid along an axle only with this much free way, and never further.
FREE_WAY, FARTHEST = 10.0, 1000.0
# Collisions are looked for in every third step, and in those between when one is found.
COLLISION_STRIDE = 3
# How far into a round hole an axle tip is held well enough to turn there.
BEARING = 10.0
# How far a drawn axis runs past the parts that turn about it.
AXIS_MARGIN = 40.0
# How alike two axes must leave the parts to count as one movement: LDU and matrix entries.
SAME_PLACE, SAME_TURN = 1.0, .05


def _freedom(first, second, mate):
    """What one mated connector pair leaves free: None, 'hinge', 'ball' or 'slide'."""
    kinds = {first.kind, second.kind}
    if engine_cylinders.BORE in kinds:
        return 'slide'
    motion = mate.freedom.motion
    if motion == 'ball':
        return 'ball'
    if motion == 'hinge':
        # A driving ring turns with its joiner, along whose ridges it slides.
        return None if driving_rings.RING in kinds else 'hinge'
    # A stud, a cross hole or a tyre holds; a bar clicked into a socket turns.
    return 'hinge' if 'bar_socket' in kinds else None


def _meet(first, second):
    if first is None or second is None:
        return True
    return all(first[0][i] <= second[1][i] + 1 and second[0][i] <= first[1][i] + 1 for i in range(3))


class Mechanism:
    def __init__(self, engine, model, fixed, sliders):
        self.engine, self.model, self.fixed = engine, model, set(fixed)
        self.graph = Graph(engine, model)
        self.pieces = self.graph.pieces
        self.links = linkage.Linkage(engine, model, self.graph)
        self.shocks = self.links.shocks
        parent = {key: key for key in self.pieces if key not in self.shocks}

        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        loose = []  # (kind, first piece, second piece, connector, connector)
        self.found = {}  # Pair of pieces to what they mate by.
        for first in parent:
            for second in self.graph.links[first]:
                if second not in parent or second < first:
                    continue
                found = self.found[first, second] = self._mates(first, second)
                if not found or any(kind is None for kind, *_ in found):
                    parent[find(first)] = find(second)
                else:
                    loose.extend((kind, first, second, a, b) for kind, a, b in found)
        loose.extend(self._tips(parent))
        # A driving ring pushed into a clutch gear turns it, which no contact records.
        clutches = [key for key in parent
                    if self.graph._shape(key)[1].name in driving_rings.RINGS | driving_rings.CLUTCHES]
        for first in clutches:
            for second in clutches:
                if first != second and driving_rings.FAMILY.grips(
                        engine.mechanics, self.graph._shape(first)[1], self.pieces[first].pose,
                        self.graph._shape(second)[1], self.pieces[second].pose):
                    parent[find(first)] = find(second)
        sliding = {s.instance_id for s in sliders}

        def stiffen():
            """Join two bodies held by hinges on different lines: neither can turn about the other.

            A hinge may run through a pin or axle between them, which stays a
            body of its own and may still spin.
            """
            ground, rails = ({find(key) for key in keys if key in parent} for keys in (fixed, sliding))

            def name(key):
                return 'ground' if find(key) in ground else find(key)

            def same(line, other):
                return on_line(line[0], line[1], other)

            direct = {}  # Body to the hinge lines it has: (other body, line).
            for kind, first, second, a, b in loose:
                x, y = name(first), name(second)
                if kind != 'hinge' or x == y or find(first) in rails or find(second) in rails:
                    continue
                pose = self.pieces[second].pose
                line = (pose.point(b.position), pose.direction(b.axis), False)
                direct.setdefault(x, []).append((y, line))
                direct.setdefault(y, []).append((x, line))
            held = {}  # Pair of bodies to the first hinge line between them.
            for body, joints in direct.items():
                through = [(frozenset((x, y)), line) for number, (x, line) in enumerate(joints)
                           for y, other in joints[number + 1:] if x != y and same(line, other)]
                for pair, line in [(frozenset((body, x)), line) for x, line in joints] + through:
                    if not same(line, held.setdefault(pair, line)):
                        first, second = (next(iter(ground)) if key == 'ground' else key for key in pair)
                        parent[find(first)] = find(second)
                        return True
            return False

        while stiffen():
            pass
        ground = {find(key) for key in fixed}
        rails = {find(s.instance_id): s for s in sliders if s.instance_id in parent}
        roots = sorted({find(key) for key in parent})
        self.body = {key: GROUND if find(key) in ground else roots.index(find(key)) for key in parent}
        self.rails = {roots.index(root): s for root, s in rails.items() if root not in ground}
        self.joints = []  # (Joint in body numbers, first piece, second piece)
        for kind, first, second, a, b in loose:
            x, y = self.body[first], self.body[second]
            # A declared slider runs on its axis, not on whatever it rests against.
            if x == y or (GROUND in (x, y) and (x in self.rails or y in self.rails)):
                continue
            pose, other = self.pieces[first].pose, self.pieces[second].pose
            if kind == 'slide':
                if b.kind == engine_cylinders.BORE:  # The cylinder comes first.
                    x, y, first, second, pose, other, a, b = y, x, second, first, other, pose, b, a
                self.joints.append((Joint('slide', x, y, pose.point(a.position), pose.direction(a.axis),
                                          other=other.point(b.position), low=0, high=a.length),
                                    first, second))
            else:
                gripping = 'pin_friction' in (a.kind, b.kind)
                self.joints.append((Joint(kind, x, y, other.point(b.position), other.direction(b.axis),
                                          grip=GRIP if gripping else 1.0), first, second))

        self.meshes = self._meshes()  # (Mesh in body numbers, first piece, second piece)

    def mates(self, first, second):
        """What two pieces mate by, as (freedom, connector of first, connector of second)."""
        if (first, second) in self.found:
            return self.found[first, second]
        return [(kind, b, a) for kind, a, b in self.found.get((second, first), ())]

    def _tips(self, parts):
        """Axle ends far enough into a round hole to turn in it, though too short to be held.

        Construction asks for more before it counts the hole as filled, but
        without this bearing an axle ending there would drift in the test drive.
        """
        placed = {key: [(c, c.placed(self.pieces[key].pose)) for c in self.graph._shape(key)[1].connectors
                        if c.kind in ('axle', 'pin_hole')] for key in parts}
        found = []
        for first, shafts in placed.items():
            for second, holes in placed.items():
                if first == second or second in self.graph.links[first]:
                    continue
                for a, shaft in shafts:
                    for b, hole in holes:
                        if (shaft.kind, hole.kind) != ('axle', 'pin_hole'):
                            continue
                        if any(high - low >= BEARING - .001
                               for low, high in axle_engagement._filled(hole, [shaft])):
                            found.append(('hinge', first, second, a, b))
        return found

    def _meshes(self):
        """The teeth that push each other, between parts of different bodies."""
        toothed = [(key, wheel) for key in self.body
                   for wheel in gear_mesh.wheels(self.engine.mechanics, self.graph._shape(key)[1],
                                                 self.pieces[key].pose)]
        found = []
        for number, (key, wheel) in enumerate(toothed):
            for other, partner in toothed[number + 1:]:
                if (self.body[key] == self.body[other] or not gear_mesh.in_mesh(wheel, partner)):
                    continue
                # A gear comes first; a rack or worm it meshes with second.
                pair = ((key, wheel), (other, partner))
                if isinstance(wheel, gear_mesh.Rack) or getattr(wheel, 'worm', False):
                    pair = pair[::-1]
                (first, gear), (second, against) = pair
                if isinstance(gear, gear_mesh.Rack) or gear.worm:
                    continue
                point, direction = gear_mesh.touching(gear, against)
                frame = self._carrier(self.body[first], gear, self.body[second], against)
                sides = [self._side(self.body[first], gear, point, direction)]
                if isinstance(against, gear_mesh.Rack):
                    sides.append(Side(self.body[second], point))
                elif against.worm:
                    # A right-hand thread moves back along the axle it turns forward about.
                    sides.append(Side(self.body[second], against.centre, against.axis,
                                      -gear_mesh.PITCH_PER_TOOTH, relative=True))
                else:
                    sides.append(self._side(self.body[second], against, point, direction))
                found.append((Mesh(frame, direction, *sides), first, second))
        return found

    def _carrier(self, body, gear, other, against):
        """The body that keeps both sides of a mesh in place, so the contact turns with it."""
        def holders(body, wheel):
            if isinstance(wheel, gear_mesh.Rack):
                return set()
            return {joint.b if joint.a == body else joint.a for joint, *_ in self.joints
                    if body in (joint.a, joint.b) and on_line(wheel.centre, wheel.axis,
                                                              (joint.point, joint.axis, False))}

        first, second = holders(body, gear), holders(other, against)
        # A differential's case carries its pinions; the axles also turn in the frame.
        return next(iter(sorted(first & second, reverse=True) or sorted(first, reverse=True)), GROUND)

    @staticmethod
    def _side(body, wheel, point, direction):
        along = np.dot(np.subtract(point, wheel.centre), wheel.axis)
        centre = np.add(wheel.centre, along * np.asarray(wheel.axis))
        lever = float(np.dot(direction, np.cross(wheel.axis, np.subtract(point, centre))))
        return Side(body, tuple(centre.tolist()), tuple(wheel.axis), lever)

    def _mates(self, first, second):
        """(freedom, connector of first, connector of second) for each mated pair."""
        mechanics, graph = self.engine.mechanics, self.graph
        name, info, _ = graph._shape(first)
        other_name, other, _ = graph._shape(second)
        index = SpatialHash()
        index.put(mechanics.placed(second, 0, other_name, self.pieces[second].pose))
        matched = set()
        pose = self.pieces[first].pose
        mechanics.check(name, pose, index, matched_pairs=matched)
        found = []
        for _, theirs, held in sorted(matched):
            a, b = info.connectors[held], other.connectors[theirs]
            mate = mechanics.service.registry.mate(a.placed(pose), b.placed(self.pieces[second].pose))
            if mate is not None:
                found.append((_freedom(a, b, mate), a, b))
        return found

    def neighbours(self, body):
        """Bodies joined to one, through joints or shocks, never through the ground."""
        found = set()
        for joint, *_ in self.joints:
            if body in (joint.a, joint.b):
                found.add(joint.b if joint.a == body else joint.a)
        for mesh, *_ in self.meshes:
            ends = (mesh.first.body, mesh.second.body)
            if body in ends:
                found.update((*ends, mesh.frame))
        for (_, _, first, _), (_, _, second, _), _ in self.shocks.values():
            if first and second and body in (self.body[first], self.body[second]):
                found.update((self.body[first], self.body[second]))
        return found - {body, GROUND}

    def _grounded(self, body, joint):
        """Whether a body stands on the ground about the joint's line, or is it."""
        return body == GROUND or any(
            {other.a, other.b} == {body, GROUND}
            and on_line(joint.point, joint.axis, (other.point, other.axis, other.kind == 'ball'))
            for other, *_ in self.joints)

    def carriers(self, body, taken):
        """Joints on the ground, other than the part's own, that might carry its body.

        One per line, none of them on a line in taken: (joint from the ground to
        the body it turns, the part of that body).
        """
        lines, found = [(joint.point, joint.axis) for joint in taken], []
        for joint, first, second in self.joints:
            if joint.kind != 'hinge':
                continue
            for reference, moving, part in ((joint.a, joint.b, second), (joint.b, joint.a, first)):
                if moving in (GROUND, body) or not self._grounded(reference, joint):
                    continue
                if any(on_line(joint.point, joint.axis, (point, axis, False)) for point, axis in lines):
                    continue
                lines.append((joint.point, joint.axis))
                found.append((Joint('hinge', GROUND, moving, joint.point, joint.axis), part))
        return found

    def choose(self, instance_id, on_instance_id, line=None):
        """What to drive for a part, or a refusal.

        Returns ('slide', body) or ('turn', Joint from the reference to the
        driven body). The reference is the ground where the line reaches it,
        also through a pin or axle that is a body of its own. line, a point and
        a direction, names one of the axes of a part that has several.
        """
        if instance_id not in self.body:
            return None, {'reason': 'cannot_drive_a_shock_absorber'}
        body = self.body[instance_id]
        if body == GROUND:
            return None, {'reason': 'part_is_fixed'}
        if body in self.rails and on_instance_id is None:
            return ('slide', body), None
        near = []  # (joint, the other body, the other part)
        for joint, first, second in self.joints:
            if body in (joint.a, joint.b) and joint.kind == 'hinge':
                near.append((joint, joint.b, second) if joint.a == body else (joint, joint.a, first))
        if on_instance_id is not None:
            held = self.body.get(on_instance_id)
            near = [row for row in near if row[1] == held]
        else:
            near = [row for row in near if self._grounded(row[1], row[0])] or near
        lines = []
        for row in near:
            joint = row[0]
            if not any(on_line(joint.point, joint.axis, (other.point, other.axis, False))
                       for other, *_ in lines):
                lines.append(row)
        turns = []
        for joint, other, _ in lines:
            if on_instance_id is None and self._grounded(other, joint):
                other = GROUND
            turns.append(Joint('hinge', other, body, joint.point, joint.axis))
        carried = [] if on_instance_id is not None else self.carriers(body, turns)

        def along(joint):
            return on_line(line[:3], line[3:], (joint.point, joint.axis, False))

        if line is not None:
            turns = [joint for joint in turns if along(joint)]
            carried = [row for row in carried if along(row[0])]
            if not turns and carried:
                return ('turn', carried[0][0]), None
            carried = []
        if not turns and not carried:
            return None, {'reason': 'no_joint'}
        if len(turns) > 1 or carried:
            held = {row[2] for row in lines} | {part for _, part in carried}
            return None, {'reason': 'several_joints', 'on_instance_ids': sorted(held), 'joints': turns,
                          'carried': [joint for joint, _ in carried]}
        return ('turn', turns[0]), None

    def reachable(self, instance_id, kind, target):
        """The bodies a drive of this part can reach."""
        start = self.body[instance_id]
        found, waiting = {start}, [start]
        while waiting:
            for other in self.neighbours(waiting.pop()):
                if other not in found:
                    found.add(other)
                    waiting.append(other)
        if kind == 'turn' and target.a != GROUND:
            found.add(target.a)
        return sorted(found)


def _axes(engine, model, mechanism, instance_id, refusal, slides=()):
    """Which of a part's axes can be turned, and what each of them moves.

    Each is tried a little way both ways, without looking for collisions. One
    that works alone is chosen; several are offered, each with the parts that
    move and the stretch of the axis that runs past them. A joint further in is
    one of them only if it takes the part itself somewhere else.
    """
    choices, runs = [], {}
    body, centre = mechanism.body[instance_id], np.asarray(mechanism.pieces[instance_id].pose.translation)
    for joint, further in [(joint, False) for joint in refusal['joints']] + [
            (joint, True) for joint in refusal['carried']]:
        bodies = tuple(mechanism.reachable(instance_id, 'turn', joint))
        if further and joint.b not in bodies:
            continue
        if bodies not in runs:
            runs[bodies] = _Run(engine, model, mechanism, bodies)
        run = runs[bodies]
        drive = run.joint(joint)
        for degrees in (TURN_STEP, -TURN_STEP):
            state, _ = solve(run.state, run.joints, run.rails, run.reaches, ('turn', drive, degrees), run.meshes)
            if state is not None:
                break
        else:
            continue
        number = run.number[body]
        if further and np.linalg.norm(state.point(number, centre)[0] - centre) < CARRIED:
            continue
        if any(_same_movement(other, drive_other, reached, joint) for _, _, other, drive_other, reached in choices):
            continue
        moving = run.moved(state)
        axis = np.asarray(joint.axis, dtype=float)
        along = [float(np.subtract(mechanism.pieces[key].pose.translation, joint.point) @ axis) for key in moving]
        ends = [(np.asarray(joint.point) + reach * axis).tolist()
                for reach in (min(along, default=0) - AXIS_MARGIN, max(along, default=0) + AXIS_MARGIN)]
        offered = {'line': [*joint.point, *joint.axis], 'instance_ids': moving, 'ends': ends}
        choices.append((joint, offered, run, drive, state))
    if len(choices) + len(slides) == 1:
        return (('turn', choices[0][0]) if choices else ('along', slides[0])), None
    if not choices and not slides:
        return None, {'reason': 'mechanism_locked' if refusal['joints'] else 'no_joint'}
    return None, {'reason': 'several_joints', 'on_instance_ids': refusal['on_instance_ids'],
                  'choices': [offered for _, offered, *_ in choices]
                  + [_drawn(mechanism, slide) for slide in slides]}


def _drawn(mechanism, slide):
    """A slide as an offered axis: its line, what moves and the stretch that runs past it."""
    axis, point = np.asarray(slide.axis), np.asarray(slide.point)
    along = [float(np.subtract(mechanism.pieces[key].pose.translation, point) @ axis) for key in slide.group]
    return {'line': [*slide.point, *slide.axis], 'instance_ids': sorted(slide.group), 'slide': True,
            'ends': [(point + reach * axis).tolist()
                     for reach in (min(along) - AXIS_MARGIN, max(along) + AXIS_MARGIN)]}


def _moved_along(mechanism, slide, offset):
    """The poses of a slide's parts, offset LDU further along the axle."""
    step = offset * np.asarray(slide.axis)
    return {key: snapped(Pose(mechanism.pieces[key].pose.rotation,
                              tuple((np.asarray(mechanism.pieces[key].pose.translation) + step).tolist())))
            for key in slide.group}


def _slides(engine, model, mechanism, instance_id):
    """The slides along axles worth offering for a part: those with somewhere to go."""
    if mechanism.body.get(instance_id) in mechanism.rails:
        return []  # A declared slider runs as it was declared.
    found = axle_slide.offers(mechanism.graph, mechanism.mates, mechanism.shocks, mechanism.fixed,
                              instance_id, BEARING)
    return [slide for slide in found
            if any(axle_slide.carried(slide, way, BEARING)
                   and not _collisions(engine, model, dict.fromkeys(slide.group, 0), _engaged(mechanism),
                                       _moved_along(mechanism, slide, way), {})
                   for way in (FREE_WAY, -FREE_WAY))]


def _engaged(mechanism):
    return [(first, second) for _, first, second in mechanism.meshes]


def _march_along(engine, model, mechanism, slide, direction):
    """Frames sliding one way, from the start, and why it stops."""
    frames, unchecked, stopped = [], [], None
    bodies, gears = dict.fromkeys(slide.group, 0), _engaged(mechanism)

    def collided():
        if not unchecked or _collisions(engine, model, bodies, gears, unchecked[-1], {}) is None:
            unchecked.clear()
            return None
        for number, poses in enumerate(unchecked):
            if found := _collisions(engine, model, bodies, gears, poses, {}):
                first = len(frames) - len(unchecked) + number
                value = frames[first]['value']
                del frames[first:]
                return {'value': value, 'reason': 'collision', 'instance_ids': found}

    for number in range(1, int(FARTHEST / SLIDE_STEP) + 1):
        offset = direction * number * SLIDE_STEP
        if not axle_slide.carried(slide, offset, BEARING):
            stopped = {'value': offset, 'reason': 'off_the_axle', 'instance_ids': sorted(slide.group)}
            break
        poses = _moved_along(mechanism, slide, offset)
        frames.append({'value': offset, 'poses': {key: list(pose.translation) + list(pose.rotation)
                                                  for key, pose in poses.items()}})
        unchecked.append(poses)
        if len(unchecked) == COLLISION_STRIDE and (found := collided()):
            return frames, found
    return frames, collided() or stopped


def _same_movement(run, drive, reached, joint):
    """Whether turning about joint only retraces what an offered axis already does.

    reached is where the offered axis came. The other joint is driven to the
    angle it has there; the same places mean one movement seen from two joints.
    """
    if joint.a not in run.number or joint.b not in run.number:
        return False
    other = run.joint(joint)
    angle = float(np.degrees(reached.relative(other.a, other.b, other.axis)))
    if abs(angle) < .1:
        return False
    state, _ = solve(run.state, run.joints, run.rails, run.reaches, ('turn', other, angle), run.meshes)
    if state is None:
        return False
    # A loose pin may spin either way without the movement being another one.
    return all(np.abs(state.places[body] - reached.places[body]).max() < SAME_PLACE
               and (run.only_pins(body) or np.abs(state.turns[body] - reached.turns[body]).max() < SAME_TURN)
               for body in range(len(run.members)))


def drive(engine, model_id, expected_revision, instance_id, to=None, *, on_instance_id=None, fixed=None,
          sliders=None, resume=None, owner=None, line=None, reach=SWEEP_TURN, along=False):
    """Frames from the model as it stands to the driven joint at ``to``.

    ``to`` is degrees for a joint that turns, LDU for a declared slider. Without
    it the whole range is swept both ways: the frames run from one end to the
    other through the pose as it stands, and stopped tells why each end is one.
    fixed and sliders default to what the model declares and are not saved.
    reach is how far a turning joint is swept each way when ``to`` is left out.
    A call that names no axis, part or value asks what the part can do, and a
    part with a hole on an axle is then offered to be slid along it too. along
    asks for the slide along the axle that line names.

    A joint that turns has no end of its own: resume carries on from where an
    earlier answer for the same revision, part and fixed set left off, and to
    is then within a sweep's reach of its value.
    """
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        known = {p.id for p in model.pieces}
        fixed = set(model.fixed if fixed is None else fixed)
        sliders = model.sliders if sliders is None else sliders
        if instance_id not in known or not fixed <= known:
            raise ValueError('Unknown instance')
        result = {'revision': model.revision, 'valid': False, 'applied': False, 'frames': [], 'stopped': None}

        def refused(**diagnostic):
            return {**result, 'diagnostic': diagnostic}

        if not fixed:
            return refused(reason='nothing_stands_still')
        if len(model.pieces) > MAX_PIECES:
            return refused(reason='too_many_parts', max_pieces=MAX_PIECES)
        mechanism = Mechanism(engine, model, fixed, sliders)
        if along:
            matching = [slide for slide in _slides(engine, model, mechanism, instance_id)
                        if line is None or on_line(line[:3], line[3:], (slide.point, slide.axis, False))]
            chosen, refusal = (('along', matching[0]), None) if matching else (None, {'reason': 'no_joint'})
        else:
            chosen, refusal = mechanism.choose(instance_id, on_instance_id, line)
            asked = line is None and on_instance_id is None and to is None
            slides = _slides(engine, model, mechanism, instance_id) if asked else []
            if refusal and refusal['reason'] == 'several_joints':
                chosen, refusal = _axes(engine, model, mechanism, instance_id, refusal, slides)
            elif slides and (refusal is None or refusal['reason'] in ('part_is_fixed', 'no_joint')):
                joints = [] if refusal else [chosen[1]] if chosen[0] == 'turn' else []
                chosen, refusal = _axes(engine, model, mechanism, instance_id,
                                        {'joints': joints, 'carried': [], 'on_instance_ids': []}, slides)
        if refusal:
            return refused(**refusal)
        kind, target = chosen
        if kind == 'along':
            back, low = _march_along(engine, model, mechanism, target, -1)
            forward, high = _march_along(engine, model, mechanism, target, 1)
            if to is not None:
                forward = [frame for frame in (forward if to >= 0 else back) if abs(frame['value']) <= abs(to)]
                return {**result, 'valid': bool(forward), 'frames': forward, 'drive': 'slide', 'resume': None,
                        'stopped': None}
            frames = [*reversed(back), {'value': 0.0, 'poses': {}}, *forward]
            return {**result, 'valid': len(frames) > 1, 'frames': frames, 'start': len(back), 'drive': 'slide',
                    'stopped': {'backward': low, 'forward': high},
                    'resume': {'backward': None, 'forward': None}}
        run = _Run(engine, model, mechanism, mechanism.reachable(instance_id, kind, target))
        if resume is not None:
            if kind != 'turn' or to is None:
                raise ValueError('Only a turning joint can be carried on, towards a value')
            run.restore(resume['bodies'])
        if kind == 'turn':
            now = 0.0 if resume is None else float(resume['value'])
            if to is not None and not abs(to - now) <= MAX_TURN:
                return refused(reason='too_far', max_deg=MAX_TURN)
            index, step = run.joint(target), TURN_STEP
            ends = (-reach, reach)
        else:
            slider = mechanism.rails[target]
            if to is not None and not slider.low - .001 <= to <= slider.high + .001:
                return refused(reason='beyond_slider_limits', min_ldu=slider.low, max_ldu=slider.high)
            index, step = run.rail_index[target], SLIDE_STEP
            # Where the slider stands, counted from where it was declared.
            now = float(np.dot(np.subtract(mechanism.pieces[slider.instance_id].pose.translation,
                                           slider.origin), slider.axis))
            ends = (slider.low, slider.high)
        if to is not None:
            frames, stopped, end = run.march(kind, index, now, to, step)
            return {**result, 'valid': bool(frames), 'frames': frames, 'stopped': stopped, 'drive': kind,
                    'resume': end}
        backward, low, start_at = run.march(kind, index, now, ends[0], step)
        forward, high, end_at = run.march(kind, index, now, ends[1], step)
        frames = [*reversed(backward), {'value': round(now, 3) + 0.0, 'poses': {}}, *forward]
        return {**result, 'valid': len(frames) > 1, 'frames': frames, 'start': len(backward),
                'stopped': {'backward': low, 'forward': high}, 'drive': kind,
                'resume': {'backward': start_at, 'forward': end_at}}


class _Run:
    """The bodies a drive can reach, numbered for the solver."""

    def __init__(self, engine, model, mechanism, bodies):
        self.engine, self.model, self.mechanism = engine, model, mechanism
        number = {body: index for index, body in enumerate(bodies)}
        number[GROUND] = GROUND
        self.members = [[p for p in model.pieces if mechanism.body.get(p.id) == body] for body in bodies]
        self.state = State([np.mean([p.pose.translation for p in members], axis=0)
                            for members in self.members])
        self.number = number
        self.joints, self.parts = [], []
        for joint, first, second in mechanism.joints:
            if joint.a in number and joint.b in number and (joint.a != GROUND or joint.b != GROUND):
                self.joints.append(Joint(joint.kind, number[joint.a], number[joint.b], joint.point, joint.axis,
                                         joint.other, joint.low, joint.high, joint.grip))
                self.parts.append((first, second))
        self._number_meshes(number)
        self.rails, self.rail_parts, self.rail_index = [], [], {}
        for body, slider in mechanism.rails.items():
            if body not in number:
                continue
            offset = float(np.dot(np.subtract(mechanism.pieces[slider.instance_id].pose.translation,
                                              slider.origin), slider.axis))
            self.rail_index[body] = len(self.rails)
            self.rails.append(Rail(number[body], slider.axis, slider.low - offset, slider.high - offset))
            self.rail_parts.append(slider.instance_id)
        self.reaches, self.shocks = [], []
        for shock, (low, high, travel) in mechanism.shocks.items():
            (eye, near, first, _), (other, far, second, _) = low, high
            ends = [number.get(mechanism.body[key]) if key else None for key in (first, second)]
            if all(end is None or end == GROUND for end in ends):
                continue
            self.shocks.append((shock, low, high, travel, ends))
            if None not in ends:
                span = np.subtract(other, eye)
                shortest = float(np.linalg.norm(span - (0, travel, 0)))
                self.reaches.append(Reach(ends[0], ends[1], near, far, shortest, float(np.linalg.norm(span))))

    def _number_meshes(self, number):
        """The meshes between bodies of this run, and the pieces of each."""
        def renumbered(side):
            return Side(number[side.body], side.centre, side.axis, side.lever, side.relative)

        self.meshes, self.gears, self.racks = [], [], []
        for mesh, first, second in self.mechanism.meshes:
            ends = (mesh.first.body, mesh.second.body)
            if all(body in number for body in ends) and any(body != GROUND for body in ends):
                self.meshes.append(Mesh(number.get(mesh.frame, GROUND), mesh.direction,
                                        renumbered(mesh.first), renumbered(mesh.second)))
                self.gears.append((first, second))
                for wheel in gear_mesh.wheels(self.engine.mechanics, self.mechanism.graph._shape(second)[1],
                                              self.mechanism.pieces[second].pose):
                    if isinstance(wheel, gear_mesh.Rack):
                        self.racks.append((len(self.meshes) - 1, wheel, first, second))

    def left_rack(self, state):
        """The gear and rack that no longer reach each other, if any."""
        for index, rack, gear, part in self.racks:
            mesh = self.meshes[index]
            teeth, _ = state.point(mesh.first.body, mesh.first.centre)
            origin, _ = state.point(mesh.second.body, rack.origin)
            along = float((teeth - origin) @ (state.turn(mesh.second.body) @ np.asarray(rack.along)))
            if not rack.length[0] <= along <= rack.length[1]:
                return [gear, part]
        return None

    def joint(self, joint):
        """A joint between bodies of the mechanism, in this run's numbers."""
        return Joint(joint.kind, self.number[joint.a], self.number[joint.b], joint.point, joint.axis)

    def march(self, kind, index, now, to, step):
        """Frames from where the drive stands towards ``to``, and why it stopped short.

        The third value is where to carry on from, for a turn that was not stopped.
        """
        state, frames = self.state, []
        unchecked = []  # The poses of the frames not yet looked at for collisions.
        stopped = None
        count = int(np.ceil(abs(to - now) / step - 1e-6))
        for number in range(1, count + 1):
            value = (to - now) * number / count
            shown = round(now + value, 3) + 0.0
            if kind == 'turn':  # Counted from the model's pose, also when carried on.
                value += now
            following, failed = solve(state, self.joints, self.rails, self.reaches, (kind, index, value),
                                      self.meshes)
            if following is None:
                stopped = {'value': shown, **self.explain(state, (kind, index, value), failed)}
                break
            state = following
            if off := self.left_rack(state):
                stopped = {'value': shown, 'reason': 'off_the_rack', 'instance_ids': off}
                break
            poses, compression = self.frame(state)
            frames.append({'value': shown, 'poses': {key: list(pose.translation) + list(pose.rotation)
                                                     for key, pose in poses.items()},
                           **({'compression_ldu': compression} if compression else {})})
            unchecked.append((poses, compression))
            if len(unchecked) == COLLISION_STRIDE and (collided := self._first_collision(frames, unchecked)):
                return frames, collided, None
        # What collides before the movement gives out is what stops it.
        if collided := self._first_collision(frames, unchecked):
            return frames, collided, None
        if stopped:
            return frames, stopped, None
        return frames, None, self.saved(state, round(to, 3)) if kind == 'turn' else None

    def _first_collision(self, frames, unchecked):
        """Look at the newest of the unchecked frames, and at the others if it collides.

        On a collision the frames from the first colliding one are dropped and
        why the movement stops is returned.
        """
        collision = self.collisions(*unchecked[-1]) if unchecked else None
        if collision is None:
            unchecked.clear()
            return None
        first = len(frames) - len(unchecked)
        at = len(frames) - 1
        for offset, earlier in enumerate(unchecked[:-1]):
            if found := self.collisions(*earlier):
                at, collision = first + offset, found
                break
        value = frames[at]['value']
        del frames[at:]
        unchecked.clear()
        return {'value': value, 'reason': 'collision', 'instance_ids': collision}

    def only_pins(self, body):
        return all(connector.kind.startswith('pin') and connector.kind != 'pin_hole'
                   for piece in self.members[body]
                   for connector in self.mechanism.graph._shape(piece.id)[1].connectors)

    def moved(self, state):
        """The pieces whose body has left its place."""
        return [piece.id for body, members in enumerate(self.members)
                if np.abs(state.turns[body] - np.eye(3)).max() > 1e-3
                or np.abs(state.places[body] - state.centres[body]).max() > .05
                for piece in members]

    def _keys(self):
        """A name for each body that holds between calls: its first piece id."""
        return [min(piece.id for piece in members) for members in self.members]

    def saved(self, state, value):
        return {'value': value, 'bodies': {key: [*state.turns[body].ravel().tolist(), *state.places[body].tolist()]
                                           for body, key in enumerate(self._keys())}}

    def restore(self, bodies):
        keys = self._keys()
        if set(bodies) != set(keys):
            raise ValueError('The movement does not belong to this model')
        for body, key in enumerate(keys):
            try:
                row = np.asarray(bodies[key], dtype=float)
            except (TypeError, ValueError):
                raise ValueError('Invalid movement state') from None
            if row.shape != (12,) or not np.isfinite(row).all():
                raise ValueError('Invalid movement state')
            turn = row[:9].reshape(3, 3)
            if np.abs(turn @ turn.T - np.eye(3)).max() > 1e-4:
                raise ValueError('Invalid movement state')
            self.state.turns[body], self.state.places[body] = turn, row[9:]

    def explain(self, state, drive, failed):
        """What stopped the motion: a shock at the end of its travel, else the joints that give.

        Asked by solving again without the shocks' limits. How the error of the
        failed solve spread over the joints differs between machines.
        """
        free, _ = solve(state, self.joints, self.rails, [], drive, self.meshes)
        stretched = []
        if free is not None:
            springs = [row for row in self.shocks if None not in row[4]]
            for (shock, *_), reach in zip(springs, self.reaches):
                distance = np.linalg.norm(free.point(reach.a, reach.point)[0] - free.point(reach.b, reach.other)[0])
                if not reach.low - TOLERANCE <= distance <= reach.high + TOLERANCE:
                    stretched.append(shock)
        ids, reason = list(stretched), 'shock_beyond_travel' if stretched else 'mechanism_locked'
        # A slider at the end of its travel stops the gears that push it: it goes
        # without the limit, or the linkage beyond locks as the slider arrives.
        unlimited = [Rail(rail.body, rail.axis, -np.inf, np.inf) for rail in self.rails]
        ended = [self.rail_parts[index] for index, rail in enumerate(self.rails)
                 if not rail.low + SLIDE_STEP < state.slid(rail) < rail.high - SLIDE_STEP]
        if not stretched and ended and (
                any(kind == 'rail' for kind, _ in failed)
                or solve(state, self.joints, unlimited, self.reaches, drive, self.meshes)[0] is not None):
            reason, ids = 'slider_at_end', ended
        # Teeth that cannot both be followed: it goes when no gear drives another.
        elif not stretched and self.meshes and solve(state, self.joints, self.rails, self.reaches, drive)[0] is not None:
            reason = 'gears_locked'
        for kind, index in failed[:3]:
            if kind == 'joint':
                ids.extend(self.parts[index])
            elif kind == 'rail':
                ids.append(self.rail_parts[index])
            elif kind == 'mesh':
                ids.extend(self.gears[index])
        return {'reason': reason, 'instance_ids': list(dict.fromkeys(ids))}

    def frame(self, state):
        """Poses of what moved, and how far each shock is pushed together."""
        poses, compression = {}, {}
        for body, members in enumerate(self.members):
            turn, shift = state.turns[body], state.places[body] - state.centres[body]
            if np.abs(turn - np.eye(3)).max() < 1e-7 and np.abs(shift).max() < 1e-5:
                continue
            for piece in members:
                position, _ = state.point(body, piece.pose.translation)
                matrix = turn @ np.asarray(piece.pose.rotation).reshape(3, 3)
                poses[piece.id] = snapped(Pose(tuple(matrix.ravel().tolist()), tuple(position.tolist())))
        for shock, (eye, near, first, _), (other, far, second, _), travel, ends in self.shocks:
            start, end = (state.point(body, at)[0] if body is not None else None
                          for body, at in zip(ends, (near, far)))
            piece = self.mechanism.pieces[shock]
            if start is None or end is None:
                held = start if start is not None else end
                shift = tuple(held - np.asarray(near if start is not None else far))
                poses[shock] = Pose(piece.pose.rotation, tuple(a + b for a, b in zip(piece.pose.translation, shift)))
                continue
            span = np.subtract(other, eye)
            distance = float(np.linalg.norm(end - start))
            needed = span[1] - np.sqrt(max(0.0, distance**2 - span[0]**2 - span[2]**2))
            needed = round(float(min(travel, max(0.0, needed))), 3)
            stretched = piece.pose.point((other[0], other[1] - needed, other[2]))
            poses[shock] = linkage._hung(piece.pose, near, stretched, tuple(start.tolist()), tuple(end.tolist()))
            compression[shock] = needed
        return poses, compression

    def collisions(self, poses, compression):
        return _collisions(self.engine, self.model, self.mechanism.body, self.gears, poses, compression)


def _collisions(engine, model, body, gears, poses, compression):
    """The first pair of bodies that would stand in each other, as instance ids."""
    mechanics, rules = engine.mechanics, engine._inventory_rules
    placed = {p.id: (rules.piece_geometry(model, p), poses.get(p.id, p.pose)) for p in model.pieces}
    boxes = {key: placed_box(pose, mechanics.info(name).shape.bounds)
             for key, (name, pose) in placed.items()}
    engaged = {frozenset(pair) for pair in gears}

    def in_mesh(key, other):
        """Teeth still in mesh: a solid model cannot interleave them at every angle."""
        sets = [gear_mesh.wheels(mechanics, mechanics.info(name), pose)
                for name, pose in (placed[key], placed[other])]
        return any(gear_mesh.in_mesh(a, b) for a in sets[0] for b in sets[1])

    for key in poses:
        name, pose = placed[key]
        if key in compression:
            continue  # A spring is not part of the solid check.
        for other, (other_name, other_pose) in placed.items():
            if (other == key or other in compression or not _meet(boxes[key], boxes[other])
                    or (body.get(other) is not None and body.get(other) == body.get(key))):
                continue
            if frozenset((key, other)) in engaged and in_mesh(key, other):
                continue
            index = SpatialHash()
            index.put(mechanics.placed(other, 0, other_name, other_pose))
            if mechanics.check(name, pose, index)[1] == 'rejected':
                return [key, other]
    return None
