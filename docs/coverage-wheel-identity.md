# CHANGE-COVERAGE-WHEEL-IDENTITY

60320 uses four Rebrickable 6014b wheels (design evidence 6014) and four
87697 tyres. LDraw 6014 is an official moved reference to 6014a, the round
hole variant. The directly named LDraw 6014b has a notched bore already
detected by the existing wheel-pin primitive. Only coverage may select a
mechanical reference to that same-number native variant when the source
diameter/width and notch style corroborate the native width/diameter and
the legacy design candidates are exclusively moved references. Exact
external conflicts and ambiguous candidates remain untouched.

## Mechanical change

The shared rim geometry has equal-radius bead bands, displaced from
the LDraw origin. Official rigid two-part wheel/tyre shortcuts provide
direct relative pose evidence. Restrict to canonical parts, two references
with identity rotations, coaxial translations and wheel/tyre categories.
Require the independently extracted tyre profile and both rim end bands
at the corresponding radius/axial ends, with at least one full band
reaching the tyre shoulder. Only one corroborated profile is admitted.
The seat connector uses its actual axial center rather than origin;
existing mate, occupancy and overlap validation remain unchanged.

6014a and 6014b yield center Z=-6 LDU, radius 13, half width 14, lip start 3.
Däck 6015 and 87697 mount, including wheel + holder + tyre chains with
4488, 21445 and 18892. Incorrect offset, incompatible tyre profile, wide
wheel pin and a second tyre on the same seat are rejected. The 56890
profile is not admitted for this rim; its source assembly alone is not
sufficient. The round-hole 6014a still lacks a verified wheel-pin bore.
Explicit round/notched rim descriptions now expect both bore and tyre seat.

## Missing geometry

Rebrickable M (mould) relationships from the supplied CSV identify related
parts, **not** geometrically interchangeable parts:

| Requested | Related canonical LDraw part | Difference |
| --- | --- | --- |
| 66897 | 21445 | Reinforced underside / single slit |
| 67688 | 4488 | Widened center pin |
| 42947 | 18892 | Cross slit / single slit |

The requested three files are absent in the pinned library. The related
parts already have verified stud/socket and wheel-pin families, but
using their geometry automatically for the newer holders would hide
potential mechanical differences. No automatic substitution; the gaps
remain until geometry is available and validated.

## Offline acceptance

| Set | Total | Likely before | Likely after |
| --- | ---: | ---: | ---: |
| 60320 | 540 | 475 | 479 |
| 41741 | 300 | 275 | 275 |
| 60312 | 94 | 92 | 92 |
| 60383 | 95 | 93 | 93 |
| 31088 | 230 | 220 | 220 |

Same supplied Rebrickable CSV snapshot; four wheels now likely, all
other quantities unchanged. No physical-fit or exact identity guarantee.
