"""Solid collision scanning and source-proven cavity refinements."""
from dataclasses import replace
from math import dist
from threading import RLock

import numpy as np

from app.connect import OverlapSettings, solid
from app.connect.overlap import measure
from app.connect.vec import add, scale, sub

from . import city_wheels, connector_registry, gear_mesh, joints, open_bores, stud_cavities

OVERLAP = OverlapSettings(enabled=True)
# Socket material this close to a seated ball is its snap grip, not a clash:
# at least 14 LDU from its centre, further for the large castor balls.
BALL_GRIP_RADIUS = 14.0
BALL_GRIP_DEPTH = 1.2
# An axle's arms and a pin reach this far from their centre line.
SHAFT_RADIUS = 6.5
# The recess for a pin's collar around the mouth of a pin hole.
COLLAR_RADIUS = 8.5
COLLAR_DEPTH = 4
# What each hole takes.
SHAFTS = {'axle_hole': ('axle', 'bar'), 'pin_hole': ('axle', 'pin', 'pin_friction')}
_SOLID_LOCK = RLock()


def tyre_solid(mechanics, part_id):
    profile = mechanics.wheel_profile(part_id)
    if profile is None or profile.channel_radius is None:
        return None
    shape = mechanics.solids.get(mechanics.info(part_id).name)
    if shape is None:
        return None
    return city_wheels.clear_tyre_bore(shape, profile)


def tyre_overlap(mechanics, a, a_pose, b, b_pose):
    # The voxelizer can fill the open bore on some tyres. Recheck that
    # exact seated pair with only the source-proven empty bore removed.
    # Compound profiles prove the bore throughout its width; that same
    # empty space also permits an axle to pass through the mounted wheel.
    for tyre, tyre_pose, rim, rim_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
        registry = mechanics.service.registry
        # The pose of an official assembly is the source's own word that the
        # two fit; their beads need not be resolvable by the solids.
        if mechanics.official_wheel_pose(tyre.name, tyre_pose, rim.name, rim_pose):
            return False
        profile = mechanics.wheel_profile(tyre.name.removesuffix('.dat'))
        if not (profile and profile.bore_bands) and not any(
            mate is not None and mate.residual < 1e-6
            for t in tyre.connectors if t.kind == city_wheels.TYRE
            for r in rim.connectors if r.kind == city_wheels.RIM
            for mate in (registry.mate(t.placed(tyre_pose), r.placed(rim_pose)),)
        ):
            continue
        tyre_sol = mechanics.tyre_solid(tyre.name.removesuffix('.dat'))
        rim_sol = mechanics.solids.get(rim.name)
        if tyre_sol is not None and rim_sol is not None:
            return solid.meet(tyre_sol, tyre_pose, rim_sol, rim_pose).depth > OVERLAP.tolerance
    return True


def bracket_solid(mechanics, part_id):
    info = mechanics.info(part_id)
    shape = mechanics.solids.get(info.name)
    part = mechanics.catalog_part(part_id)
    if shape is None or part is None or part.category.casefold() != 'bracket':
        return shape
    if not any(c.source == stud_cavities.BRACKET_SOURCE for c in info.connectors):
        return shape
    return stud_cavities.clear_bracket_cavity(
        shape, mechanics.root / 'parts' / f'{part_id}.dat', mechanics.service, info)


def bracket_overlap(mechanics, a, a_pose, b, b_pose):
    a_id, b_id = a.name.removesuffix('.dat'), b.name.removesuffix('.dat')
    if not any(c.source == stud_cavities.BRACKET_SOURCE for info in (a, b) for c in info.connectors):
        return True
    a_sol, b_sol = mechanics.bracket_solid(a_id), mechanics.bracket_solid(b_id)
    if a_sol is None or b_sol is None:
        return True
    if b_sol.grid.size < a_sol.grid.size:
        return solid.meet(b_sol, b_pose, a_sol, a_pose).depth > OVERLAP.tolerance
    return solid.meet(a_sol, a_pose, b_sol, b_pose).depth > OVERLAP.tolerance


def seated_stud_overlap(mechanics, a, a_pose, b, b_pose):
    a_sol, b_sol = mechanics.solids.get(a.name), mechanics.solids.get(b.name)
    if a_sol is None or b_sol is None:
        return True
    a_clear = stud_cavities.clear_seated_stud_cavities(a_sol,mechanics.service,a,a_pose,b,b_pose)
    b_clear = stud_cavities.clear_seated_stud_cavities(b_sol,mechanics.service,b,b_pose,a,a_pose)
    if a_clear is a_sol and b_clear is b_sol:
        return True
    if b_clear.grid.size < a_clear.grid.size:
        return solid.meet(b_clear,b_pose,a_clear,a_pose).depth > OVERLAP.tolerance
    return solid.meet(a_clear,a_pose,b_clear,b_pose).depth > OVERLAP.tolerance


