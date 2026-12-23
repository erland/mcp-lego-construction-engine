"""Bounded visual selection and x-ray overlays; never changes the mechanical model."""
from math import isfinite
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field
import numpy as np
from app.connect import Pose
from app.connect.spatial import placed_box, SpatialHash
from . import joints
from app.mesh.scene import TO_SCENE

from .model_frame import ModelFrame
from .connector_inspection import describe_profile, MAX_NUMBERED_CONNECTORS
from .preview import preview_snapshot, PreviewUnavailable
from .thumbnail import (model_pixels, png, COMPARISON_WIDTH, COMPARISON_HEIGHT,
                        DETAIL_WIDTH, DETAIL_HEIGHT, WIDTH, HEIGHT)

MAX_HIGHLIGHTS = 16
MAX_HIDDEN = 64
MAX_CONNECTOR_MARKERS = 128


class VisualSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    highlight_instance_ids: Annotated[list[str],Field(max_length=MAX_HIGHLIGHTS)] = Field(default_factory=list)
    hide_instance_ids: Annotated[list[str],Field(max_length=MAX_HIDDEN)] = Field(default_factory=list)
    focus_bounds_ldu: tuple[tuple[float,float,float],tuple[float,float,float]] | None = None
    highlight_recent: Annotated[int, Field(ge=0,le=MAX_HIGHLIGHTS)] = 0
    show_connectors: bool = False

    def options(self):
        return dict(highlight_ids=self.highlight_instance_ids,hide_ids=self.hide_instance_ids,
                    bounds=self.focus_bounds_ldu,recent=self.highlight_recent,show_connectors=self.show_connectors)


def row_geometry(row):
    return joints.geometry_id(row['ldraw_id'], row.get('joint_angle_deg'))


def validate_bounds(bounds):
    if len(bounds) != 2 or any(len(v)!=3 for v in bounds) or any(
            not isfinite(lo) or not isfinite(hi) or hi < lo for lo,hi in zip(*bounds)):
        raise ValueError('Bounds must be finite and ordered as [min_xyz, max_xyz]')


def intersects(a,b):
    return all(lo <= upper and lower <= hi for lo,hi,lower,upper in zip(*a,*b))


def piece_bounds(engine, piece):
    info = engine.mechanics.info(joints.geometry_id(
        piece.get('ldraw_id', piece['part_id']), piece.get('joint_angle_deg')))
    pose = Pose.from_ldraw(piece['position_ldu'],piece['rotation_ldraw'])
    return placed_box(pose,info.shape.bounds) if info.shape.bounds is not None else None


def reference_preview_notice(pieces):
    """Warn when the rendered geometry or printed appearance is approximate."""
    omitted = sum(p.get('mechanical_reference', {}).get('rendered_decoration') == 'omitted'
                  for p in pieces)
    return {**({'geometry_approximate': True} if any(p.get('geometry_approximate') for p in pieces) else {}),
            **({'rendered_decoration': 'omitted', 'decoration_omitted_count': omitted} if omitted else {})}


