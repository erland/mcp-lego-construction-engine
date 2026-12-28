"""MCP tools: Rendered previews."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from ..engine import RotationLDraw
from ..thumbnail import PreviewView, camera_angles, comparison_sheet
from ..visual_feedback import VisualSelection, select_scene, render_scene, reference_preview_notice
from ..preview import mesh_bounds
from ..part_preview import part_comparison
from ..build_steps import BuildStepPart, Repeat, MAX_STEP_PARTS
from ..diagnostic_preview import render_step
from ..submodel_mount import Mount, preview_rows
from ..model_frame import ModelFrame
from ..step_placement import DEFAULT_FRAME
from ..part_transform import PartTransform, SubmodelTransform, MAX_CHANGES
from .common import ModelView, preview_response, require_view_revision, DIRECTION_LEGEND, resolve_view


class Camera(BaseModel):
    """A view from any direction, in the model's reference frame."""
    model_config = ConfigDict(extra='forbid')
    azimuth_deg: Annotated[float, Field(ge=-360, le=360, allow_inf_nan=False)]
    elevation_deg: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)] = 25


def register(context):
    server = context.server
    engine = context.engine
    owner = context.owner
    tool_meta = context.tool_meta
    thumbnails = context.thumbnails

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_model(model_id: str, expected_revision: int | None = None,
                      view: ModelView = 'isometric',
                      views: Annotated[list[ModelView], Field(min_length=1,max_length=2)] | None = None,
                      selection: VisualSelection | None = None,
                      historical_revision: Annotated[int, Field(strict=True,ge=0,le=2**63-1)] | None = None,
                      submodel_id: str | None = None,
                      large: bool = False,
                      camera: Camera | None = None) -> list[TextContent | ImageContent]:
        """PNG of the model at a revision, for looking at it (not a physical validation).

        view/views: isometric, opposite, top, bottom, positive_x, negative_x,
        positive_z, negative_z (LDraw axes), or front, back, right, left, above, below
        once a reference frame is set. camera replaces them with any direction, such
        as an instruction's: azimuth_deg from the front towards the right (90 is
        the right side, 180 the back), elevation_deg above (negative below). large=true gives up to 1200 pixels a side cut to
        the model. selection highlights (highlight_instance_ids, highlight_recent),
        hides, focuses on focus_bounds_ldu, shows connectors, or with
        number_holes_of=<instance_id> numbers that part's holes. Give
        expected_revision or historical_revision; submodel_id shows one mounted group.
        Returns JSON metadata (image_count), then PNG items (content/content_items).
        """
        revision = require_view_revision(expected_revision, historical_revision)
        subject = owner()
        snapshot = engine.inspect_model(model_id, owner=subject, expected_revision=expected_revision,
                                        historical_revision=historical_revision)
        frame_data = snapshot.get('reference_frame')
        scope_ids = None
        scope_meta = {'historical_revision':historical_revision} if historical_revision is not None else {}
        if submodel_id is not None:
            group = next((g for g in snapshot.get('submodels',[]) if g['submodel_id']==submodel_id), None)
            if group is None:
                raise ValueError('Unknown mounted submodel')
            scope_ids = set(group['instance_ids'])
            scope_meta['mounted_submodel'] = group
        if camera is not None and (views is not None or view != 'isometric'):
            raise ValueError('Give a camera or a view, not both')
        if views is not None or selection is not None or scope_meta or large or camera is not None:
            requested = views or [view]
            if camera is None:
                resolved_views = [resolve_view(v,frame_data) for v in requested]
            else:
                requested = ['camera']
                resolved_views = [camera_angles(ModelFrame(**frame_data) if frame_data else DEFAULT_FRAME,
                                                camera.azimuth_deg, camera.elevation_deg)]
            if len(set(resolved_views)) != len(resolved_views):
                raise ValueError('Provide distinct resolved views')
            with thumbnails.lock:
                scene = select_scene(engine,snapshot,scope_ids=scope_ids,**(selection or VisualSelection()).options())
                images = render_scene(scene,resolved_views,frame_data,large=large)
            info = {'model_id':model_id,'revision':revision,'visual_preview_only':True,
                    'reference_frame':frame_data,**scene[1],**scope_meta,
                    **({'direction_legend':DIRECTION_LEGEND} if frame_data else {}),
                    **({'camera':camera.model_dump()} if camera is not None else {}),
                    'images':[{'view':v,**({} if camera is not None else {'ldraw_view':r}),'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved_views))]}
            return preview_response(info, images.values())
        resolved = resolve_view(view, frame_data)
        data = thumbnails.get(engine, model_id, expected_revision, subject, resolved, detailed=True, model_directions=True)
        width, height = struct.unpack_from('>2I', data, 16)
        info = {'model_id': model_id, 'revision': expected_revision, 'view': view,
                'width': width, 'height': height, 'visual_preview_only': True,
                'reference_frame':frame_data, 'ldraw_view':resolved,
                **reference_preview_notice(snapshot['pieces']),
                **({'direction_legend':DIRECTION_LEGEND} if frame_data else {})}
        return preview_response(info, [data])

    def step(model_id, expected_revision, parts, repeat, views, dim_existing_parts, mount=None):
        if mount is None:
            base, rows, result = engine.step_preview_snapshot(
                model_id, expected_revision, parts, repeat=repeat, owner=owner())
        else:
            base, rows, result = preview_rows(engine, model_id, expected_revision, mount, owner=owner())
        requested = views or ['isometric']
        frame_data = base.get('reference_frame')
        resolved = [resolve_view(view, frame_data) for view in requested]
        if len(set(resolved)) != len(resolved):
            raise ValueError('Provide distinct resolved views')
        info = {'model_id': model_id, 'revision': base['revision'], 'visual_preview_only': True,
                'reference_frame': frame_data, 'valid': result['valid'], 'applied': False,
                **({'diagnostics': result['diagnostics']} if not result['valid'] else {}),
                **({'seat': result['seat']} if result.get('seat') else {}),
                **({'direction_legend': DIRECTION_LEGEND} if frame_data else {})}
        images = {}
        if base['pieces'] or rows:
            with thumbnails.lock:
                images, meta = render_step(engine, base, rows, resolved, dim=dim_existing_parts)
            info.update(meta, images=[{'view': v, 'ldraw_view': r, 'image_number': i+1}
                                      for i, (v, r) in enumerate(zip(requested, resolved))])
        return preview_response(info, [images[r] for r in resolved if r in images])

    def placements(model_id, expected_revision, placement_ids, views, highlight_new_parts,
                   dim_existing_parts, selection):
        base, alternatives = engine.placement_preview_snapshot(
            model_id, expected_revision, placement_ids, owner=owner())
        requested = views or ['isometric']
        frame_data = base.get('reference_frame')
        resolved = [resolve_view(view, frame_data) for view in requested]
        if selection is None:
            images, frame = thumbnails.compare(engine, base, alternatives, resolved,
                                               highlight_new_parts=highlight_new_parts,
                                               dim_existing_parts=dim_existing_parts)
        else:
            if len(set(resolved)) != len(resolved):
                raise ValueError('Provide distinct resolved views')
            with thumbnails.lock:
                scenes = [select_scene(engine,base,**selection.options(),dim=dim_existing_parts,
                        new_pieces=[{**p,'_highlight':highlight_new_parts} for p in a['pieces']]) for a in alternatives]
                frame = mesh_bounds([scene[0] for scene in scenes])
                rendered = [render_scene(scene,resolved,frame_data,shared=frame,comparison=True) for scene in scenes]
                images = {v:comparison_sheet([r[v] for r in rendered]) for v in resolved}
            for a,scene in zip(alternatives,scenes):
                a['visual_selection'] = scene[1]
        columns = min(2, len(alternatives))
        info = {'model_id': model_id, 'revision': expected_revision,
                'highlight_new_parts': highlight_new_parts, 'dim_existing_parts': dim_existing_parts,
                'visual_preview_only': True, 'shared_frame_scene_bounds': list(frame),
                'reference_frame':frame_data, **({'direction_legend':DIRECTION_LEGEND} if frame_data else {}),
                'candidates': [{'number': i+1, 'row': i//columns+1, 'column': i%columns+1,
                                **candidate} for i, candidate in enumerate(alternatives)],
                'images': [{'view': requested[i], 'ldraw_view':view, 'image_number': i+1,
                            'width': struct.unpack_from('>I', data, 16)[0],
                            'height': struct.unpack_from('>I', data, 20)[0]}
                           for i, (view, data) in enumerate(images.items())]}
        return preview_response(info, images.values())

    def transforms(model_id, expected_revision, alternatives, views):
        base, results = engine.transform_preview_snapshot(model_id,expected_revision,alternatives,owner=owner())
        reference = base['reference_frame']
        requested = views or ['isometric']
        resolved = [resolve_view(v,reference) for v in requested]
        if len(set(resolved)) != len(resolved):
            raise ValueError('Provide distinct resolved views')
        valid = [(i+1,result,snapshot) for i,(result,snapshot) in enumerate(results) if snapshot is not None]
        info = {'model_id':model_id,'revision':expected_revision,'visual_preview_only':True,
                'alternatives':[{'number':i+1,**result,'rendered':snapshot is not None}
                                for i,(result,snapshot) in enumerate(results)],'images':[]}
        images = {}
        if valid:
            with thumbnails.lock:
                scenes = [select_scene(engine,snapshot,highlight_ids=[r['instance_id'] for r in result['changes']])
                          for _,result,snapshot in valid]
                frame = mesh_bounds([s[0] for s in scenes])
                rendered = [render_scene(s,resolved,reference,shared=frame,comparison=True) for s in scenes]
                images = {v:comparison_sheet([r[v] for r in rendered],labels=[n for n,_,_ in valid]) for v in resolved}
            for (n,_,_),scene in zip(valid,scenes):
                info['alternatives'][n-1]['visual_selection'] = scene[1]
            info['images'] = [{'view':v,'ldraw_view':r,'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved))]
        return preview_response(info, images.values())

    def submodel(model_id, expected_revision, submodel_id, transform, views):
        result,snapshot = engine.submodel_transform_preview_snapshot(
            model_id,expected_revision,submodel_id,transform,owner=owner())
        info = {'model_id':model_id,'revision':expected_revision,'visual_preview_only':True,
                'result':result,'images':[]}
        images = {}
        if snapshot is not None:
            reference = snapshot['reference_frame']
            requested = views or ['isometric']
            resolved = [resolve_view(v,reference) for v in requested]
            if len(set(resolved)) != len(resolved):
                raise ValueError('Provide distinct resolved views')
            group = set(result['instance_ids'])
            base = {**snapshot,'pieces':[p for p in snapshot['pieces'] if p['instance_id'] not in group]}
            members = [p for p in snapshot['pieces'] if p['instance_id'] in group]
            with thumbnails.lock:
                scene = select_scene(engine,base,new_pieces=members,dim=True)
                images = render_scene(scene,resolved,reference)
            info['images'] = [{'view':v,'ldraw_view':r,'image_number':i+1,
                               'width':struct.unpack_from('>I',images[r],16)[0],
                               'height':struct.unpack_from('>I',images[r],20)[0]}
                              for i,(v,r) in enumerate(zip(requested,resolved))]
        return preview_response(info, images.values())

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_changes(model_id: str, expected_revision: int,
                        placement_ids: Annotated[list[str], Field(min_length=1, max_length=4)] | None = None,
                        alternatives: Annotated[list[Annotated[list[PartTransform],
                            Field(min_length=1,max_length=MAX_CHANGES)]], Field(min_length=1,max_length=4)] | None = None,
                        submodel_id: str | None = None,
                        transform: SubmodelTransform | None = None,
                        views: Annotated[list[ModelView], Field(min_length=1, max_length=2)] | None = None,
                        highlight_new_parts: bool = True,
                        dim_existing_parts: bool = True,
                        selection: VisualSelection | None = None,
                        parts: Annotated[list[BuildStepPart], Field(min_length=1, max_length=MAX_STEP_PARTS)] | None = None,
                        repeat: Repeat | None = None,
                        mount: Mount | None = None) -> list[TextContent | ImageContent]:
        """Picture proposed changes before committing them; nothing is changed.

        Give exactly one of:
        - parts (with repeat): one build_step before committing it. Accepted new
          parts are green, refused ones red with their diagnostics.
        - mount: the submodel argument of build_step, drawn the same way.
        - placement_ids: up to four search results (also pair_id or submodel
          placements), numbered on one sheet per view; mount one with add_part.
          New parts are pink and existing ones gray unless highlight_new_parts or
          dim_existing_parts is false; selection adds highlights and markers.
        - alternatives: up to four independent lists of transform_parts changes.
          Only valid ones are drawn; others keep their diagnostics and number.
        - submodel_id with transform: one transform_submodel request. A rejected
          rotation returns result.suggested_transform or suggested_alternatives;
          a successful snap returns result.resolved_transform.
        At most two views (default isometric), same camera and scale.
        Returns JSON metadata (image_count), then PNG items (content/content_items).
        """
        group = submodel_id is not None or transform is not None
        if sum((placement_ids is not None, alternatives is not None, group, parts is not None, mount is not None)) != 1:
            raise ValueError('Give exactly one of parts, mount, placement_ids, alternatives, or submodel_id with transform')
        if repeat is not None and parts is None:
            raise ValueError('repeat goes with parts')
        if parts is not None or mount is not None:
            if selection is not None or not highlight_new_parts:
                raise ValueError('selection and highlight_new_parts apply to placement_ids only')
            return step(model_id, expected_revision, parts, repeat, views, dim_existing_parts, mount)
        if placement_ids is not None:
            return placements(model_id, expected_revision, placement_ids, views,
                              highlight_new_parts, dim_existing_parts, selection)
        if selection is not None or not highlight_new_parts or not dim_existing_parts:
            raise ValueError('selection, highlight_new_parts and dim_existing_parts apply to placement_ids only')
        if alternatives is not None:
            return transforms(model_id, expected_revision, alternatives, views)
        if submodel_id is None or transform is None:
            raise ValueError('submodel_id and transform go together')
        return submodel(model_id, expected_revision, submodel_id, transform, views)

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_part(part_id: str, color: int = 16,
                     quarter_turns: Annotated[list[Annotated[int, Field(strict=True, ge=0, le=3)]],
                                              Field(min_length=1, max_length=4)] | None = None,
                     views: Annotated[list[PreviewView], Field(min_length=1, max_length=2)] | None = None,
                     show_connectors: bool = False,
                     rotations_ldraw: Annotated[list[RotationLDraw],Field(min_length=1,max_length=4)] | None = None,
                     model_id: str | None = None,
                     images: bool = True
                     ) -> list[TextContent | ImageContent]:
        """One catalog part at its origin: how it looks and is oriented.

        Up to four quarter_turns (default all) or rotations_ldraw, with its local
        X/Y/Z axes (red/green/blue). show_connectors numbers the known connectors and
        returns their addresses. layout gives, for facing=forward, the bounds, the
        stud and socket cells as on counts them and which way side studs, clips and
        bars point; images=false returns just that. model_id is needed for approximate Rebrickable parts.
        Returns JSON metadata (image_count), then PNG items (content/content_items).
        """
        subject = owner()
        geometry_id, evidence = part_id, {}
        if model_id is not None:
            with engine.lock:
                model = engine._model(model_id, owner=subject)
                geometry_id = engine._geometry_id(model, part_id)
                evidence = engine._reference_fields(model, part_id)
        if rotations_ldraw is not None and quarter_turns is not None:
            raise ValueError('Choose quarter_turns or rotations_ldraw, not both')
        with thumbnails.lock:
            info, rendered = part_comparison(engine, geometry_id, color,
                                             quarter_turns or [0,1,2,3], views or ['isometric'],
                                             show_connectors=show_connectors, rotations=rotations_ldraw,
                                             render=images)
        if evidence:
            info.update(evidence, part_id=part_id, description=evidence['mechanical_reference']['source_name'])
        info['images'] = [{'view':view, 'image_number':i+1, 'width':struct.unpack_from('>I',data,16)[0],
                           'height':struct.unpack_from('>I',data,20)[0]}
                          for i,(view,data) in enumerate(rendered.items())]
        return preview_response(info, rendered.values())
