"""Why an exact pose is or is not valid."""
from math import isfinite

from app.connect import Pose
from app.connect.vec import determinant, dot

from .inventory_alternatives import substitute
from . import construction_space, connector_requirements as connector_rules, search_diagnostics
from .mechanics import ROTATIONS
from .placement_validation import PreparedPlacementFilters, mechanical_rejection
from .placement_report import checks
from . import gear_mesh, placement_search


def diagnose_placement(engine, model_id, expected_revision, part_id, color=16, *,
                       position_ldu=None, position_frame_ldu=None, rotation_ldraw=ROTATIONS[0],
                       anchor_id=None, side_studs_only=False, placement_filter=None,
                       frame_filter=None, constraints=None, anchor_intent=None, suggestion_radius_ldu=0, construction_region=None, owner=None,
                       connector_requirements=None, diagnostic_blocker_budget=0):
    """Read-only exact pose check, optionally followed by bounded nearby search."""
    with engine.lock:
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        search_diagnostics.validate_budget(diagnostic_blocker_budget, search_diagnostics.MAX_EXTRA_COLLISION_CHECKS,
                                           'diagnostic_blocker_budget')
        if not model.pieces:
            raise ValueError('Seed the model before diagnosing a placement')
        if (position_ldu is None) == (position_frame_ldu is None):
            raise ValueError('Provide exactly one of position_ldu or position_frame_ldu')
        if position_frame_ldu is not None:
            if model.reference_frame is None:
                raise ValueError('Set the model reference frame before using frame position')
            if len(position_frame_ldu) != 3 or not all(map(isfinite,position_frame_ldu)):
                raise ValueError('Position must contain three finite LDU coordinates')
            r,u,f = model.reference_frame.vectors
            position_ldu = tuple(model.reference_frame.origin_ldu[i] + sum(
                v * axis[i] for v,axis in zip(position_frame_ldu,(r,u,f))) for i in range(3))
        if len(position_ldu) != 3 or not all(map(isfinite,position_ldu)):
            raise ValueError('Position must contain three finite LDU coordinates')
        if len(rotation_ldraw) != 9 or not all(map(isfinite,rotation_ldraw)):
            raise ValueError('Rotation must contain nine finite values')
        axes = [rotation_ldraw[i:i+3] for i in range(0,9,3)]
        if (any(abs(dot(a,b)-(i==j)) > 1e-6 for i,a in enumerate(axes) for j,b in enumerate(axes))
                or abs(determinant(rotation_ldraw)-1) > 1e-6):
            raise ValueError('Rotation must be a proper orthonormal matrix')
        if not isfinite(suggestion_radius_ldu) or not 0 <= suggestion_radius_ldu <= 80:
            raise ValueError('Suggestion radius must be between 0 and 80 LDU')
        if anchor_id is not None and model.index.get(anchor_id) is None:
            raise ValueError('Unknown anchor: anchor_id must be a mounted instance_id')
        if frame_filter is not None and model.reference_frame is None:
            raise ValueError('Set the model reference frame before using frame filters')
        pose = Pose.from_ldraw(position_ldu,rotation_ldraw)
        part_id, replaced = substitute(engine, model, part_id, color)
        result = {**engine._inventory_rules.geometry_notice(model), **engine._inventory_rules.reference_fields(model, part_id), 'revision':model.revision, 'part_id':part_id, 'color':color,
                  'position_ldu':pose.translation, 'rotation_ldraw':pose.rotation,
                  **(model.reference_frame.pose_data(pose) if model.reference_frame else {}),
                  **({'substituted_part':replaced} if replaced else {}),
                  'valid':False, 'reasons':[], 'suggestions':[]}
        if model.allowed is not None and part_id not in model.allowed:
            return {**result, 'reasons':['part_not_allowed'], 'mechanical_status':'not_checked'}
        engine._inventory_rules.validate_color(color)
        if not engine.mechanics.capabilities(engine._inventory_rules.geometry_id(model, part_id)):
            info = engine._inventory_rules.catalog_part(model, part_id)
            return {**result, 'reasons':['unsupported_part' if info is not None else 'unknown_or_unsupported_part'],
                    'mechanical_status':'unknown', 'catalog_metadata_available':info is not None}
        shortage = engine._inventory_rules.inventory_shortage(model,part_id,color,1)
        if shortage is not None:
            result['inventory'] = shortage
            result['reasons'].append('insufficient_inventory')
        filters = PreparedPlacementFilters.prepare(
            model.reference_frame, model.index,
            lambda: engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)), anchor_id,
            side_studs_only=side_studs_only, placement_filter=placement_filter,
            frame_filter=frame_filter, anchor_intent=anchor_intent, constraints=constraints)
        required = connector_rules.prepare(engine.mechanics, model, engine._inventory_rules, part_id,
                    connector_requirements, anchor_id=anchor_id, side_studs_only=side_studs_only,
                    top_anchor=filters.top_anchor)
        matched = filters.evaluate(pose, collect_all=True)
        if matched.anchor_alignment is not None:
            result['anchor_alignment'] = matched.anchor_alignment
        if matched.constraints is not None:
            result['constraints'] = matched.constraints
        result['filtered_by'] = matched.failed
        if matched.failed:
            result['reasons'].append('hard_filter')
        region = construction_space.prepare(model,construction_region)
        if failure := construction_space.check(engine,model,part_id,pose,region):
            result['reasons'].append(failure['reason'])
            result['construction_space_violation'] = failure
        evidence = {}
        (contacts, collision, kinds, hinges), connector_report = connector_rules.verify(
            engine.mechanics, engine._inventory_rules.geometry_id(model, part_id), pose, model.index, required,
            side_anchor=anchor_id if side_studs_only else None, top_anchor=filters.top_anchor, evidence=evidence,
            **({'extra_collision_checks':diagnostic_blocker_budget} if diagnostic_blocker_budget else {}))
        reason = mechanical_rejection(contacts, collision, kinds, anchor_id, side_studs_only,
                                      evidence=evidence, detailed=True)
        if reason:
            result['reasons'].append(reason)
        if connector_report is not None:
            result['connector_requirements'] = connector_report
            if reason is None and not connector_report['satisfied']:
                result['reasons'].append('required_connector_missing')
        result.update({'valid':not result['reasons'], 'mechanical_status':reason or 'verified',
                       'collision_check':collision, 'contacts':contacts,
                       'checks':{**checks(kinds), 'formblocks_overlap':collision},
                       'hinge_angles_deg':hinges, 'evidence':evidence})
        meshes = gear_mesh.partners(
            engine.mechanics, engine.mechanics.info(engine._inventory_rules.geometry_id(model, part_id)), pose,
            [model.index.get(p.id) for p in model.pieces])
        if meshes is not None:
            result['meshes_with'] = meshes
        if suggestion_radius_ldu and not result['valid'] and shortage is None:
            search = engine.find_placements(model_id,expected_revision,part_id,color,anchor_id,
                         placement_search.MAX_DIAGNOSTIC_SUGGESTIONS,side_studs_only=side_studs_only,
                         placement_filter=placement_filter,frame_filter=frame_filter,constraints=constraints,
                         anchor_intent=anchor_intent,owner=owner,diagnostic_target=pose,diagnostic_radius=suggestion_radius_ldu,construction_region=construction_region,
                         connector_requirements=connector_requirements)
            result['suggestions'] = search.pop('candidates')
            result['suggestion_search'] = search
        if diagnostic_blocker_budget:
            info = engine.mechanics.info(engine._geometry_id(model,part_id))
            result['explanation'] = {
                'source_profile':search_diagnostics.profile_summary(engine.mechanics, info, part_id in model.mold_references),
                'filter_details':search_diagnostics.filter_details(filters,pose),
                'connector_observations':search_diagnostics.connector_observations(
                    engine.mechanics,model,result,info,pose,required.guard.requirements if required else None,
                    part_id in model.mold_references),
                'corrections':[search_diagnostics.correction(s,pose.translation,model.reference_frame)
                               for s in result['suggestions']],
            }
        return result


def placement_diagnosis_snapshot(engine, model_id, expected_revision, part_id, color=16, *,
                                 owner=None, **options):
    """Keep diagnosis, part identity and detached base on one authorized revision."""
    with engine.lock:
        diagnosis = engine.diagnose_placement(model_id, expected_revision, part_id, color,
                                            owner=owner, **options)
        model = engine._registry.get(model_id, expected_revision, owner=owner)
        part = engine._inventory_rules.catalog_part(model, part_id)
        base = engine.inspect_model(model_id, expected_revision=expected_revision, owner=owner)
        return diagnosis, base, part.ldraw_id if part is not None else None
