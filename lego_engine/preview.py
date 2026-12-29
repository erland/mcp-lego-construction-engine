"""Revision-bound WebGL preview using the pinned FormBlocks LDraw mesh pipeline."""
import struct

import numpy as np
from app.connect import Pose

from . import joints, telescopic
from app.mesh import MeshError, part_mesh, placement_to_scene

# Fixed binary format: magic, vertex count, min/max scene XYZ, interleaved vertices.
HEADER = struct.Struct('<4sI6f')
VERTEX = np.dtype([('position', '<f4', 3), ('normal', '<f4', 3), ('color', 'u1', 4)])
MAX_TRIANGLES = 500_000


class PreviewUnavailable(ValueError):
    pass


def preview(engine, model_id, revision, owner):
    # inspect_model checks ownership and returns a detached revision snapshot.
    model = engine.inspect_model(model_id, owner=owner)
    if revision != model['revision']:
        raise ValueError('Stale revision: current revision is ' + str(model['revision']))
    return preview_snapshot(engine, model)


def rigid_rows(engine, piece):
    """One row per rigid mesh; a posed joint or pushed-together shock is drawn as its parts."""
    angle, compression = piece.get('joint_angle_deg'), piece.get('compression_ldu')
    if not angle and not compression:
        return (piece,)
    info = engine.mechanics.info(telescopic.geometry_id(piece['ldraw_id'], compression) if compression
                                 else joints.geometry_id(piece['ldraw_id'], angle))
    pose = Pose.from_ldraw(piece['position_ldu'], piece['rotation_ldraw'])
    return tuple({**piece, 'ldraw_id': child.name.removesuffix('.dat'),
                  'position_ldu': world.translation, 'rotation_ldraw': world.rotation}
                 for child, world in joints.drawn(info, pose))


def preview_snapshot(engine, model, *, solid_rgb=None, highlight_ids=(), instance_rgba=None):
    if not model['pieces']:
        raise PreviewUnavailable('Modellen har inga delar ännu.')

    library = engine.mechanics.library
    model = {**model, 'pieces': [row for piece in model['pieces'] for row in rigid_rows(engine, piece)]}
    colours = library.colours()
    meshes = {}
    count = 0
    for piece in model['pieces']:
        part_id = piece['ldraw_id']
        if part_id not in meshes:
            try:
                mesh = part_mesh(library, part_id)
            except MeshError as exc:
                raise PreviewUnavailable('Delarnas visningsgeometri kunde inte läsas.') from exc
            if not mesh.triangle_count or mesh.warnings:
                raise PreviewUnavailable('En del saknar fullständig visningsgeometri.')
            meshes[part_id] = mesh
        count += meshes[part_id].triangle_count
        if count > MAX_TRIANGLES:
            raise PreviewUnavailable('Modellen är för stor för 3D-förhandsvisningen.')

    def rgba(code, current):
        if code == 16:
            code = current
        color = colours.describe(code)
        value = '#A0A5A9' if code == 16 else color.value
        return (*bytes.fromhex(value[1:]), color.alpha if code != 16 else 255)

    vertices = np.empty(count * 3, dtype=VERTEX)
    offset = 0
    for piece in model['pieces']:
        mesh = meshes[piece['ldraw_id']]
        transform = placement_to_scene(piece['position_ldu'], piece['rotation_ldraw'])
        n = len(mesh.positions)
        target = vertices[offset:offset + n]
        target['position'] = mesh.positions @ transform[:3, :3].T + transform[:3, 3]
        target['normal'] = mesh.normals @ transform[:3, :3].T
        if instance_rgba is not None and piece.get('instance_id') in instance_rgba:
            target['color'] = instance_rgba[piece['instance_id']]
        elif piece.get('instance_id') in highlight_ids:
            target['color'] = (255, 80, 175, 255)
        elif solid_rgb is not None and not piece.get('_keep_color',False):
            target['color'] = (*solid_rgb, 255)
        else:
            for code in np.unique(mesh.colours):
                target['color'][np.repeat(mesh.colours == code, 3)] = rgba(int(code), piece['color'])
        offset += n

    positions = vertices['position']
    if not np.isfinite(positions).all() or not np.isfinite(vertices['normal']).all():
        raise PreviewUnavailable('Modellen innehåller ogiltig visningsgeometri.')
    lower, upper = positions.min(axis=0), positions.max(axis=0)
    return HEADER.pack(b'LEGO', len(vertices), *lower, *upper) + vertices.tobytes()

def mesh_bounds(meshes):
    bounds = np.array([HEADER.unpack_from(mesh)[2:] for mesh in meshes])
    return (*bounds[:, :3].min(axis=0), *bounds[:, 3:].max(axis=0))


def combine_meshes(base, addition):
    count = HEADER.unpack_from(base)[1] + HEADER.unpack_from(addition)[1]
    if count > MAX_TRIANGLES * 3:
        raise PreviewUnavailable('Modellen är för stor för 3D-förhandsvisningen.')
    return HEADER.pack(b'LEGO', count, *mesh_bounds([base, addition])) + base[HEADER.size:] + addition[HEADER.size:]
