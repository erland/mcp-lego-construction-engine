"""Small bounded depth-first construction search over isolated trial models."""
from collections import Counter
from dataclasses import replace
from typing import Annotated

from app.connect import SpatialHash
from pydantic import BaseModel, ConfigDict, Field

from . import build_steps, construction_options as options
from .build_steps import BuildStepPart, LocalRef


class SearchStepPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    ref: LocalRef
    part: options.PartSelection
    placement: options.PlacementSelection = Field(default_factory=options.PlacementSelection)
    anchor_ref: LocalRef | None = None


StepPart = BuildStepPart | SearchStepPart
MAX_SEARCH_STEP_PARTS = 8


class StepSearchBudget(BaseModel):
    model_config = ConfigDict(extra='forbid')
    max_nodes: Annotated[int, Field(strict=True, ge=1, le=128)] = 64
    max_alternatives_per_node: Annotated[int, Field(strict=True, ge=1, le=16)] = 6
    max_part_rows: Annotated[int, Field(strict=True, ge=1, le=96)] = 48
    max_catalog_rows: Annotated[int, Field(strict=True, ge=1, le=16384)] = 4096
    max_proposals: Annotated[int, Field(strict=True, ge=1, le=65536)] = 16384
    max_checks: Annotated[int, Field(strict=True, ge=1, le=1024)] = 256


def detached(model, piece, trial=None):
    if trial is None:
        trial = SpatialHash()
        trial.extend(model.index.all())
    return replace(model, pieces=[*model.pieces, piece], index=trial, candidates={})


