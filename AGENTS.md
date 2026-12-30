# AGENTS.md

## Working agreement
- Implement the requested change end to end, one coherent step per PR. Do not expand scope into unrelated refactoring, coverage work or dependency upgrades.
- For "next step", read only `next` and the relevant step in `.system-builder/work-status.yaml`, then the matching section in `docs/development-plan.md`. Check actual code/PR/CI evidence before marking completion. Do not replay completed work.
- Start with a file listing and targeted symbol search (e.g. `rg -n`); read relevant functions, callers and tests, not entire large files or the full README/status history. Reuse retrieved context. Expand only when evidence requires it.
- Use current source and tests as the implementation contract; consult the relevant topic-specific doc via `docs/README.md` for intended behavior. Resolve contradictions explicitly.
- Prefer small patches, existing helpers and clear responsibility boundaries. Avoid new frameworks, speculative abstractions and unrelated formatting.
- Keep responses short: outcome, verification, limitations, PR link and next step if relevant. Ask only for decisions that materially block progress.

## Documentation
- Root README is an introduction and quickstart; use `docs/README.md` to select only the relevant reference document. Do not load all docs by default.
- Update the existing topic document before creating another. Keep one primary description of each contract; link instead of duplicating. Tool schemas and contract tests govern exact parameters and behavior.
- Historical change and verification notes describe their original baseline, not current support or CI status. Keep change-by-change detail out of README.

## Repository map
Python 3.12 MCP construction service using pinned FormBlocks and LDraw; PostgreSQL persistence, Google OAuth, web portal and MPD export. Paths below are relative to the repository root; module names refer to `lego_engine/`.

| Task | Start here | Related tests in `tests/` |
| --- | --- | --- |
| MCP tool schema, response, orchestration | `mcp_tools/` (one module per area; server setup and instructions in `mcp_server.py`, web routes in `web_routes.py`), then called engine method | `test_mcp_placement.py`, `test_mcp_catalog.py`, `test_mcp_connections.py` |
| Placement search, ranking, diagnostics | `placement_search.py`, `placement_diagnosis.py`, `symmetric_placement.py` (`engine.py` holds the public API), `placement_validation.py`, `placement_ranking.py`, `search_diagnostics.py` (opt-in explanations), `placement_report.py` (pose output), `placement_intent.py`, `relative_constraints.py`, `model_frame.py` | `test_placement_diagnostics.py`, `test_placement_filter_contract.py`, `test_placement_preferences.py`, `test_placement_ranking.py`, `test_search_diagnostics.py` |
| Unknown part search, multi-part steps | `construction_options.py`, `construction_space.py`, `build_steps.py` (poses from studs and repeats in `step_placement.py`, from named connectors in `connector_seat.py`, read-only summaries in `model_overview.py`) | `test_construction_options.py`, `test_construction_space.py`, `test_build_steps.py`, `test_connector_seat.py` |
| Connectors, geometry, collision | `mechanics.py`, `connector_profiles.py`, `ball_links.py` (a link between two balls), `connector_inspection.py` (addresses/observations), `connector_requirements.py` (hard address constraints), `tilted_rotations.py` (orientations at odd angles), `axle_engagement.py` (axles ending inside holes), `bar_holes.py` (bars in axle holes), `mechanical_contacts.py`, `mechanical_collision.py`; new source-recorded families go in `connector_family.py` / `connector_registry.py`; then family module (e.g. `stud_geometry.py`, `stud_clearance.py`, `curved_sockets.py`, `city_wheels.py`, `engine_cylinders.py`, `differentials.py`, `driving_rings.py`, `gear_mesh.py`, `drivetrain.py` (what turns together)) | `test_mechanical_validation_contract.py`, `test_connector_inspection.py`, `test_connector_requirements.py`, `test_multilevel_plates.py`, relevant family tests |
| Part identity, inventory, set coverage | `part_identity.py` (import and totals), `inventory_rows.py` (exact), `inventory_approximation.py` then the `*_variants.py` / `*_inventory.py` methods, `part_references.py` (ID to LDraw), `element_catalog.py`, `inventory.py`, `model_inventory.py`, `set_inventory.py`, `rebrickable_catalog.py`, `coverage*.py`; LDraw installation in `ldraw_install.py` | `test_part_identity.py`, `test_color_inventory.py`, `test_set_resolution.py`, `test_coverage*.py` |
| Joints and hinges (turning, swinging) | `joint_graph.py` (what moves), `swing.py`, `joint_edit.py`, `joints.py` (two-part shortcuts), `pin_hinges.py`, `click_hinges.py`, `brick_hinges.py`, `brick_swivel.py`, `rigid_assemblies.py` | `test_swing.py`, `test_joints.py`, `test_pin_hinges.py` |
| Test driving movements (read-only) | `motion.py` (bodies, joints and collisions from contacts), `motion_solver.py` (solver); portal page `web_drive.py`, `static/testdrive.js`; design in `docs/motion-design.md` | `test_motion.py`, `test_motion_solver.py`, `test_transmission.py`, `test_drive_browser.py` (Chromium) |
| Seats and sockets recovered from LDraw | `tube_seats.py`, `brick_sockets.py`, `stud_cavities.py`, `raised_studs.py`, `faceted_stud_clearance.py`, `bar_sockets.py`, `claw_clips.py`, `headwear.py`, `flower_seats.py`, `figure_seats.py`, `minifig_body.py`, `ball_joints.py`, `technic_primitives.py` (Technic holes and pins), `waisted_holes.py` | the matching `test_*.py` |
| Edits, symmetry, submodels | `model_edits.py` (mutations), `model_turn.py` (turning the whole model), `edit_validation.py` (replay without mutating), `part_transform.py`, `symmetry.py`, `submodels.py`, `submodel_mount.py` (mounting a draft with `on`), `submodel_transform.py`, `model_state.py`, `revision_diff.py` | `test_part_replacement.py`, `test_remove_parts.py`, `test_rotation_pivots.py`, `test_submodel*.py` |
| Preview / visual feedback | `preview.py`, `visual_feedback.py`, `diagnostic_preview.py`, `part_preview.py` (cells and connectors in `part_layout.py`), `thumbnail.py`, MCP response | `test_preview_response.py`, `test_visual_feedback.py`, `test_diagnostic_preview.py`, `test_thumbnail.py`, `test_part_layout_and_step_preview.py` |
| Parts table and part pictures in the portal | `web_inventory.py`, `static/inventory.js` | `test_web_inventory.py`, `test_auth.py` |
| New model page in the portal | `web_new_model.py` | `test_web_new_model.py` |
| Manual building in the portal | `manual_build.py`, `web_build.py`, `static/builder.js` (state and editing) with `static/builder/`: `view.js` (WebGL, camera, picking), `places.js` (search and moves), `input.js` (pointer, keys), `moving.js` (joint, slide, shock and aim tools, and which of them is open), `parts.js` (part list), `api.js`, `math.js` | `test_manual_build.py`, `test_builder_browser.py` (Chromium, `LEGO_TEST_BROWSER=1`) |
| Persistence, auth, portal | `postgres.py`, `migrate.py`, `oauth_store.py`, `auth.py`; portal: `web.py` (sign-in, sessions, shared services), `web_page.py` (page frame, headers), `static/portal.css`, `web_models.py`, `web_coverage.py`, `web_session.py`, `static/viewer.js` | `test_postgres.py`, `test_model_history.py`, `test_mcp_model_history.py`, `test_submodel_portal.py`, `test_auth.py`, `test_coverage_portal.py` |
| CI, deployment, release | `.github/workflows/ci.yml`, `release-image.yml` in same directory, `Dockerfile`, `compose.yaml`, `scripts/` | CI and container smoke test |

