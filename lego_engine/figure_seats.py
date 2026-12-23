"""Friends mini-dolls, and the saddle that sits on the Friends horse.

FormBlocks describes none of these. The waist, neck and hair positions are the
ones LDraw builds its complete dolls from (92198c01 and its printed dolls).
"""
from dataclasses import replace
import re

from app.connect.connector import make
from app.connect.kinds import register

from .pin_hinges import _Seat

HIPS, WAIST = 'doll_hips', 'doll_waist'
NECK, HEAD = 'doll_neck', 'doll_head'
KINDS = frozenset({HIPS, WAIST, NECK, HEAD})
PAIRS = ((HIPS, WAIST), (NECK, HEAD))

for first, second in PAIRS:
    register(_Seat(first, second))
    register(_Seat(second, first))

LEGS = frozenset({'92818', '92819', '16925'})
TORSOS = frozenset({'92456'})
HEADS = frozenset({'92198'})
# The soles are drawn solid, but each foot has a hole for a stud.
FEET = ((-10, 0, 0), (10, 0, 0))
FOOT_GRIP_RADIUS = 6.5


def mould(name):
    """The plain mould number of a part or one of its printed versions."""
    match = re.fullmatch(r'([0-9]+[a-z]?)(p[0-9a-z]+)?\.dat', name)
    return match[1] if match else None


def _seat(kind, position):
    return make(kind, position, (0, 1, 0), ref=(1, 0, 0), source='minidoll')


def _stud_socket(position):
    return make('anti_stud', position, (0, 1, 0), source='minidoll')


def augment(info):
    part = mould(info.name)
    if part in LEGS:
        added = (_seat(WAIST, (0, -64, 0)), *map(_stud_socket, FEET))
    elif part in TORSOS:
        added = (_seat(HIPS, (0, 0, 0)), _seat(NECK, (0, -46, 3.9)))
    elif part in HEADS:
        added = (_seat(HEAD, (0, 0, 0)),)
    elif part == '92255':
        # Long hair sits on the stud on top of the head.
        added = (_stud_socket((0, 0, 0)),)
    elif part == '93086':
        # The saddle presses onto the four studs on the horse's back.
        added = tuple(_stud_socket((x, 0, z)) for x in (-10, 10) for z in (-10, 10))
    else:
        return info
    return replace(info, connectors=(*info.connectors, *added))
