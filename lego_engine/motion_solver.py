"""Rigid bodies held by joints: find where they stand when one joint is driven.

A body's state is a rotation and where its reference point now is. Every joint
adds rows to a damped least squares problem, so loops such as a tie rod need no
special case, and what hangs free moves as little as possible.
"""
from dataclasses import dataclass

import numpy as np

# LDU that one radian of misalignment weighs against one LDU of gap.
ARM = 20.0
# How far a solved joint may be off, in LDU.
TOLERANCE = .05
# A free joint keeps its angle, weakly, so that loose ends follow their parent.
FRICTION = .02
# How much more a friction pin holds its angle than a smooth joint.
GRIP = 10.0
# A shock keeps its length unless pushed: the weight of one LDU of compression.
SPRING = .1
ITERATIONS = 40
GROUND = -1


@dataclass(frozen=True)
class Joint:
    """Between bodies a and b, at world point and axis in the starting pose.

    kind: 'hinge' turns about the line, 'ball' about the point, 'slide' turns
    about and moves along the line, between low and high from a to b.
    """
    kind: str
    a: int
    b: int
    point: tuple
    axis: tuple = (0, 1, 0)
    other: tuple | None = None
    low: float = 0.0
    high: float = 0.0
    grip: float = 1.0  # How stiffly it keeps its angle, a friction pin more than others.


@dataclass(frozen=True)
class Rail:
    """A body that only moves along an axis, between low and high from the start."""
    body: int
    axis: tuple
    low: float
    high: float


@dataclass(frozen=True)
class Reach:
    """A point on a and one on b, between low and high apart, as a shock holds them."""
    a: int
    b: int
    point: tuple
    other: tuple
    low: float
    high: float


@dataclass(frozen=True)
class Side:
    """One side of a mesh: a gear turning about an axis through centre, a rack or a worm.

    Its teeth travel with the point at centre along the mesh's direction, and
    by lever LDU for every radian the body turns about axis, counted from the
    frame for a worm.
    """
    body: int
    centre: tuple
    axis: tuple | None = None
    lever: float = 0.0
    relative: bool = False


@dataclass(frozen=True)
class Mesh:
    """Teeth that push each other: both sides travel equally far along direction."""
    frame: int  # The body that holds the first gear's axle.
    direction: tuple
    first: Side
    second: Side


def cross_matrix(v):
    x, y, z = v
    return np.array(((0, -z, y), (z, 0, -x), (-y, x, 0)), dtype=float)


def rotation(vector):
    angle = np.linalg.norm(vector)
    if angle < 1e-12:
        return np.eye(3)
    k = cross_matrix(vector / angle)
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * (k @ k)


class State:
    def __init__(self, centres):
        self.centres = [np.asarray(c, dtype=float) for c in centres]
        self.turns = [np.eye(3) for _ in centres]
        self.places = [c.copy() for c in self.centres]

    def copy(self):
        other = State(self.centres)
        other.turns = [r.copy() for r in self.turns]
        other.places = [p.copy() for p in self.places]
        return other

    def slid(self, rail):
        """How far a sliding body has gone along its rail."""
        return float(np.asarray(rail.axis) @ (self.places[rail.body] - self.centres[rail.body]))

    def point(self, body, at):
        """Where a starting world point on a body is now, and its lever arm."""
        if body == GROUND:
            return np.asarray(at, dtype=float), np.zeros(3)
        arm = self.turns[body] @ (np.asarray(at, dtype=float) - self.centres[body])
        return self.places[body] + arm, arm

    def turn(self, body):
        return np.eye(3) if body == GROUND else self.turns[body]

    def relative(self, a, b, axis):
        """The angle b has turned from a about the joint's axis, in radians."""
        axis = np.asarray(axis, dtype=float)
        u = np.cross(axis, (1, 0, 0) if abs(axis[0]) < .9 else (0, 1, 0))
        u /= np.linalg.norm(u)
        now = self.turn(a) @ axis
        first, second = self.turn(a) @ u, self.turn(b) @ u
        return float(np.arctan2(np.cross(first, second) @ now, first @ second))


class Problem:
    """Rows of one linearised step; each block is (body, 3x6 or 1x6 jacobian).

    The matrix is filled once, in arrays: a sweep builds thousands of these.
    """

    def __init__(self, size):
        self.size, self.blocks, self.values, self.hard, self.owners = size, [], [], [], []

    def add(self, residual, blocks, hard=True, owner=None):
        residual = np.atleast_1d(residual)
        row = len(self.hard)
        for body, jacobian in blocks:
            if body != GROUND:
                self.blocks.append((row, len(residual), 6 * body, jacobian))
        self.values.append(residual)
        self.hard.extend([hard] * len(residual))
        self.owners.extend([owner] * len(residual))

    def arrays(self):
        jacobians = np.zeros((len(self.hard), 6 * self.size))
        for row, count, column, jacobian in self.blocks:
            jacobians[row:row + count, column:column + 6] += jacobian
        return jacobians, np.concatenate(self.values), np.asarray(self.hard)


