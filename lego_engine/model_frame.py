"""Explicit semantic reference frame; never transforms mounted LDraw poses."""
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from app.connect import Pose

from .mechanics import ROTATIONS

Axis = Literal['+x', '-x', '+y', '-y', '+z', '-z']
AXES = {sign+axis: tuple((1 if sign == '+' else -1) if i == n else 0 for i in range(3))
        for n, axis in enumerate('xyz') for sign in '+-'}


def dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


@dataclass(frozen=True)
class ModelFrame:
    forward: Axis
    up: Axis
    right: Axis
    origin_ldu: tuple[float, float, float] = (0,0,0)

    def __post_init__(self):
        if any(axis not in AXES for axis in (self.forward, self.up, self.right)):
            raise ValueError('Unknown frame axis')
        if cross(AXES[self.right], AXES[self.up]) != AXES[self.forward]:
            raise ValueError('Frame axes must be orthogonal and right cross up must equal forward')
        if len(self.origin_ldu) != 3 or not all(map(isfinite, self.origin_ldu)):
            raise ValueError('Frame origin must have three finite coordinates')
        object.__setattr__(self, 'origin_ldu', tuple(self.origin_ldu))

    @property
    def vectors(self):
        return tuple(AXES[axis] for axis in (self.right, self.up, self.forward))

    def data(self):
        return {'forward':self.forward, 'up':self.up, 'right':self.right, 'origin_ldu': self.origin_ldu}

    def coordinates(self, position):
        delta = tuple(a-b for a,b in zip(position, self.origin_ldu))
        return tuple(dot(axis, delta) for axis in self.vectors)

    def ldraw_pose(self):
        # Local LDraw +X = right, +Y = down, +Z = back. Proper rotation.
        r,u,f = self.vectors
        reference = tuple(v for i in range(3) for v in (r[i], -u[i], -f[i]))
        return Pose.from_ldraw(self.origin_ldu, reference)

    def pose_data(self, pose):
        local = self.ldraw_pose().inverse().compose(pose)
        turn = ROTATIONS.index(local.rotation) if local.rotation in ROTATIONS else None
        return {'position_frame_ldu': self.coordinates(pose.translation), 'quarter_turns_frame':turn}

    def view(self, name):
        axes = {'front':self.forward, 'back':self.forward, 'right':self.right, 'left':self.right,
                'above':self.up, 'below':self.up}
        if name not in axes:
            return name
        sign, axis = axes[name]
        if name in ('back','left','below'):
            sign = '-' if sign == '+' else '+'
        return {'+y':'bottom', '-y':'top'}.get(sign+axis, ('positive_' if sign == '+' else 'negative_')+axis)


@dataclass(frozen=True)
class FrameFilter:
    position: tuple | None = None
    bounds: tuple | None = None
    turns: list[int] | None = None
    tolerance: float = .001

    def __post_init__(self):
        if not isfinite(self.tolerance) or self.tolerance < 0:
            raise ValueError('Frame position tolerance must be finite and non-negative')
        if self.position is not None and (len(self.position) != 3 or
                not any(v is not None for v in self.position) or
                any(v is not None and not isfinite(v) for v in self.position)):
            raise ValueError('Frame search position needs three axes, at least one finite coordinate')
        if self.bounds is not None and any(not isfinite(lo) or not isfinite(hi) or hi < lo
                                           for lo,hi in zip(*self.bounds)):
            raise ValueError('Frame bounds must be finite and ordered')
        if self.turns is not None and (not self.turns or any(t not in range(4) for t in self.turns)):
            raise ValueError('Frame quarter turns must contain values from 0 to 3')

    def matches(self, xyz, turn):
        return ((self.position is None or all(b is None or abs(a-b) <= self.tolerance for a,b in zip(xyz,self.position)))
                and (self.bounds is None or all(lo <= x <= hi for lo,x,hi in zip(self.bounds[0],xyz,self.bounds[1])))
                and (self.turns is None or turn in self.turns))
