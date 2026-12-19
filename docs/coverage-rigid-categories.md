# CHANGE-COVERAGE-RIGID-CATEGORIES

Reports for 60320 and 41741 contained rigid parts with contacts already
identified by FormBlocks, but rejected by the category gate. Admit Cone, Dish,
Fence, Plane, Rock and Tail through the existing additional-rigid-category
policy. The established exclusions, canonical identity resolution, capability
gate, placement search and collision validation are unchanged. No per-part
exceptions or inferred new connectors.

Two actual LDraw parts per category are mounted with ordinary studs in the
automated category test. The plate is the moving part where only the top studs
are identified. The test checks verified contact and overlap, rejects a detached
pose and a duplicate occupied pose, and rejects Rock 10178 because it has no
supported contacts. Glass and Propeller remain unadmitted.

Offline set coverage using the same supplied Rebrickable CSV snapshot:

| Set | Total | Likely before | Likely after | Change |
| --- | ---: | ---: | ---: | ---: |
| 60320 | 540 | 467 | 472 | +5 |
| 41741 | 300 | 268 | 269 | +1 |
| 31088 | 230 | 216 | 220 | +4 |
| 60383 | 95 | 93 | 93 | 0 |
| 60312 | 94 | 91 | 91 | 0 |

All other support groups are unchanged except for the corresponding reduction
in unsupported quantity. Category membership is not proof of complete
mechanical support; only detected existing contacts are available. No physical
fit, full category completeness or real movement path has been proven. New
identity, wheel, glass, door and accessory mechanisms are separate work.
