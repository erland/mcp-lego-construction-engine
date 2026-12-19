# CHANGE-COVERAGE-EXPECTED-FAMILIES

The analysis derives conservative family-level expectations from the LDraw
source, independently of the connector extractor. The primitive walk follows
type-1 references through subparts and primitives with composed transforms.
Inverted and incorrectly scaled stud references are not treated as ordinary
studs; generic cylinders, peg-hole end faces, and stud tubes do not by
themselves establish accessible connectors. Top-level component assemblies
are not traversed. Plain rectangular brick/plate and explicitly named
non-click hinge halves add narrow description-based expectations.
No mechanical placement or validation rules change.

Evidence is bounded to one source example per expected family. Manual
expectations are additive. JSON, portal details, CSV and MCP expose the
automatic evidence. Partial means at least one family detected and another
sourced family missing; neither matched nor absent expectations prove
complete support. Unsupported-category and unresolved-geometry statuses are
unchanged. Not all families or orientations are represented by these rules,
and actual positions, multiplicities and physical fit are not verified.

## Local acceptance

Pinned LDraw and FormBlocks, user-supplied imported Rebrickable CSV snapshot,
spares excluded. No API calls.

| Set | Physical pieces | Likely | Partial | Unsupported | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| 60312 | 94 | 89 | 0 | 4 | 1 |
| 60383 | 95 | 79 | 0 | 6 | 10 |
| 31088 | 230 | 213 | 2 | 6 | 9 |

The two newly classified partial parts are 3937 and 6134 (one each);
the non-click hinge pivot is expected but no corresponding capability is
reported. Before the change 31088 had 215 likely-supported pieces.
The result is a diagnostic, not a proof of absent physical functionality.
A broader catalogue/set baseline remains DEV-067.
