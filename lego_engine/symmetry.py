"""Mirror rigid placement pairs in an anchor's local frame."""
from app.connect import Pose
from app.connect.vec import matmul

AXES = {'x': 0, 'z': 2}
EPSILON = 0.001


def reflect(point, axis):
    return tuple(-value if i == axis else value for i, value in enumerate(point))


def reflection_matrix(axis):
    return tuple((-1 if row == axis else 1) if row == col else 0
                 for row in range(3) for col in range(3))


def mesh_mirror_axes(service, name):
    """Recognize local mirror planes in the complete LDraw vertex cloud."""
    walker, _ = service.walker()
    walk = walker.walk(name)
    if not walk.found or walk.missing or walk.cycles:
        return ()
    points = {tuple(round(value, 3) for value in triangle[i:i+3])
              for triangle in walk.mesh.triangles for i in (0, 3, 6)}
    return tuple(axis for axis in AXES.values()
                 if points and all(reflect(point, axis) in points for point in points))


def mirror_pose(pose, anchor_axis, part_axis):
    # Two reflections give a proper rotation (determinant +1).
    rotation = matmul(matmul(reflection_matrix(anchor_axis), pose.rotation),
                      reflection_matrix(part_axis))
    return Pose(rotation, reflect(pose.translation, anchor_axis))
