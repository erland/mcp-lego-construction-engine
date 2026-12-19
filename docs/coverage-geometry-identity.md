# CHANGE-COVERAGE-GEOMETRY-IDENTITY

Set coverage distinguishes exact identity evidence from a mechanical reference.
Three conservative fallbacks:

- Same-number LDraw brick/plate/tile, corroborated by the source name's
  family and first two dimensions, only if exact evidence is absent.
- Unique direct Rebrickable P (print) relationship to a known parent.
  No mold, alternative, assembly, transitive, or ambiguous relation fallback.
- Explicit LDraw physical-colour shortcut with one fixed-colour reference
  and identity transform; no geometry substitution in model export.

A proxy keeps its original source ID, exact candidate list, original identity
status, reference method and separate grouping; the analysis reports
capabilities of the reference. Exact identity-dependent imports are unchanged.
Existing imported snapshots can be used without a schema migration.
This does not establish exact decoration, geometry equivalence or physical fit.

## Local set acceptance

Pinned LDraw/FormBlocks, existing supplied Rebrickable CSV snapshot.
Spares excluded; all source quantities preserved.

| Set | Total | Likely before | Likely after | Partial after | Unsupported after | Unknown after |
|---|---:|---:|---:|---:|---:|---:|
| 60383 | 95 | 79 | 86 | 0 | 5 | 4 |
| 60312 | 94 | 89 | 90 | 0 | 3 | 1 |
| 31088 | 230 | 213 | 216 | 2 | 6 | 6 |

60383: seven pieces move to likely: 15068pr0067 (2),
25269 (2), 60470b (1), 65886pr0008 (1), 3829c01 (1).
The 970c05 reference unwraps to an obsolete lower-body assembly, still unsupported.
3665a/b remains ambiguous: their detected underside capability differs.
Next step: investigate the general inverted-slope/socket family.
