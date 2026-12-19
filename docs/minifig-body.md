# CHANGE-COVERAGE-MINIFIG-BODY

The scope is standard, rigid minifigure body interfaces, not an articulated
figure editor. Canonical torso, hips, leg, hand and head parts are admitted
by official LDraw category and description but must have a verified contact
to be usable. The fixed-pose Shortcut resolver composes their external
interfaces and excludes internal or obstructed ones.

- The neck is a 12-LDU long, 12-LDU diameter cylinder, not a standard
  4-LDU stud. Its source cylinder and cap plus mesh radial tests identify
  the neck; heads must have the corresponding verified deep opening.
- The paired 20-LDU-spaced hip studs form one keyed mount; only explicit
  correctly oriented hipstud primitives and a source-family torso with
  two accessible three-bearing-wall cavities qualify. Ordinary bricks
  do not mate with this mount.
- Foot bottoms and leg backs have distinct standard stud sockets, derived
  from source face and inverted cylinder references plus mesh entry and
  bearing checks. Standing assembly preserves the foot grid offset.
- The hand's inverted cylindrical grip requires a continuous 3.2-mm
  bearing surface and an open throat at multiple sampled sections.
  It reuses clip/bar machinery; angled grip/bar pairs get rotations
  aligned to the actual connector axes and use at most FormBlocks'
  0.001-LDU position quantization for grip-only contact checks. No change
  to overlap tolerances, unsupported contact types or other snap gates.

Dedicated neck and hip check fields are available in existing MCP placement
and model results. Coverage rules v3 flag known incomplete internal limb,
wrist and shoulder interfaces on individual loose components. Such
interfaces are not expected external contacts of fixed-pose assemblies.

## Acceptance

- Normal and printed upper-body shortcuts (76382, 76382pnf) mount on
  73200b-f1, which mounts on a standard 3023 plate. Add head 3626c, cap 11303
  and an angled bar accessory 60849. Real digital add operation verified.
- Isolated hand holds 30132 with its actual angled grip; incorrect
  orientation, 1-LDU displacement and occupied pose rejected. Additional
  accessories 90370, 4349, 3848 and 3957 found accepted placements in
  exploratory tests.
- Hip/neck are not interchangeable with normal studs; shifted and wrongly
  rotated body mounts rejected. The obsolete 3815c01 is not promoted.
- Existing whole MCP smoke test, wheel/bar, identity, coverage, headwear
  and assembly regressions passed locally.
- Offline supplied Rebrickable CSV snapshot:

| Set | Total | Likely | Partial | Unsupported | Unknown |
|---|---:|---:|---:|---:|---:|
| 60383 | 95 | 88 | 1 | 2 | 4 |
| 60312 | 94 | 90 | 1 | 2 | 1 |
| 31088 | 230 | 216 | 2 | 6 | 6 |

60383 improves one torso. 970c05 still resolves to obsolete 3815c01;
modern 73200b-f1 is mechanically supported but not an established
exact replacement. A 60312 external torso ID resolves to an unrelated
Duplo sink during coverage identity resolution; do not silently substitute. This and
other unresolved identities remain for the baseline/gap analysis.

Pose changes of limbs, internal pivots, shoulder/wrist assembly, nonstandard
minifigure geometries, physical clutch force, collision-free assembly paths,
and complete catalog coverage remain unverified. Next: DEV-067 broad
coverage baseline, prioritizing actual remaining families and identity issues.
