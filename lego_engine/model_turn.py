"""Turning a whole model, and how a first part had better stand.

A rigid turn keeps every contact and clearance, so nothing is checked again
but the construction space; declared sliders turn with their parts.
"""
from dataclasses import replace

from app.connect import Pose
from app.connect.vec import add, sub

from . import construction_space
from .joint_graph import snapped

HOLES = frozenset({'pin_hole', 'axle_hole'})
# Tipping a part whose holes point up so that they face the front, long side across.
LONG_ALONG_X = (1, 0, 0, 0, 0, -1, 0, 1, 0)
LONG_ALONG_Z = (0, 0, 1, 1, 0, 0, 0, 1, 0)


def standing(info):
    """The pose for a part placed first: a beam drawn lying flat is stood on its side.

    A beam here is a part with two or more holes, all pointing up, and nothing
    else to connect with, so bricks and plates with holes are left as drawn.
    """
    holes = info.connectors
    if len(holes) < 2 or any(c.kind not in HOLES or abs(c.axis[1]) < .999 for c in holes):
        return Pose()
    wide, deep = (max(c.position[i] for c in holes) - min(c.position[i] for c in holes) for i in (0, 2))
    return Pose.from_ldraw((0, 0, 0), LONG_ALONG_X if wide > deep else LONG_ALONG_Z)


def turn(engine, model_id, expected_revision, rotation, *, owner=None):
    """Rotate every part about the first one's origin, as one revision."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        if not model.pieces:
            raise ValueError('Model is empty')
        refused = {'revision': model.revision, 'valid': False, 'applied': False}
        if model.submodels:
            return {**refused, 'diagnostic': {'reason': 'detach_from_submodel_first'}}
        by, pivot = Pose.from_ldraw((0, 0, 0), rotation), model.pieces[0].pose.translation

        def turned(point):
            return add(by.point(sub(point, pivot)), pivot)

        poses = [snapped(Pose(by.compose(p.pose).rotation, turned(p.pose.translation))) for p in model.pieces]
        if any(construction_space.check(engine, model, p.part_id, pose) for p, pose in zip(model.pieces, poses)):
            return {**refused, 'diagnostic': {'reason': 'outside_construction_space'}}
        sliders = [replace(s, axis=tuple(round(v, 12) + 0.0 for v in by.direction(s.axis)),
                           origin=turned(s.origin)) for s in model.sliders]
        snapshot = engine._registry.snapshot(model)
        rows = [{**row, 'pose': [*pose.translation, *pose.rotation]}
                for row, pose in zip(snapshot['pieces'], poses)]
        declared = snapshot.get('mechanism')
        state = {**snapshot, 'pieces': rows, 'transform_undo': None}
        if declared and sliders:
            state['mechanism'] = {**declared, 'sliders': [s.data() for s in sliders]}
        rebuilt = engine._registry.restore(model.owner, model.revision, state)
        model.transform_undo = {'kind': 'model_turn', 'submodel_id': None,
                                'instance_ids': [p.id for p in model.pieces], 'pieces': snapshot['pieces'],
                                'submodels': snapshot.get('submodels', {}), 'mechanism': declared or {}}
        model.pieces, model.index, model.sliders = rebuilt.pieces, rebuilt.index, rebuilt.sliders
        return {**engine._registry.changed(model_id, model, keep_transform_undo=True),
                'valid': True, 'applied': True}