def search(engine, model_id, model, parts, limit, budget):
    if not 1 <= len(parts) <= MAX_SEARCH_STEP_PARTS or type(limit) is not int or not 1 <= limit <= 4:
        raise ValueError('Provide 1–8 step parts and limit 1–4')
    parts = [p if isinstance(p,(BuildStepPart,SearchStepPart)) else
             (SearchStepPart if 'part' in p else BuildStepPart).model_validate(p) for p in parts]
    budget = StepSearchBudget.model_validate(budget) if budget is not None else StepSearchBudget()
    earlier = set()
    for p in parts:
        if p.ref in earlier:
            raise ValueError('Build step refs must be unique')
        anchor = p.anchor_id if isinstance(p,BuildStepPart) else p.placement.anchor_id
        if p.anchor_ref is not None and (p.anchor_ref not in earlier or anchor is not None):
            raise ValueError('anchor_ref must name an earlier part and exclude anchor_id')
        if anchor is not None and model.index.get(anchor) is None:
            raise ValueError('Unknown mounted anchor')
        if isinstance(p,SearchStepPart) and p.placement.constraints:
            for r in p.placement.constraints.relations:
                if r.reference_id.startswith('ref:'):
                    if r.reference_id[4:] not in earlier:
                        raise ValueError('Constraint ref must name an earlier step part')
                elif model.index.get(r.reference_id) is None:
                    raise ValueError('Unknown constraint reference instance')
        earlier.add(p.ref)
    if not model.pieces and isinstance(parts[0],SearchStepPart):
        raise ValueError('A step starting an empty model requires an exact seed')

    counts, rejected, truncation = Counter(), Counter(), set()
    solutions = []
    deepest = -1
    failure_ref = None

    def visit(branch, refs, path):
        nonlocal deepest, failure_ref
        depth = len(path)
        if len(solutions) >= limit:
            truncation.add('result_limit')
            return
        if depth == len(parts):
            solutions.append({'parts':path})
            return
        p = parts[depth]
        if depth > deepest:
            deepest, failure_ref = depth, p.ref
        if counts['nodes'] >= budget.max_nodes:
            truncation.add('node_budget')
            return
        if counts['checked'] >= budget.max_checks:
            truncation.add('pose_budget')
            return
        counts['nodes'] += 1
        anchor = refs.get(p.anchor_ref) if p.anchor_ref else None
        if isinstance(p,BuildStepPart):
            exact = p.model_copy(update={'anchor_ref':None,'anchor_id':anchor or p.anchor_id})
            if p.on is not None and p.on.ref is not None:
                if p.on.ref not in refs:
                    raise ValueError('on.ref must name an earlier part in this step')
                exact = p.model_copy(update={'on':p.on.model_copy(
                    update={'ref':None,'instance_id':refs[p.on.ref]})})
            # Charge every exact-pose attempt, including seeds and early inventory rejection.
            counts['checked'] += 1
            result, pieces, trial = build_steps.evaluate(engine, branch, [exact])
            if not result['valid']:
                rejected[result['diagnostic']['reason']] += 1
                return
            piece = pieces[0]
            visit(detached(branch,piece,trial),{**refs,p.ref:piece.id},[
                *path,p.model_dump(exclude_none=True)])
            return

        remaining = {'max_parts':budget.max_part_rows-counts['part_rows'],
                     'max_catalog_rows':budget.max_catalog_rows-counts['catalog_rows'],
                     'max_proposals':budget.max_proposals-counts['proposals'],
                     'max_checks':budget.max_checks-counts['checked']}
        for key,reason in [('max_parts','part_budget'),('max_catalog_rows','catalog_budget'),
                           ('max_proposals','proposal_budget'),('max_checks','pose_budget')]:
            if remaining[key] <= 0:
                truncation.add(reason)
                return
        # Reserve capacity for later depths; unused capacity is available to backtracking.
        caps = {'max_parts':24,'max_catalog_rows':4096,'max_proposals':16384,'max_checks':256}
        share = {key:min(caps[key],max(1,n//(len(parts)-depth))) for key,n in remaining.items()}
        placement = p.placement.model_copy(update={'anchor_id':anchor or p.placement.anchor_id},deep=True)
        if placement.constraints:
            for r in placement.constraints.relations:
                if r.reference_id.startswith('ref:'):
                    r.reference_id = refs[r.reference_id[4:]]
        local = replace(branch,candidates={})
        result = options.search(engine,model_id,local,p.part,placement,budget.max_alternatives_per_node,share,model.owner)
        stat = result['search']
        counts.update({'part_rows':stat['part_color_rows_attempted'],'catalog_rows':stat['catalog_rows_seen'],
                       'proposals':stat['proposals_seen'],'checked':stat['checked']})
        rejected.update(result['rejected'])
        rejected.update({k:v for k,v in stat['filtered_by'].items() if k.startswith(('outside_construction','reserved_volume','construction_bounds'))})
        truncation.update('branch_limit' if reason=='result_limit' else reason for reason in stat['truncation_reasons'])
        if not result['candidates']:
            rejected[result['diagnostic']] += 1
        for row in result['candidates']:
            if len(solutions)>=limit:
                truncation.add('result_limit')
                break
            piece = local.candidates[row['placement_id']]
            # The normal placement search has already validated this pose.
            child = detached(branch,piece)
            child.index.put(engine.mechanics.placed(piece.id,len(branch.pieces),
                engine._geometry_id(branch,piece.part_id),piece.pose))
            exact = {'ref':p.ref,'part_id':piece.part_id,'color':piece.color,
                     'position_ldu':piece.pose.translation,'rotation_ldraw':piece.pose.rotation}
            if p.placement.construction_region is not None:
                exact['construction_region']=p.placement.construction_region
            if p.anchor_ref:
                exact['anchor_ref']=p.anchor_ref
            elif p.placement.anchor_id:
                exact['anchor_id']=p.placement.anchor_id
            visit(child,{**refs,p.ref:piece.id},[*path,exact])

    visit(model,{},[])
    result = {**engine._geometry_notice(model),'revision':model.revision,'alternatives':solutions,
              'complete':not truncation,'rejected':dict(rejected),
              'search':{**{k:counts[k] for k in ('nodes','part_rows','catalog_rows','proposals','checked')},
                        'budget':budget.model_dump(),'truncation_reasons':sorted(truncation)},
              'physical_build':'not_tested'}
    if not solutions:
        result['diagnostic']={'reason':'search_incomplete' if truncation else 'no_verified_step',
                              'furthest_ref':failure_ref}
    return result