def _turns(vector, sign):
    """How a direction changes with its body's turn, signed."""
    x, y, z = sign * vector
    out = np.zeros((3, 6))
    out[0, 1], out[0, 2], out[1, 0], out[1, 2], out[2, 0], out[2, 1] = z, -y, -z, x, y, -x
    return out


def _moves(arm, sign):
    """How a point moves with its body's turn and shift, signed."""
    out = _turns(arm, sign)
    out[0, 3] = out[1, 4] = out[2, 5] = sign
    return out


def _spin(state, rest, body, axis):
    """Radians a body has turned about one of its axes since rest, and that axis now."""
    axis = np.asarray(axis, dtype=float)
    now = state.turn(body) @ axis
    u = np.cross(axis, (1, 0, 0) if abs(axis[0]) < .9 else (0, 1, 0))
    u /= np.linalg.norm(u)
    before, after = rest.turn(body) @ u, state.turn(body) @ u
    before, after = (v - now * (v @ now) for v in (before, after))
    return float(np.arctan2(np.cross(before, after) @ now, before @ after)), now


def _travel(state, rest, direction, side, frame):
    """How far a side's teeth have gone since rest, and how that depends on the bodies."""
    here, arm = state.point(side.body, side.centre)
    travelled = direction @ (here - rest.point(side.body, side.centre)[0])
    blocks = [(side.body, direction @ _moves(arm, 1))]
    if side.lever:
        for body, sign in ((side.body, 1), *(((frame, -1),) if side.relative else ())):
            angle, now = _spin(state, rest, body, side.axis)
            travelled += sign * side.lever * angle
            blocks.append((body, sign * side.lever * np.concatenate((now, np.zeros(3)))))
    return travelled, blocks


