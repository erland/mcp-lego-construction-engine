"""Test drive a model: where every part stands as one joint is moved.

Bodies and joints come from the model's verified contacts: the connector mate
says what may move. Nothing is changed or saved.
"""
from math import dist

import numpy as np

from app.connect import Pose, SpatialHash

from . import driving_rings, engine_cylinders, linkage
from .joint_graph import Graph, on_line, snapped
from .motion_solver import GROUND, Joint, Rail, Reach, State, solve

# The largest step of the driven joint between two frames.
TURN_STEP, SLIDE_STEP = 5.0, 2.0
MAX_TURN, MAX_PIECES = 360.0, 250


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


class Mechanism:
    def __init__(self, engine, model, fixed, sliders):
        self.engine, self.model = engine, model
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
        for first in parent:
            for second in self.graph.links[first]:
                if second not in parent or second < first:
                    continue
                found = self._mates(first, second)
                if not found or any(kind is None for kind, *_ in found):
                    parent[find(first)] = find(second)
                else:
                    loose.extend((kind, first, second, a, b) for kind, a, b in found)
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
                self.joints.append((Joint(kind, x, y, other.point(b.position), other.direction(b.axis)),
                                    first, second))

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

    def choose(self, instance_id, on_instance_id):
        """What to drive for a part, or a refusal.

        Returns ('slide', body) or ('turn', Joint from the reference to the
        driven body). The reference is the ground where the line reaches it,
        also through a pin or axle that is a body of its own.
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
        if not lines:
            return None, {'reason': 'no_joint'}
        if len(lines) > 1:
            return None, {'reason': 'several_joints', 'on_instance_ids': sorted({row[2] for row in lines})}
        joint, other, _ = lines[0]
        if on_instance_id is None and self._grounded(other, joint):
            other = GROUND
        return ('turn', Joint('hinge', other, body, joint.point, joint.axis)), None


def drive(engine, model_id, expected_revision, instance_id, to, *, on_instance_id=None, fixed=None,
          sliders=None, owner=None):
    """Frames from the model as it stands to the driven joint at ``to``.

    ``to`` is degrees for a joint that turns, LDU for a declared slider. fixed
    and sliders default to what the model declares and are not saved.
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
        chosen, refusal = mechanism.choose(instance_id, on_instance_id)
        if refusal:
            return refused(**refusal)
        kind, target = chosen
        start = mechanism.body[instance_id]
        reachable, waiting = {start}, [start]
        while waiting:
            for other in mechanism.neighbours(waiting.pop()):
                if other not in reachable:
                    reachable.add(other)
                    waiting.append(other)
        if kind == 'turn' and target.a != GROUND:
            reachable.add(target.a)
        run = _Run(engine, model, mechanism, sorted(reachable))
        if kind == 'turn':
            if abs(to) > MAX_TURN:
                return refused(reason='too_far', max_deg=MAX_TURN)
            index, value, step, sense = run.joint(target), float(to), TURN_STEP, 1
        else:
            slider = mechanism.rails[target]
            moved = model.pieces and dist(mechanism.pieces[slider.instance_id].pose.translation, slider.origin)
            if not slider.low - .001 <= to <= slider.high + .001:
                return refused(reason='beyond_slider_limits', min_ldu=slider.low, max_ldu=slider.high)
            offset = float(np.dot(np.subtract(mechanism.pieces[slider.instance_id].pose.translation,
                                              slider.origin), slider.axis)) if moved else 0.0
            index, value, step, sense = run.rail_index[target], to - offset, SLIDE_STEP, 1
        count = max(1, int(np.ceil(abs(value) / step)))
        state = run.state
        for number in range(1, count + 1):
            at = value * number / count
            shown = round(sense * at if kind == 'turn' else to - value + at, 3) + 0.0
            state_next, failed = solve(state, run.joints, run.rails, run.reaches, (kind, index, at))
            if state_next is None:
                result['stopped'] = {'value': shown, **run.explain(failed)}
                break
            state = state_next
            frame, collision = run.frame(state)
            if collision:
                result['stopped'] = {'value': shown, 'reason': 'collision', 'instance_ids': collision}
                break
            result['frames'].append({'value': shown, **frame})
        return {**result, 'valid': bool(result['frames']), 'drive': kind}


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
                                         joint.other, joint.low, joint.high))
                self.parts.append((first, second))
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

    def joint(self, joint):
        """A joint between bodies of the mechanism, in this run's numbers."""
        return Joint(joint.kind, self.number[joint.a], self.number[joint.b], joint.point, joint.axis)

    def explain(self, failed):
        """What stopped the motion: a shock at the end of its travel, else the joints that give."""
        springs = [row[0] for row in self.shocks if None not in row[4]]
        stretched = [springs[index] for kind, index in failed if kind == 'reach']
        ids, reason = list(stretched), 'shock_beyond_travel' if stretched else 'mechanism_locked'
        for kind, index in failed[:3]:
            if kind == 'joint':
                ids.extend(self.parts[index])
            elif kind == 'rail':
                ids.append(self.rail_parts[index])
        return {'reason': reason, 'instance_ids': list(dict.fromkeys(ids))}

    def frame(self, state):
        """Poses of what moved, and the pieces that collide, if any."""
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
        collision = self.collisions(poses, compression)
        frame = {'poses': {key: list(pose.translation) + list(pose.rotation) for key, pose in poses.items()},
                 **({'compression_ldu': compression} if compression else {})}
        return frame, collision

    def collisions(self, poses, compression):
        """The first pair of bodies that would stand in each other, as instance ids."""
        mechanics, rules = self.engine.mechanics, self.engine._inventory_rules
        body = self.mechanism.body
        placed = {p.id: (rules.piece_geometry(self.model, p), poses.get(p.id, p.pose)) for p in self.model.pieces}
        for key in poses:
            name, pose = placed[key]
            if key in compression:
                continue  # A spring is not part of the solid check.
            for other, (other_name, other_pose) in placed.items():
                if (other == key or other in compression
                        or (body.get(other) is not None and body.get(other) == body.get(key))):
                    continue
                index = SpatialHash()
                index.put(mechanics.placed(other, 0, other_name, other_pose))
                if mechanics.check(name, pose, index)[1] == 'rejected':
                    return [key, other]
        return None
