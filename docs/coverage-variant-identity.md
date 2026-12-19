# CHANGE-COVERAGE-VARIANT-IDENTITY

Follow-up to the 60383 coverage CSV. Resolve the two identity-related
mechanical questions without weakening exact inventory or export identity.

- When all explicitly Rebrickable-keyed canonical alternatives are physical
  Parts, have identical bounding extents and standard stud/socket profiles
  (kind, position, axis, reference and span), and independently have no
  known expected-family gap, coverage may report their common mechanical
  profile. **No candidate is selected**: part_id is null and the original
  ambiguous identity, alternatives, per-candidate evidence and common
  connectors are retained. Any unresolved, unsupported or conflicting
  candidate retains the existing unknown status. This is not a full shape
  equivalence or physical-fit claim.
- The second top stud on an older inverted slope is a vertically elongated
  stud2/stud2a primitive. Recover its normal four-LDU exposed seat only when
  the complete mesh proves exterior circumference, bearing plane and
  ring access. This applies to the source geometry family, not a part ID.
  Existing full overlap and snap checks are unchanged.
- For standard plain minifigure hips and legs, a Rebrickable colour sibling
  must share the source design ID, category and exact colour-only name
  pattern (colour names from the CSV). A modern canonical LDraw shortcut
  must be explicitly keyed to that sibling. For multiple standing/sitting
  poses, prove the same underlying component multiset and require a unique
  standing reference. Only replace an obsolete neutral geometry proxy in
  the coverage view, keeping source identity and provenance; do not rewrite
  import/export or pick a general mould substitute.

No new CSV downloads or schema migration are required. The rules use the
existing imported colors, parts and elements tables. The web/MCP/CSV
results retain the original ambiguity; the normal gap view omits
mechanically likely candidates rather than misreporting them as missing.

## Acceptance

- 3665a, 3665b and the explicit move 3665 mount a 3024 on the previously
  missing top stud at (0,0,-20). Incorrect height is rejected.
- 3665 source quantity four has no selected exact ID. All canonical variants
  have matching two-top-stud/one-underside-socket profiles; exact inventory
  import still rejects ambiguity. Extra unrelated candidate or missing
  expected family prevents consensus.
- 970c05 dark blue legs shares design 73200 with 970c03 black legs;
  the modern standing reference 73200b-f1 and sitting 73200b-f2 contain
  the same parts. Missing shared design evidence keeps obsolete 3815c01.
  Printed and nonstandard leg lengths are excluded.
- Offline supplied Rebrickable CSV snapshot:

| Set | Total | Likely | Partial | Unsupported | Unknown |
|---|---:|---:|---:|---:|---:|
| 60383 | 95 | 93 | 1 | 1 | 0 |
| 60312 | 94 | 91 | 1 | 1 | 1 |
| 31088 | 230 | 216 | 2 | 6 | 6 |

60383 remains incomplete for cap 11303 (small accessory pin socket) and
flexible string 76384, deliberately outside the rigid motor scope. Next:
general small headwear accessory-pin interface, then the broad baseline.
All other mould families, exact source identities and physical fit remain
unverified.
