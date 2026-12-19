# CHANGE-COVERAGE-MINIFIG-HEAD

Enable actual LDraw Part records named Minifig Head and the Minifig Headwear
category; keep body/limb and compound Shortcut records outside this step.
Ordinary heads reuse the existing stud and anti-stud connectors. The torso
neck side still needs source-grounded geometry in the body/assembly steps.

Headwear can extend below its central stud-tube mouth. FormBlocks settles
or discards tubes based on the bottom of the mesh, which can invent a second
seat (e.g. cowboy hat) or miss the real one. Reuse the pre-settlement
downward-facing tube origin only if the complete mesh has opposing bearing
faces, unobstructed vertical entry probes inside the stud disk and surrounding
radial contact at two depths. Split tubes may have opposing bearing faces.
Remove unproven underside seats for this newly enabled category.
Existing overlap and graph validation remain unchanged; no part IDs,
custom collision exceptions or false generic accessory-pin matches.

Coverage rules v2 identify explicit named top accessory pin holes as a
separate expected family. 11303 therefore remains partial: the hat can
mount on a head, but its small accessory socket is not supported.

## Acceptance

- Four ordinary heads, including printed 3626cp79: mount on 3024 and add
  the cap 11303 using existing placement APIs.
- Eleven examples of headwear: verify exact open seat, mounting on 3626c,
  incorrect offset/height rejected, actual digital add.
- A deterministic stepped sample of 26 non-patterned canonical Part entries
  in this category: 19 could mount on 3626c, 4 had no detected family,
  3 had detected families but no valid placement on that particular head.
  No collision relaxation was made. Not a complete catalog survey.
- 60747 is still rejected on 3626c; visor without a detected socket and
  torso components are not claimed as supported by this work.
- Local pinned LDraw/FormBlocks, existing supplied Rebrickable CSV snapshot:

| Set | Total | Likely | Partial | Unsupported | Unknown |
|---|---:|---:|---:|---:|---:|
| 60383 | 95 | 87 | 1 | 3 | 4 |
| 60312 | 94 | 90 | 1 | 2 | 1 |
| 31088 | 230 | 216 | 2 | 6 | 6 |

60383 improves one likely and one partial. Physical clutch force, compatibility
with all heads, full accessory support and live deployment remain unverified.
Next: rigid assemblies, then minifigure body mechanics.
