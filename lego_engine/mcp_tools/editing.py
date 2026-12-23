"""MCP tools: Changing mounted parts: joints, transforms, replacement and undo."""
from typing import Annotated, Literal

from pydantic import Field

from ..part_transform import PartReplacement, PartTransform, SubmodelTransform, MAX_CHANGES


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta)
    def set_joint_angle(model_id: str, expected_revision: int, instance_id: str,
                        angle_deg: Annotated[float, Field(ge=-360, le=360)],
                        fixed_side: Literal['auto', 'first', 'second'] = 'auto',
                        dry_run: bool = False) -> dict[str, object]:
        """Turn a jointed two-part assembly, such as hinge plate 73983 or a turntable.

        Only joints with an upright (LDraw Y) axis are supported: swivel hinges
        and turntables, not tilting hinges (for separate hinge, clip and bar or
        turntable parts use swing_parts). Other joints on the same axis turn
        along with it, so a wall on several hinges moves as one. angle_deg is the absolute angle of
        the second half from the part's source pose (0 = as first placed),
        positive about LDraw +Y. Parts mounted on the moving half are carried
        with it. fixed_side keeps one half still; auto keeps the half holding
        the earliest built neighbour. A blocked angle, a part bridging both
        halves, or any resulting collision rejects the whole change. Use
        dry_run first; undo reverts it. Attach further parts with
        find_placements and anchor_id as usual: studs follow the joint angle.
        On a turned half leave quarter_turns unset, since it is world aligned.
        """
        return engine.set_joint_angle(model_id, expected_revision, instance_id, angle_deg,
                                      fixed_side=fixed_side, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def swing_parts(model_id: str, expected_revision: int, instance_id: str,
                    on_instance_id: str,
                    rotate_deg: Annotated[float, Field(ge=-360, le=360)],
                    dry_run: bool = False,
                    axis_ldraw: Annotated[list[float], Field(min_length=3, max_length=3)] | None = None
                    ) -> dict[str, object]:
        """Turn parts about the joint between two touching parts.

        Works for bars in clips, click hinges, swivel and tilt hinges,
        turntables, ball joints and a part held by one stud. A ball joint turns
        about any line, so give axis_ldraw (a direction through the ball) for
        it; omit it for every other joint. instance_id is the part at the
        joint that moves; on_instance_id is the part it touches that stays.
        Everything mounted on the moving part follows, including further hinges
        and one-piece joints on the same axis. rotate_deg is relative to the current pose, positive
        about the returned axis_ldraw through pivot_ldu. Click hinges accept
        only their tooth angles (usually steps of 22.5). joint_locked means the
        two parts do not turn on one line, joint_bridged that something else
        holds the sides together, and any collision rejects the whole change.
        The movement path itself is not checked. Use dry_run first; undo
        reverts it. For a one-piece hinge such as 73983 use set_joint_angle.
        """
        return engine.swing_parts(model_id, expected_revision, instance_id, on_instance_id,
                                  rotate_deg, axis_ldraw=axis_ldraw, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def transform_parts(model_id: str, expected_revision: int,
                        changes: Annotated[list[PartTransform], Field(min_length=1, max_length=MAX_CHANGES)],
                        dry_run: bool = False) -> dict[str, object]:
        """Correct selected existing instances together without changing part IDs or stock.

        Set the model frame first. Each change can rotate by signed quarter turns
        about one axis: rotate_x_deg (frame right), rotate_y_deg (frame down),
        rotate_z_deg (frame back). Default pivot is the centre of local geometry
        bounds (so an off-centre LDraw origin may move while the part stays centred); supply
        pivot_local_ldu [x,y,z] in the part's original LDraw-local coordinates,
        e.g. a connector centre from preview_part(show_connectors=true), or
        [0,0,0] for the old origin-based rotation.
        The pivot is fixed during rotation; returned changes report previous
        and final pivot_position_ldu separately from the LDraw origin.
        Then translate_frame_ldu [right, up,
        forward] or translate_studs
        {right, left, forward, backward} (20 LDU per horizontal stud).
        Exact by default; set snap={"axes":["up"]} on a change for connector-aware
        rotation with height adjustment. Other axes (right, forward) require
        explicit permission. max_distance_ldu defaults to 20 (maximum 80).
        Snap can shift the pivot by the permitted correction but never changes orientation.
        Exact requests never silently move;
        a failed pure rotation searches all three frame axes within 20 LDU
        and may return suggested_transform or suggested_alternatives (exact
        replayable changes including resolved pivot); suggestion_search reports
        search completeness. Compare alternatives using preview_transforms.
        Snap returns resolved_changes; equally ranked alternatives require a
        new explicit exact request. Search limits never commit partial results.
        All final poses must pass the existing validator in original build order;
        other parts never move automatically. dry_run validates without committing.
        Invalid final geometry returns valid=false with a diagnostic; success
        commits one revision, invalidates candidates and can be undone as a unit.
        """
        return engine.transform_parts(model_id, expected_revision, changes, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def transform_submodel(model_id: str, expected_revision: int, submodel_id: str,
                           transform: SubmodelTransform, dry_run: bool = False) -> dict[str, object]:
        """Move/rotate every member (including descendants) of a mounted group rigidly.

        Use the mounted submodel_id from add_submodel/inspect_model, not the
        draft model ID. Set the parent model frame first. Quarter-turn
        rotations use frame axes; translate_frame_ldu [right,up,forward]
        or translate_studs uses the same conventions as transform_parts.
        Default pivot is the combined local geometry bounds centre, including
        nested members. Set pivot_instance_id to explicitly use a member's
        origin; pivot_local_ldu selects a point in that member's coordinates
        (first member if not specified). The pivot positions before/after are
        returned for rotations.
        Failed pure rotations suggest exact whole-group corrections within
        20 LDU on all frame axes (suggested_transform or suggested_alternatives;
        suggestion_search reports completeness). Preview each exact suggestion
        using preview_submodel_transform. Set snap={"axes":["right","up","forward"]}
        to allow automatic nearest validated group translation (default axes
        [up], max_distance_ldu=20, max 80). Snap never changes orientation;
        resolved_transform is an exact replay at the same revision. Tied
        alternatives or incomplete search never commit. All internal contacts,
        collisions and dependent later pieces must validate. No other part moves.
        dry_run leaves revision unchanged. Undo reverses the whole correction.
        """
        return engine.transform_submodel(model_id, expected_revision, submodel_id, transform,
                                         dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def detach_submodel(model_id: str, expected_revision: int, submodel_id: str,
                        dry_run: bool = False) -> dict[str, object]:
        """Remove a mounted group and its descendants atomically, releasing physical stock.

        Reject if any remaining piece or submodel loses its required contact.
        Does not detach/move dependent parts automatically or modify the
        original draft. No new draft is created. dry_run validates without
        modification; undo restores the entire removed group in place.
        """
        return engine.detach_submodel(model_id, expected_revision, submodel_id,
                                      dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def replace_parts(model_id: str, expected_revision: int,
                      changes: Annotated[list[PartReplacement], Field(min_length=1, max_length=MAX_CHANGES)],
                      dry_run: bool = False) -> dict[str, object]:
        """Replace one or more mounted parts or colors without dismantling.

        Each change selects an instance_id and supplies part_id, color or both.
        Omitted values remain unchanged. Preserve all instance IDs, exact poses
        and build order; no frame is required. Validate final stock, allowed
        parts and mechanical connections (including later mounted parts).
        An invalid batch never commits. dry_run validates without modification;
        a successful changed batch commits one revision and can be undone.
        A different part requiring a different pose is not automatically moved.
        """
        return engine.replace_parts(model_id, expected_revision, changes, dry_run=dry_run, owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def undo(model_id: str, expected_revision: int) -> dict[str, object]:
        """Undo the latest transform, replacement or submodel edit as a unit; otherwise remove the last mounted part or group."""
        return engine.undo(model_id, expected_revision, owner=owner())
