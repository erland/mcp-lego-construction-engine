"""MCP tools: Rendered previews."""
import struct
from typing import Annotated

from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from ..engine import RotationLDraw
from ..thumbnail import PreviewView, comparison_sheet
from ..visual_feedback import VisualSelection, select_scene, render_scene, reference_preview_notice
from ..preview import mesh_bounds
from ..part_preview import part_comparison
from ..part_transform import PartTransform, SubmodelTransform, MAX_CHANGES
from .common import ModelView, preview_response, require_view_revision, DIRECTION_LEGEND, resolve_view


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
                      large: bool = False) -> list[TextContent | ImageContent]:
        """Return a real PNG image of the specified model revision for visual inspection.

        The image is a lightweight preview of actual LDraw geometry, not a physical
        validation or high-quality render. Choose isometric, opposite, top, bottom,
        or an axis view (positive_x, negative_x, positive_z, negative_z) according
        to LDraw coordinates, or front/back/right/left/above/below with a reference
        frame. A defined frame adds a projected R/U/F direction legend. The image is normally 640x400, or smaller for complex
        geometry. large=true gives up to 1200 pixels a side, cut to the model's
        own proportions, for detail and tall or narrow models. Hidden parts may require another view or inspect_model. Does not
        mutate the model or use a paid rendering service. Supply views for up to
        two images. selection can highlight up to 16 selected/recent instances with
        numbered x-ray labels, hide up to 64 instances visually, select whole parts
        intersecting focus_bounds_ldu, and show numbered, versioned connector addresses on highlighted parts.
        selection.number_holes_of=<instance_id> instead writes each hole's
        hole_number on that one part and lists the rows in hole_numbers.
        Provide exactly one of expected_revision (current) or historical_revision
        (saved snapshot). submodel_id isolates a mounted group including nested
        groups from that parent revision, not the independent source model.
        Connector observations still use the full parent assembly.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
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
        if views is not None or selection is not None or scope_meta or large:
            requested = views or [view]
            resolved_views = [resolve_view(v,frame_data) for v in requested]
            if len(set(resolved_views)) != len(resolved_views):
                raise ValueError('Provide distinct resolved views')
            with thumbnails.lock:
                scene = select_scene(engine,snapshot,scope_ids=scope_ids,**(selection or VisualSelection()).options())
                images = render_scene(scene,resolved_views,frame_data,large=large)
            info = {'model_id':model_id,'revision':revision,'visual_preview_only':True,
                    'reference_frame':frame_data,**scene[1],**scope_meta,
                    **({'direction_legend':DIRECTION_LEGEND} if frame_data else {}),
                    'images':[{'view':v,'ldraw_view':r,'image_number':i+1,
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

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_placements(model_id: str, expected_revision: int,
                           placement_ids: Annotated[list[str], Field(min_length=1, max_length=4)],
                           views: Annotated[list[ModelView], Field(min_length=1, max_length=2)] | None = None,
                           highlight_new_parts: bool = True,
                           dim_existing_parts: bool = True,
                           selection: VisualSelection | None = None) -> list[TextContent | ImageContent]:
        """Compare up to four previously validated single, pair or submodel placement IDs before mounting.

        Each ID is a separate alternative applied to the same current model revision.
        Return one numbered PNG contact sheet per requested view (default isometric,
        at most two). Tiles share camera, scale and crop; their numbers match metadata.
        New geometry is highlighted pink and existing geometry muted gray by default;
        disable either option to see original colours. Use add_part or add_placement_pair
        or add_submodel with the selected ID after inspection. No model or revision is changed.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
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

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_transforms(model_id: str, expected_revision: int,
                           alternatives: Annotated[list[Annotated[list[PartTransform],Field(min_length=1,max_length=MAX_CHANGES)]],
                                                   Field(min_length=1,max_length=4)],
                           views: Annotated[list[ModelView],Field(min_length=1,max_length=2)] | None = None
                           ) -> list[TextContent | ImageContent]:
        """Compare up to four independent dry-run transform requests. Only validated
        final poses are rendered; invalid/ambiguous alternatives retain diagnostics.
        Images share framing and labels use the original alternative number. Changed
        instances are highlighted; no revision, inventory or candidate is changed.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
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

    @server.tool(structured_output=False, meta=tool_meta,
                 annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                             idempotentHint=True, openWorldHint=False))
    def preview_submodel_transform(model_id: str, expected_revision: int, submodel_id: str,
                                   transform: SubmodelTransform,
                                   views: Annotated[list[ModelView], Field(min_length=1,max_length=2)] | None = None
                                   ) -> list[TextContent | ImageContent]:
        """Preview a validated rigid group correction with the whole group highlighted.

        Invalid transforms return diagnostics without an image; no changes
        are committed. For rejected rotations inspect result.suggested_transform
        or result.suggested_alternatives and preview a selected exact request.
        For successful snap replay result.resolved_transform or submit the
        same transform at the same revision.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
        """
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
    def preview_part(part_id: str, color: int = 16,
                     quarter_turns: Annotated[list[Annotated[int, Field(strict=True, ge=0, le=3)]],
                                              Field(min_length=1, max_length=4)] | None = None,
                     views: Annotated[list[PreviewView], Field(min_length=1, max_length=2)] | None = None,
                     show_connectors: bool = False,
                     rotations_ldraw: Annotated[list[RotationLDraw],Field(min_length=1,max_length=4)] | None = None,
                     model_id: str | None = None
                     ) -> list[TextContent | ImageContent]:
        """Inspect one catalog part at its origin, without changing any model.

        Compare up to four Y-axis rotations (default 0, 1, 2, 3), labelled by
        actual quarter_turns used by find_placements. Alternatively provide up to four
        rotations_ldraw matrices (numbered 1–4), including horizontal rotations. Each sheet shows one view
        with shared scale, real LDraw colours and a rotated local +X/+Y/+Z triad
        (red/green/blue). Optional numbered cyan markers show known versioned connector addresses as
        an x-ray overlay, not visible-only geometry. No model or inventory needed
        for exact catalog IDs. Supply model_id for a model-scoped approximate
        Rebrickable part; the image and connectors describe its reference.
        Missing connector metadata is reported, not inferred; this does not prove
        physical fit. Use preview_placements to inspect a specific candidate.
        Response: JSON metadata (image_count) followed by PNG image items.
        Inspect type=image in MCP content or the client's content_items wrapper;
        metadata alone is not visual evidence. A zero count means no image emitted.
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
            info, images = part_comparison(engine, geometry_id, color,
                                           quarter_turns or [0,1,2,3], views or ['isometric'],
                                           show_connectors=show_connectors, rotations=rotations_ldraw)
        if evidence:
            info.update(evidence, part_id=part_id, description=evidence['mechanical_reference']['source_name'])
        info['images'] = [{'view':view, 'image_number':i+1, 'width':struct.unpack_from('>I',data,16)[0],
                           'height':struct.unpack_from('>I',data,20)[0]}
                          for i,(view,data) in enumerate(images.items())]
        return preview_response(info, images.values())