def select_scene(engine, snapshot, *, highlight_ids=(), hide_ids=(), bounds=None, recent=0,
                 show_connectors=False, new_pieces=(), dim=False, scope_ids=None):
    """Select whole instances intersecting the LDraw region (not a geometric cut)."""
    original = snapshot['pieces']
    known = {p['instance_id'] for p in original}
    scoped = original if scope_ids is None else [p for p in original if p['instance_id'] in scope_ids]
    selectable = {p['instance_id'] for p in scoped}
    highlight_ids, hide_ids = list(highlight_ids), list(hide_ids)
    if not 0 <= recent <= MAX_HIGHLIGHTS:
        raise ValueError('Recent highlight count must be 0–16')
    if recent:
        highlight_ids = list(dict.fromkeys(highlight_ids+[p['instance_id'] for p in scoped[-recent:]]))
    if (len(highlight_ids)>MAX_HIGHLIGHTS or len(set(highlight_ids))!=len(highlight_ids)
            or len(hide_ids)>MAX_HIDDEN or len(set(hide_ids))!=len(hide_ids)):
        raise ValueError('Select at most 16 distinct highlights and 64 hidden instances')
    if not set(highlight_ids+hide_ids)<=selectable:
        raise ValueError('Unknown visual instance')
    if set(highlight_ids)&set(hide_ids):
        raise ValueError('Cannot highlight and hide the same instance')
    if bounds is not None:
        validate_bounds(bounds)
    visible = []
    unknown = 0
    for p in scoped:
        if p['instance_id'] in hide_ids:
            continue
        if bounds is not None:
            box = piece_bounds(engine,p)
            if box is None:
                unknown += 1
                continue
            if not intersects(box,bounds):
                continue
        visible.append(p)
    selected = {p['instance_id']:p for p in visible}
    if any(i not in selected for i in highlight_ids):
        raise ValueError('Highlighted instance is outside the focus region')
    # Candidate additions always remain visible, even outside focus, so an
    # inappropriate focus cannot hide the candidate being compared.
    additions = [{**p,'instance_id':f'candidate-{i+1}', '_keep_color':True} for i,p in enumerate(new_pieces)]
    visible += additions
    if not visible:
        raise PreviewUnavailable('No visible pieces in the selected region')
    labels = []
    numbered = []
    for i,ident in enumerate(highlight_ids,1):
        p = selected[ident]
        box = piece_bounds(engine,p)
        origin = p['position_ldu'] if box is None else [(a+b)/2 for a,b in zip(*box)]
        numbered.append((TO_SCENE @ np.array(origin)).tolist())
        labels.append({'number':i,'instance_id':ident,'part_id':p['part_id'],'color':p['color']})
    connectors = []
    total = 0
    unknown_connectors = []
    if show_connectors:
        targets = [selected[i] for i in highlight_ids]+additions
        if not targets:
            raise ValueError('Select highlighted instances to show known connectors')
        index = SpatialHash()
        for order, p in enumerate(original):
            pose = Pose.from_ldraw(p['position_ldu'], p['rotation_ldraw'])
            index.put(engine.mechanics.placed(p['instance_id'], order, row_geometry(p), pose))
        approximate = any(p.get('geometry_approximate') for p in original)
        for p in targets:
            info = engine.mechanics.info(row_geometry(p))
            pose = Pose.from_ldraw(p['position_ldu'], p['rotation_ldraw'])
            mounted = p['instance_id'] in known
            profile = describe_profile(engine.mechanics, info, pose=pose, instance_id=p['instance_id'],
                                       index=index if mounted else None, approximate=approximate)
            if profile['connector_metadata'] != 'identified':
                unknown_connectors.append(p['instance_id'])
            total += profile['connector_count']
            for row in profile['connectors']:
                if len(connectors) < MAX_CONNECTOR_MARKERS:
                    row['marker_number'] = len(numbered)+len(connectors)+1 if len(connectors) < MAX_NUMBERED_CONNECTORS else None
                    connectors.append(row)
    mesh = preview_snapshot(engine,{'pieces':visible},solid_rgb=(173,180,185) if dim else None,
                            highlight_ids=highlight_ids+[p['instance_id'] for p in additions if p.get('_highlight',True)])
    meta = {'labels':labels,'hidden_instance_ids':hide_ids,'focus_bounds_ldu':bounds,
            'visible_count':len(visible),'unknown_bounds':unknown,
            **reference_preview_notice(visible),
            'candidate_markers':[{'instance_id':p['instance_id'],'candidate_piece_number':i+1,
                                  'part_id':p['part_id']} for i,p in enumerate(additions)],'connector_markers':connectors,
            'connector_markers_truncated':total>len(connectors),'unknown_connector_instances':unknown_connectors,
            'connector_labels_truncated':len(connectors)>MAX_NUMBERED_CONNECTORS,
            'marker_legend':'Numbered x-ray instance and cyan connector-centre labels, not depth-tested.'}
    markers = [(TO_SCENE @ np.array(c['position_ldu'])).tolist() for c in connectors]
    return mesh,meta,markers,numbered+markers[:MAX_NUMBERED_CONNECTORS]


def render_scene(scene, views, reference, *, shared=None, comparison=False, xray_translucent=False):
    mesh,meta,markers,numbered = scene
    opts={'frame':ModelFrame(**reference) if reference else None,'frame_bounds':shared,
          'markers_scene':markers,'numbered_scene':numbered,'xray_translucent':xray_translucent}
    result={}
    for view in views:
        if comparison:
            result[view]=model_pixels(mesh,view,COMPARISON_WIDTH,COMPARISON_HEIGHT,**opts)
        else:
            try:
                result[view]=png(model_pixels(mesh,view,DETAIL_WIDTH,DETAIL_HEIGHT,**opts))
            except PreviewUnavailable:
                result[view]=png(model_pixels(mesh,view,WIDTH,HEIGHT,**opts))
    return result
