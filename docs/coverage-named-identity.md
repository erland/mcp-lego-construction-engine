# CHANGE-COVERAGE-NAMED-IDENTITY

The reports for 60320 and 41741 contain unidentified parts whose LDraw
counterparts or explicit Rebrickable print parents already have recognized
connections. Extend the existing coverage-only fallback, not the exact
inventory resolver.

The same-number native canonical Part must corroborate the source description:

- Panels: all three dimensions and distinguishing feature words (corner shape,
  central divider etc.). Normalize word order and the optional "thin" central
  divider qualifier; reject different dimensions/features.
- Door/window frames: same family, all three dimensions and frame descriptor;
  a source-only type label may be corroborated by the same native number, but
  conflicting explicit type labels are rejected.
- Trash/rubbish bins: shared bin vocabulary and exact cover-holder count;
  if dimensions are supplied by the source they must also match.
- Standard unprinted minifigure heads: explicit solid, hollow or blocked hollow
  stud style. A unique direct Rebrickable P relationship to a corroborated
  parent may provide a reference for a printed head.

These new families do not follow moved/obsolete numbers or shortcuts. Existing
brick/plate/tile fallback is unchanged. No exact ID is selected or exposed as
an exact candidate; proxies retain source IDs, original identity status and
their own grouping. Explicit ambiguity remains unresolved. Minidoll head
geometry, wheel variants, windscreen identity and 3660 mould conflicts are not
covered by this step.

## Offline acceptance

Pinned LDraw/FormBlocks, same imported Rebrickable CSV snapshot, no spares.

| Set | Total | Likely before | Likely after | Change |
| --- | ---: | ---: | ---: | ---: |
| 60320 | 540 | 472 | 475 | +3 |
| 41741 | 300 | 269 | 275 | +6 |
| 60312 | 94 | 91 | 92 | +1 |
| 60383 | 95 | 93 | 93 | 0 |
| 31088 | 230 | 220 | 220 | 0 |

41741: two 4865b, two 60596, one 92926 and one 93095. 60320: three
printed heads with direct parent 3626c. Unknown quantities decrease by the
same amount. No new mechanical connectors or physical-fit claims.
