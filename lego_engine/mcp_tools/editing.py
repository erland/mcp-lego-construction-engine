"""MCP tools: Changing mounted parts: joints, transforms, replacement and undo."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..part_transform import PartReplacement, PartTransform, SubmodelTransform, MAX_CHANGES


class BallReach(BaseModel):
    """Two towballs and how far apart a turn should put them."""
    model_config = ConfigDict(extra='forbid')
    ball_instance_id: str
    target_instance_id: str
    distance_ldu: float = Field(gt=0, le=2000, description='Socket spacing of the link: 100 for 2739a and 32005')


class Sliding(BaseModel):
    """A part that slides, such as a steering rack, and how far."""
    model_config = ConfigDict(extra='forbid')
    instance_id: str
    axis_ldraw: list[float] = Field(min_length=3, max_length=3, description='Direction of positive slide_ldu')
    min_ldu: float = Field(ge=-1000, le=0, description='Travel backwards from where the part is now')
    max_ldu: float = Field(ge=0, le=1000, description='Travel forwards from where the part is now')


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta

    @server.tool(structured_output=True, meta=tool_meta)
    def set_joint_angle(model_id: str, expected_revision: int, instance_id: str,
                        angle_deg: Annotated[float, Field(ge=-360, le=360)] | None = None,
                        fixed_side: Literal['auto', 'first', 'second'] = 'auto',
                        dry_run: bool = False,
                        bend_deg: Annotated[list[float], Field(min_length=2, max_length=2)] | None = None,
                        aim_instance_id: str | None = None,
                        ) -> dict[str, object]:
        """Turn a one-piece two-part assembly with an upright axis: swivel hinge or turntable.

        angle_deg is absolute from the part's source pose, positive about LDraw +Y.
        Parts on the moving half follow; fixed_side=auto keeps the earlier-built side
        still. A collision or a bridged joint rejects the change. dry_run first; undo
        reverts. Separate hinge, clip-and-bar or turntable parts use swing_parts.
        For a mounted universal joint give bend_deg=[x, y] instead of angle_deg: the
        absolute bend about its two cross arms, at most 45 degrees between the shafts;
        what is on the far end follows. Rather than working the angles out, give
        aim_instance_id: another universal joint (both are bent along the line between
        them) or a part with a hole whose axis points at this joint. The answer has
        bends_deg, distance_ldu and, once applied, the axles that reach, each with a
        placement_id for add_part; none when the distance fits no axle length.
        """
        return engine.set_joint_angle(model_id, expected_revision, instance_id, angle_deg,
                                      bend_deg=bend_deg, fixed_side=fixed_side, dry_run=dry_run,
                                      owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def swing_parts(model_id: str, expected_revision: int, instance_id: str,
                    on_instance_id: str | None = None,
                    rotate_deg: Annotated[float, Field(ge=-360, le=360)] | None = None,
                    dry_run: bool = False,
                    axis_ldraw: Annotated[list[float], Field(min_length=3, max_length=3)] | None = None,
                    reach: BallReach | None = None,
                    slide_ldu: Annotated[float, Field(ge=-2000, le=2000)] | None = None) -> dict[str, object]:
        """Turn parts about the joint between two touching parts.

        For bars in clips, click hinges, swivel and tilt hinges, turntables, ball
        joints and a part on one stud. instance_id moves, on_instance_id stays;
        everything mounted on the moving part follows. rotate_deg is relative, about
        the returned axis through pivot_ldu; a ball joint also needs axis_ldraw.
        Click hinges take only tooth angles. joint_locked, joint_bridged or any
        collision rejects the change; the movement path is not checked. dry_run first;
        undo reverts. Leave out rotate_deg to change nothing and get
        free_ranges_deg, the relative angles accepted when sampled every step_deg
        (a range past 180 continues, as [150, 210]). For one-piece hinges such as 73983 use set_joint_angle.
        To fit a link between two balls, give reach instead of rotate_deg: the
        answer lists the exact rotate_deg values (none, one or two) that put the
        ball carried by the moving side distance_ldu from the other ball, whether
        each is accepted, and the reachable distances. Nothing changes; call again
        with the chosen rotate_deg, then find_placements finds the link.
        To slide a part declared with set_mechanism, give only instance_id and
        slide_ldu (relative). Everything hanging together with it goes along, up to
        fixed parts; offset_ldu reports where it now stands. With fixed parts
        declared, a link between two balls stays its length: the side at its far
        end turns where it meets the fixed parts, as listed in solved, so one call
        steers. beyond_travel, held_by_fixed_part (a carried part holds on to a
        fixed one), link_cannot_reach, link_cannot_follow (more than one joint
        would have to move), link_side_locked, link_end_is_fixed or a collision
        rejects it all. Only a slide moves links this way, not a turn.
        A shock absorber held at both ends follows both a turn and a slide: it
        tilts and is pushed together, or shock_beyond_travel with its travel
        (6.5L and 9L thick 20 LDU, 11L/9L 34, 9L and 11L 40, 10L and 18L 60).
        Longer ones are the -f1 parts, such as 41475-f1. slide_ldu on the shock
        itself changes its length (negative is shorter).
        """
        return engine.swing_parts(model_id, expected_revision, instance_id, on_instance_id,
                                  rotate_deg, axis_ldraw=axis_ldraw, dry_run=dry_run, owner=owner(),
                                  reach=None if reach is None else reach.model_dump(), slide_ldu=slide_ldu)

    @server.tool(structured_output=True, meta=tool_meta)
    def set_mechanism(model_id: str, expected_revision: int,
                      fixed: Annotated[list[str], Field(max_length=128)] | None = None,
                      sliders: Annotated[list[Sliding], Field(max_length=32)] | None = None) -> dict[str, object]:
        """Say which mounted parts stand still or slide, before moving joints.

        swing_parts and set_joint_angle then never move those parts: a turn that
        would is refused as fixed_part_would_move. Without it a swing can carry the
        whole frame along through a linkage.
        sliders are parts that move along a line, such as a rack; swing_parts with
        slide_ldu moves them. They cannot be read from the contacts, so they are
        declared with their travel, counted from where the part is now.
        Both lists are replaced: give all of them every time, leaving one out
        clears it. inspect_model reports them as mechanism, with offset_ldu.
        transform_parts is not affected; declare again after moving a slider so.
        """
        return engine.set_mechanism(model_id, expected_revision, fixed or [],
                                    [s.model_dump() for s in sliders or []], owner=owner())

    @server.tool(structured_output=True, meta=tool_meta)
    def transform_parts(model_id: str, expected_revision: int,
                        changes: Annotated[list[PartTransform], Field(min_length=1, max_length=MAX_CHANGES)] | None = None,
                        submodel_id: str | None = None,
                        transform: SubmodelTransform | None = None,
                        dry_run: bool = False) -> dict[str, object]:
        """Move or rotate mounted parts, or a whole mounted group, keeping part, colour and stock.

        Give changes (parts moved together) or submodel_id with transform (the group,
        nested groups included, as one rigid body; its id is from inspect_model).
        Needs set_model_frame. rotate_x_deg (about right), rotate_y_deg (down) and
        rotate_z_deg (back) are quarter turns about the geometry centre of the part or
        group, or pivot_local_ldu in its own coordinates (a group also takes
        pivot_instance_id); then translate_frame_ldu [right,up,forward] or
        translate_studs {right,left,forward,backward}. Nothing moves beyond that
        unless snap={"axes":["up"],"max_distance_ldu":20} allows a correction along
        the named axes. A failed pure rotation may return suggested_transform or
        suggested_alternatives to replay or compare with preview_changes. All poses
        must validate or nothing changes. dry_run checks without committing; undo reverts.
        """
        if changes is not None:
            if submodel_id is not None or transform is not None:
                raise ValueError('Give changes, or submodel_id with transform')
            return engine.transform_parts(model_id, expected_revision, changes, dry_run=dry_run, owner=owner())
        if submodel_id is None or transform is None:
            raise ValueError('Give changes, or submodel_id with transform')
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
