# CHANGE-COVERAGE-INVERTED-SLOPES

An inverted slope can have a deep, open bottom cavity even when it grips a
normal stud with side walls, ribs or a bottom pin. The previous curved-grid
recovery required a roof immediately above the stud, excluding these parts.
For the named inverted slope family only, allow a deeper roof up to one brick
height above the actual lowest mounting plane. Retain the nominal stud grid,
bearing surface and vertical entry checks. Require extra entry probes inside
the stud disk and nonintruding radial samples at three heights; the two grip
slices must surround the stud with at least three cardinal contacts.
The normal shallow-roof and recessed-plane rules remain unchanged.
Recovered connectors go through the existing placement, overlap and graph
validation. No per-part profiles, changed collision tolerances or alias guesses.

## Acceptance

Pinned LDraw/FormBlocks. Inspected 55 supported LDraw entries whose description
starts with Slope Brick and contains Inverted. Compared the recovered sockets
with the same engine with the deep-bottom branch disabled. 25 additional
sockets across 15 entries; all 25 passed exact single-stud placement using
3024. Includes 3665b, 18759, 3660b, 7261, 76959, 3676, 3747a/b,
4287b/c and five printed 3660b variants. Positive and negative placement tests
cover multiple shapes, and two-stud simultaneous connections on 3023
cover six wider parts including a printed variant.

Coverage of 60383 (86/95 likely, 5 unsupported, 4 ambiguous), 60312
(90/94 likely) and 31088 (216/230 likely) is unchanged. 3665a and 3665b
now both have an underside connector at (0,24,0) but are still different
mold geometries; 3665 has not been silently resolved. This is a conservative
family extension, not evidence that every connector or all inverted slopes
are fully supported, nor a physical clutch-force test. No live deployment
verification. Next step: minifigure heads and headwear.