## Construction invariants
- The client expresses intent; the engine owns deterministic geometry, contact, collision, inventory and mutation validation. A mechanically valid pose is not necessarily the intended pose or physically assemblable.
- Keep LDraw coordinates (20 LDU per stud, 8 per plate, 24 per brick, Y down) distinct from semantic model-frame coordinates. Check instance anchor, orientation, revision and hard filters before changing geometry code.
- Distinguish missing identity/profile, exhausted inventory, invalid filters, bounded search, occupied contact, collision and wrong intent. A truncated search is not proof of impossibility. Reproduce the exact pose/constraints with diagnostics before modifying mechanics.
- Prefer geometry- or connector-family rules grounded in pinned source data, not part-number exceptions. Preserve negative collision/contact tests; never loosen validation just to make a reference set pass.
- Preserve exact inventory identity and color, owner isolation, revision checks, atomic edits/undo and snapshot compatibility. Do not silently substitute variants or bypass validation. Keep hard requirements separate from ranking preferences.
- Keep MCP contracts compatible where possible; update tool descriptions, relevant topic-specific docs and contract tests when behavior changes. Do not duplicate validation in the portal or MCP layer.
- Keep search, ranking, validation and state mutation separate; avoid growing central methods with unrelated policy.

## Verification without wasted work
- Local setup: `bash scripts/setup-dev.sh`, then source the printed `env.sh` (same pinned inputs as CI).
- Use `.github/workflows/ci.yml` as the authoritative setup and full verification recipe. Install `requirements.txt`; reuse pinned FormBlocks backend and LDraw inputs (`PYTHONPATH`, `LDRAW_ROOT`); use `scripts/fetch-test-ldraw.sh` as CI does. Do not download the catalog repeatedly or dump large meshes, CSVs or logs into context.
- Start with the smallest relevant regression: `python -m unittest discover -s tests -p 'test_placement_diagnostics.py' -v` (replace filename as appropriate; use the required environment). Add positive and negative cases for changed mechanical behavior, and MCP-level coverage for changed public contracts.
- For JavaScript changes: `node --check lego_engine/static/viewer.js`. For persistence/auth changes, use the PostgreSQL setup in CI. For export/deployment changes, use the relevant renderer/container checks.
- Changed connector recovery: run `python scripts/catalog-connectors.py update --mount`, review every removed and failed seat, and commit the record.
- Full suite: `python scripts/run-tests.py` with CI environment (test files run in parallel; each must work in its own process). Prefer one full CI run on the PR over repeated local full runs. Documentation-only changes need path/content review, not a local geometry or container build.
- If CI fails, inspect the failing step and relevant error first; do not fetch all logs or rerun unchanged failures blindly. Report tests not run, blocked or skipped separately from passes. Never claim CI success without checking the actual head commit.
- Use a branch and PR; do not merge, release, deploy or mutate live models unless requested. Keep status updates scoped to the current planned step; do not invent a DEV/REF step for an ad hoc change.

Keep this file compact. Put detailed design, coverage evidence and historical notes in existing docs; update this map when responsibilities move.
