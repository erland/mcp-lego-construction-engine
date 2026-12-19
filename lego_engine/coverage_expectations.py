"""Conservative source expectations, independent of extracted motor connectors.

Only named connector primitives and narrow official LDraw description families
are evidence. No generic cylinder guessing or per-part exceptions.
"""
from functools import lru_cache
from math import isfinite
from re import fullmatch, search

from app.connect.vec import columns, dot, matmul

VERSION = 'ldraw-expected-families-v4'
SOURCE = 'LDraw connector primitives and explicit part families'
IDENTITY = (1, 0, 0, 0, 1, 0, 0, 0, 1)
STUDS = frozenset({'stud.dat', 'studa.dat', 'stud2.dat', 'stud2a.dat', 'stud6.dat',
                   'stud6a.dat', 'stud26.dat'})
# A peg-hole end alone is not evidence of a complete bore. Likewise a stud
# tube can be internal reinforcement, not necessarily an accessible socket.
PRIMITIVES = {
    'axle.dat': 'axle', 'axlehole.dat': 'axle_hole',
    'connhole.dat': 'pin_hole', 'beamhole.dat': 'pin_hole',
    'wpin.dat': 'wheel_pin', 'wpin2.dat': 'wheel_pin', 'wpin2a.dat': 'wheel_pin',
    'wpin3.dat': 'wheel_pin', 'wpinhol2.dat': 'wheel_pin_bore', 'wpinhole.dat': 'wheel_pin_bore',
    **{f'clip{i}.dat': 'clip' for i in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)},
}


def _orthogonal(matrix, *, unit):
    axes = columns(matrix)
    return (all(dot(a, a) > 1e-8 for a in axes)
            and all(abs(dot(a, b)) <= 1e-4 * (dot(a, a) * dot(b, b)) ** .5
                    for i, a in enumerate(axes) for b in axes[i+1:])
            and (not unit or all(abs(dot(a, a)-1) < 1e-4 for a in axes)))


def _stud_family(matrix):
    if not _orthogonal(matrix, unit=True):
        return None
    x, y, z = columns(matrix)[1]  # stud projects along local -Y
    if y > .9999:
        return 'top_stud'
    if y < -.9999:
        return 'bottom_stud'
    if max(abs(x), abs(z)) > .9999:
        return 'side_stud'
    return 'angled_stud'


class SourceExpectations:
    def __init__(self, root):
        self.root = root
        # Bounded per analysis, does not persist stale source data across jobs.
        self.refs = lru_cache(maxsize=4096)(self._refs)

    def _refs(self, path):
        try:
            lines = (self.root / path).read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            return ()
        result = []
        invert = False
        for line in lines:
            fields = line.split(maxsplit=14)
            if fields == ['0', 'BFC', 'INVERTNEXT']:
                invert = True
                continue
            if len(fields) == 15 and fields[0] == '1':
                name = fields[14].replace('\\', '/').casefold()
                try:
                    matrix = tuple(float(v) for v in fields[5:14])
                except ValueError:
                    matrix = ()
                if (len(matrix) == 9 and all(isfinite(v) for v in matrix)
                        and fullmatch(r'(?:s/|48/|8/)?[a-z0-9_+-]+(?:[.-][a-z0-9_+-]+)*\.dat', name)):
                    # Do not enter other top-level parts (assemblies).
                    target = 'parts/' + name if name.startswith('s/') else 'p/' + name
                    result.append((target, matrix, invert))
                invert = False
            elif fields and fields[0] in ('2', '3', '4', '5'):
                invert = False
        return tuple(result)

    def infer(self, part_id, description):
        evidence = {}
        root = f'parts/{part_id}.dat'
        def record(family, **source):
            if family is not None:
                evidence.setdefault(family, source)

        # Plain rectangular bricks/plates, including no modified or decorated
        # variants by name. Their standard underside is independent of mesh
        # extraction; 1-wide parts need not have tube primitives.
        if fullmatch(r'(Brick|Plate)\s+[1-9]\d*\s+x\s+[1-9]\d*', description):
            for family in ('top_stud', 'underside_stud_socket'):
                record(family, kind='part_description', reference=root, description=description)
        # Standard non-click hinge halves: official "Hinge N x N Base/Top"
        # nomenclature identifies a mechanical pivot, not a stud or click hinge.
        if fullmatch(r'Hinge\s+[1-9]\d*\s+x\s+[1-9]\d*\s+(Base|Top)', description):
            record('hinge_pivot', kind='part_description', reference=root, description=description)

        # Tiny headwear accessory pins are not standard Technic pins/bars.
        # An explicit named hole is independent evidence of a remaining gap.
        if (description.startswith('Minifig ') and
                search(r'\b(?:top pin hole|pin hole on top)\b', description.casefold())):
            record('headwear_accessory_pin_socket', kind='part_description',
                   reference=root, description=description)

        # Standard minifigure body nomenclature identifies independent
        # external interfaces. Do not count individual internal limb pivots
        # against a fixed-pose assembly.
        desc = description.casefold()
        if fullmatch(r'wheel rim \d+ x \d+ with (?:notched|round) hole',
                     ' '.join(desc.split())):
            for family in ('wheel_pin_bore','tyre_seat'):
                record(family, kind='part_description', reference=root, description=description)
        body_expected = ()
        if search(r'^minifig torso with arms and hands\b', desc):
            body_expected = ('minifig_neck', 'minifig_waist_socket', 'clip')
        elif search(r'^minifig torso\b', desc):
            body_expected = ('minifig_neck', 'minifig_waist_socket', 'minifig_arm_mount')
        elif search(r'^minifig hips and legs\b', desc):
            body_expected = ('minifig_hip', 'underside_stud_socket', 'side_stud_socket')
        elif search(r'^minifig hips\b', desc):
            body_expected = ('minifig_hip', 'minifig_leg_pivot')
        elif search(r'^minifig leg (?:left|right)\b', desc):
            body_expected = ('underside_stud_socket', 'side_stud_socket', 'minifig_leg_pivot')
        elif search(r'^minifig hand\b', desc):
            body_expected = ('clip', 'minifig_wrist_mount')
        for family in body_expected:
            record(family, kind='part_description', reference=root, description=description)

        visited = 0
        def walk(path, matrix, chain, inverted=False):
            nonlocal visited
            visited += 1
            if visited > 10000 or len(chain) > 20 or path in chain:
                return
            chain = (*chain, path)
            name = path.removeprefix('p/').removeprefix('48/').removeprefix('8/')
            if path.startswith('p/') and name in STUDS | PRIMITIVES.keys():
                # BFC-inverted solid stud may instead describe a cavity.
                # Hole primitives already encode their inner surfaces.
                family = None
                if not inverted and (self.root / path).is_file():
                    if name in STUDS:
                        family = _stud_family(matrix)
                    elif name in ('axle.dat', 'axlehole.dat'):
                        # Axle length is intentionally scaled; cross section isn't.
                        x, _, z = columns(matrix)
                        if (_orthogonal(matrix, unit=False)
                                and all(abs(dot(a, a)-1) < 1e-4 for a in (x, z))):
                            family = PRIMITIVES[name]
                    elif _orthogonal(matrix, unit=True):
                        family = PRIMITIVES[name]
                record(family, kind='primitive', reference=path, path=list(chain))
                return
            for target, transform, invert in self.refs(path):
                walk(target, matmul(matrix, transform), chain, inverted ^ invert)
        walk(root, IDENTITY, ())
        return evidence
