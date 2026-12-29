"""The geometry a part has in the state it was left in."""
from . import joints, telescopic, universal_joint


def geometry_id(part_id, angle=None, compression=None, bend=None):
    """A joint turned, a shock pushed together or a universal joint bent."""
    if bend:
        return universal_joint.geometry_id(part_id, bend)
    if compression:
        return telescopic.geometry_id(part_id, compression)
    return joints.geometry_id(part_id, angle)


def row_geometry_id(row, part_id=None):
    """The same from a row of inspect_model."""
    return geometry_id(part_id or row['ldraw_id'], row.get('joint_angle_deg'),
                       row.get('compression_ldu'), row.get('bend_deg'))


def is_posed(row):
    return any(row.get(key) for key in ('joint_angle_deg', 'compression_ldu', 'bend_deg'))