def _build(state, joints, rails, reaches, drive, rest, meshes=(), friction=FRICTION):
    problem = Problem(len(state.centres))
    for index, mesh in enumerate(meshes):
        direction = rest.turn(mesh.frame) @ np.asarray(mesh.direction, dtype=float)
        first, blocks = _travel(state, rest, direction, mesh.first, mesh.frame)
        second, others = _travel(state, rest, direction, mesh.second, mesh.frame)
        problem.add(first - second, (*blocks, *((body, -jacobian) for body, jacobian in others)),
                    owner=('mesh', index))
    for index, joint in enumerate(joints):
        owner = ('joint', index)
        first, arm_a = state.point(joint.a, joint.point)
        second, arm_b = state.point(joint.b, joint.point if joint.other is None else joint.other)
        axis = np.asarray(joint.axis, dtype=float)
        now_a, now_b = state.turn(joint.a) @ axis, state.turn(joint.b) @ axis
        if joint.kind == 'ball':
            problem.add(first - second, ((joint.a, _moves(arm_a, 1)), (joint.b, _moves(arm_b, -1))), owner=owner)
            continue
        problem.add(ARM * (now_a - now_b), ((joint.a, ARM * _turns(now_a, 1)),
                                            (joint.b, ARM * _turns(now_b, -1))), owner=owner)
        gap = first - second
        if joint.kind == 'hinge':
            problem.add(gap, ((joint.a, _moves(arm_a, 1)), (joint.b, _moves(arm_b, -1))), owner=owner)
            continue
        # A slide: only the part of the gap across the axis, and the length along it.
        across = np.eye(3) - np.outer(now_a, now_a)
        along = now_a @ gap
        moved_a, moved_b = _moves(arm_a, 1), _moves(arm_b, -1)
        axis_turn = _turns(now_a, 1)
        length_a = now_a @ moved_a + gap @ axis_turn
        length_b = now_a @ moved_b
        problem.add(across @ gap, ((joint.a, moved_a - np.outer(now_a, length_a) - along * axis_turn),
                                   (joint.b, moved_b - np.outer(now_a, length_b))), owner=owner)
        travel = -along  # from a to b
        beyond = travel - min(max(travel, joint.low), joint.high)
        if abs(beyond) > 1e-9:
            problem.add(beyond, ((joint.a, -length_a), (joint.b, -length_b)), owner=owner)
    for index, rail in enumerate(rails):
        owner = ('rail', index)
        axis = np.asarray(rail.axis, dtype=float)
        turn = state.turns[rail.body]
        twist = np.array((turn[2, 1] - turn[1, 2], turn[0, 2] - turn[2, 0], turn[1, 0] - turn[0, 1])) / 2
        problem.add(ARM * twist, ((rail.body, ARM * np.hstack((np.eye(3), np.zeros((3, 3))))),), owner=owner)
        shift = state.places[rail.body] - state.centres[rail.body]
        jacobian = np.hstack((np.zeros((3, 3)), np.eye(3)))
        across = np.eye(3) - np.outer(axis, axis)
        problem.add(across @ shift, ((rail.body, across @ jacobian),), owner=owner)
        along = axis @ shift
        beyond = along - min(max(along, rail.low), rail.high)
        if abs(beyond) > 1e-9:
            problem.add(beyond, ((rail.body, axis @ jacobian),), owner=owner)
    for index, reach in enumerate(reaches):
        first, arm_a = state.point(reach.a, reach.point)
        second, arm_b = state.point(reach.b, reach.other)
        distance = np.linalg.norm(first - second)
        if distance <= 1e-9:
            continue
        unit = (first - second) / distance
        blocks = ((reach.a, unit @ _moves(arm_a, 1)), (reach.b, unit @ _moves(arm_b, -1)))
        beyond = distance - min(max(distance, reach.low), reach.high)
        if abs(beyond) > 1e-9:
            problem.add(beyond, blocks, owner=('reach', index))
        if friction:  # The spring, from where the shock started.
            eyes = np.linalg.norm(np.subtract(reach.point, reach.other))
            problem.add(SPRING * (distance - eyes), tuple((body, SPRING * row) for body, row in blocks), hard=False)
    kind, target, value = drive
    if kind == 'turn':
        joint = target
        angle = state.relative(joint.a, joint.b, joint.axis)
        error = (angle - np.radians(value) + np.pi) % (2 * np.pi) - np.pi
        now = state.turn(joint.a) @ np.asarray(joint.axis, dtype=float)
        spin = np.concatenate((now, np.zeros(3)))
        problem.add(ARM * error, ((joint.a, -ARM * spin), (joint.b, ARM * spin)), owner=('drive', 0))
    else:
        rail = rails[target]
        axis = np.asarray(rail.axis, dtype=float)
        error = axis @ (state.places[rail.body] - state.centres[rail.body]) - value
        problem.add(error, ((rail.body, np.concatenate((np.zeros(3), axis))),), owner=('drive', 0))
    # Friction in every joint, from where the last step left it.
    for joint in joints if friction else ():
        if joint.kind == 'slide':
            continue
        change = rest.turn(joint.b) @ rest.turn(joint.a).T
        drift = state.turn(joint.b) @ (change @ state.turn(joint.a)).T
        twist = np.array((drift[2, 1] - drift[1, 2], drift[0, 2] - drift[2, 0], drift[1, 0] - drift[0, 1])) / 2
        spin = np.hstack((np.eye(3), np.zeros((3, 3))))
        hold = friction * joint.grip * ARM
        problem.add(hold * twist, ((joint.b, hold * spin), (joint.a, -hold * spin)), hard=False)
    return problem


def _descend(current, build):
    """Damped Gauss-Newton steps while they lower the error."""
    damping = 1e-4
    jacobian, residual, _ = build(current).arrays()
    for _ in range(ITERATIONS):
        step = np.linalg.solve(jacobian.T @ jacobian + damping * np.eye(jacobian.shape[1]),
                               -jacobian.T @ residual)
        trial = current.copy()
        for body in range(len(current.centres)):
            trial.turns[body] = rotation(step[6 * body:6 * body + 3]) @ current.turns[body]
            trial.places[body] = current.places[body] + step[6 * body + 3:6 * body + 6]
        following, remaining, _ = build(trial).arrays()
        if np.linalg.norm(remaining) > np.linalg.norm(residual) + 1e-9:
            damping *= 20
            continue
        current, damping, jacobian, residual = trial, max(damping / 4, 1e-6), following, remaining
        if np.abs(step).max() < 1e-6:
            break
    return current


def solve(state, joints, rails, reaches, drive, meshes=()):
    """The state with the drive at its value, or (None, what gives the largest error).

    drive is ('turn', Joint from the reference body to the driven one, degrees)
    or ('slide', rail index, LDU), the value counted from the starting pose.
    """
    current = state.copy()
    # With friction first, to choose where loose ends go; then without, so
    # that it does not hold the joints off their places.
    for friction in (FRICTION, 0):
        current = _descend(current, lambda trial: _build(trial, joints, rails, reaches, drive, state, meshes,
                                                        friction))
    problem = _build(current, joints, rails, reaches, drive, state, meshes, 0)
    _, residual, hard = problem.arrays()
    errors = np.where(hard, np.abs(residual), 0)
    if errors.max() <= TOLERANCE:
        return current, None
    worst = [problem.owners[i] for i in np.argsort(-errors) if errors[i] > TOLERANCE]
    return None, list(dict.fromkeys(worst))