def turntable_seated(mechanics, a, a_pose, b, b_pose):
    """Mated turntable halves turn freely; their snap fit overlaps at some angles."""
    registry = mechanics.service.registry
    return any(mate is not None and mate.residual < .002
               for first in a.connectors if first.kind.startswith('turntable_')
               for second in b.connectors if second.kind.startswith('turntable_')
               for mate in (registry.mate(first.placed(a_pose), second.placed(b_pose)),))


def ball_seat_overlap(mechanics, a, a_pose, b, b_pose):
    """False when a seated ball only overlaps the grip of its own socket."""
    registry = mechanics.service.registry
    for socket_part, socket_pose, ball_part, ball_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
        centres = [(socket.position, max(BALL_GRIP_RADIUS, ball.length + BALL_GRIP_DEPTH))
                   for socket in socket_part.connectors if socket.kind == 'ball_socket'
                   for ball in ball_part.connectors if ball.kind == 'ball'
                   for mate in (registry.mate(socket.placed(socket_pose), ball.placed(ball_pose)),)
                   if mate is not None and mate.residual < .002]
        if not centres:
            continue
        shape, other = mechanics.solids.get(socket_part.name), mechanics.solids.get(ball_part.name)
        if shape is None or other is None:
            return True
        filled = np.argwhere(shape.grid)
        cells = shape.origin + (filled + .5) * shape.step
        grid = shape.grid.copy()
        for centre, grip in centres:
            grid[tuple(filled[np.sum((cells - centre)**2, axis=1) <= grip**2].T)] = False
        return solid.meet(replace(shape, grid=grid), socket_pose, other, ball_pose).depth > OVERLAP.tolerance
    return True


def _mouths(info, hole):
    """The ends of a hole, as signs along its axis, that open out of the part.

    Where two holes of one part meet end to end there is no collar recess.
    """
    def ends(c):
        half = scale(c.axis, c.length / 2)
        return add(c.position, half), sub(c.position, half)

    inner = [point for other in info.connectors if other.kind == 'pin_hole' and other != hole
             for point in ends(other)]
    return [sign for sign, end in zip((1, -1), ends(hole))
            if not any(dist(end, point) < .01 for point in inner)]


def shaft_bore_overlap(mechanics, a, a_pose, b, b_pose):
    """False when an axle or pin only overlaps voxel fill that is really empty.

    That is inside the hole it sits in, or in line with a hole whose mouth has
    provably nothing beyond it, which a shaft may reach without entering.
    """
    registry = mechanics.service.registry
    for holed, holed_pose, shafted, shafted_pose in ((a, a_pose, b, b_pose), (b, b_pose, a, a_pose)):
        holes = [hole for hole in holed.connectors if hole.kind in SHAFTS
                 and any(shaft.kind in SHAFTS[hole.kind] for shaft in shafted.connectors)]
        bores = [hole for hole in holes
                 for shaft in shafted.connectors if shaft.kind in SHAFTS[hole.kind]
                 for mate in (registry.mate(shaft.placed(shafted_pose), hole.placed(holed_pose)),)
                 if mate is not None and mate.residual < .005]
        ends = [(hole, open_bores.open_ends(mechanics.service, holed.name, hole, SHAFT_RADIUS))
                for hole in holes]
        if not bores and not any(open_ for _, open_ in ends):
            continue
        shape, other = mechanics.solids.get(holed.name), mechanics.solids.get(shafted.name)
        if shape is None or other is None:
            return True
        filled = np.argwhere(shape.grid)
        cells = shape.origin + (filled + .5) * shape.step
        grid = shape.grid.copy()
        for hole in bores:
            offset = cells - hole.position
            along = np.abs(offset @ np.asarray(hole.axis))
            radial = np.sum(offset**2, axis=1) - along**2
            half = hole.length / 2
            empty = (along <= half) & (radial <= SHAFT_RADIUS**2)
            if hole.kind == 'pin_hole':
                # A pin's collar sits in the recess at either mouth of the hole.
                signed = offset @ np.asarray(hole.axis)
                for end in _mouths(holed, hole):
                    empty |= (end * signed <= half) & (end * signed >= half - COLLAR_DEPTH) & (radial <= COLLAR_RADIUS**2)
            grid[tuple(filled[empty].T)] = False
        for hole, open_ in ends:
            offset = cells - hole.position
            signed = offset @ np.asarray(hole.axis)
            radial = np.sum(offset**2, axis=1) - signed**2
            for end in open_:
                # Nothing of the part lies beyond this mouth, whatever the voxels say.
                grid[tuple(filled[(end * signed > hole.length / 2) & (radial <= SHAFT_RADIUS**2)].T)] = False
        return solid.meet(replace(shape, grid=grid), holed_pose, other, shafted_pose).depth > OVERLAP.tolerance
    return True


