# CHANGE-COVERAGE-ASSEMBLIES

LDraw Shortcut files encode fixed component poses. The engine now supports
a generic external-stud resolver for newly admitted minifigure head,
headwear, torso and hip/leg Shortcut families. Existing vehicle, hinge,
wheel and other previously enabled shortcuts retain their previous
mechanical adapters. This change is not an articulation engine.

- Expand top-level part references recursively, including single-reference
  alias/move/physical-colour wrappers; require proper rigid transforms,
  no inline surfaces, missing files, cycles or unbounded expansion.
- Transform verified leaf stud/socket contacts into the shortcut frame.
  Do not inherit the flattened assembly's inferred connectors or match
  unsupported leaf families. Reject opposite internal mates within 0.5 LDU.
- Test insertion and bearing access against every other component's
  one-LDU solid, including components without verified connectors.
  The half-LDU cylindrical sampling is a conservative screening heuristic,
  not proof of fit or full access. Missing/coarse solids fail closed.
- The complete shortcut mesh and original identifier remain intact for
  placement, collision checking, inventory accounting and export. Existing
  collision and graph validation are unchanged.

The same metadata/capabilities reach the existing web and MCP coverage
analysis. Torso and hip/leg shortcuts with no detected external connector
are still unsupported; admitting metadata is not claiming mechanical support.
Body neck, hip, foot and hand geometry, other mechanical connector families
and articulated motion are deliberately left to subsequent work.

## Acceptance

Synthetic pinned-LDraw fixtures verify internal stud/socket suppression,
separated studs, nested rotation/translation, obstruction by a non-catalog
component, and rejection of missing, cyclic, scaled, reflected and inline
surface trees. No individual part exceptions.

All 12 canonical Minifig Headwear Shortcut entries in the pinned catalog:
8 have a verified external downward socket; 6 of those mount on 3626c
(11303c01, 2544c01, 30114c01, 30175c01, 4506c01, 61189c01).
Two (6122c01, 6122c02) have a detected socket but no accepted placement
on that head. Four have no verified connection. Retain all collision
rejections, rather than weakening checks to increase counts.

| Set | Total | Likely | Partial | Unsupported | Unknown |
|---|---:|---:|---:|---:|---:|
| 60383 | 95 | 87 | 1 | 3 | 4 |
| 60312 | 94 | 90 | 1 | 2 | 1 |
| 31088 | 230 | 216 | 2 | 6 | 6 |

The supplied Rebrickable CSV snapshot shows no regression or increase on
these sets. In particular 76382 and 73200b-f1 still need body mechanics;
the obsolete 3815c01 is not promoted to an exact supported identity.
Physical fit, all shortcut categories and live deployment remain unverified.

Next step: CHANGE-COVERAGE-MINIFIG-BODY.