def clearing_refinement(mechanics, a, a_pose, b, b_pose):
    """Name the source-proven exception that explains a measured overlap, or None.

    Every collision check shares this list, so add new exceptions here. They are
    tried in order and the first that applies wins.
    """
    if turntable_seated(mechanics, a, a_pose, b, b_pose):
        return 'turntable_seat'
    if not ball_seat_overlap(mechanics, a, a_pose, b, b_pose):
        return 'ball_seat'
    if name := connector_registry.grip_refinement(mechanics, a, a_pose, b, b_pose, OVERLAP.tolerance):
        return name
    if not shaft_bore_overlap(mechanics, a, a_pose, b, b_pose):
        return 'shaft_bore'
    if not gear_mesh.mesh_overlap(mechanics, a, a_pose, b, b_pose, OVERLAP.tolerance):
        return 'gear_mesh'
    if not mechanics.tyre_overlap(a, a_pose, b, b_pose):
        return 'tyre_bore'
    if not mechanics.bracket_overlap(a, a_pose, b, b_pose):
        return 'bracket_cavity'
    if not mechanics.seated_stud_overlap(a, a_pose, b, b_pose):
        return 'seated_stud_cavity'
    return None


def bodies_overlap(mechanics, a, a_pose, b, b_pose):
    with _SOLID_LOCK:
        previous = solid.current()
        solid.use(mechanics.solids)
        try:
            found = measure(a, a_pose, b, b_pose, OVERLAP)
            return (found is not None and found.kind == 'overlap'
                    and clearing_refinement(mechanics, a, a_pose, b, b_pose) is None)
        finally:
            solid.use(previous)


def scan_collisions(mechanics, info, pose, near, evidence, record, *, extra_checks=0):
    """Return verified, unknown or rejected; restore the shared solid store."""
    with _SOLID_LOCK:
        previous = solid.current()
        solid.use(mechanics.solids)
        try:
            collision = 'verified'
            first_blocker = False
            remaining = extra_checks
            if extra_checks and evidence is not None:
                evidence.update(collision_blockers=[], extra_collision_checks=0,
                                extra_collision_check_budget=extra_checks)
            # A posed joint is checked as its separate rigid halves.
            pairs = ((piece, moving, moving_pose, fixed, fixed_pose)
                     for piece in near
                     for moving, moving_pose in joints.bodies(info, pose)
                     for fixed, fixed_pose in joints.bodies(piece.info, piece.pose))
            for piece, moving, moving_pose, fixed, fixed_pose in pairs:
                if first_blocker:
                    if not remaining:
                        return 'rejected'
                    remaining -= 1
                    evidence['extra_collision_checks'] += 1
                overlap = measure(moving, moving_pose, fixed, fixed_pose, OVERLAP)
                if overlap is not None and overlap.kind == 'overlap':
                    reason = clearing_refinement(mechanics, moving, moving_pose, fixed, fixed_pose)
                    if evidence is not None:
                        pair = {'instance_id':piece.key, 'ldraw_id':fixed.name,
                                'raw_overlap_depth_ldu':overlap.depth, 'raw_overlap_volume_ldu3':overlap.volume,
                                'geometry_basis':'solid_overlap' if overlap.volume is not None else 'slab_fallback',
                                'status':'rejected' if reason is None else 'cleared_by_refinement',
                                'refinement':reason}
                        record('collision_pairs', pair)
                        if reason is None:
                            if not first_blocker:
                                evidence['blocking_collision'] = pair
                            if extra_checks:
                                record('collision_blockers', pair)
                    if reason is None:
                        if not extra_checks or evidence is None:
                            return 'rejected'
                        first_blocker = True
                        continue
                if mechanics.solids.get(moving.name) is None or mechanics.solids.get(fixed.name) is None:
                    collision = 'unknown'
                    if evidence is not None:
                        record('unknown_geometry', {'instance_id':piece.key, 'ldraw_id':fixed.name,
                               'moving_solid_missing':mechanics.solids.get(moving.name) is None,
                               'existing_solid_missing':mechanics.solids.get(fixed.name) is None})
            if evidence is not None:
                evidence['collision_scan_complete'] = True
        finally:
            solid.use(previous)
    return 'rejected' if first_blocker else collision
