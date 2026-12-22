"""Single-part placement ranking, separate from filtering and validation."""
from dataclasses import dataclass
from math import dist

from app.connect import Pose

from .mechanics import PlacementProposal, ProposalKind
from .model_frame import ModelFrame
from .placement_validation import PositionPreference


@dataclass(frozen=True, slots=True)
class EligiblePlacement:
    proposal: PlacementProposal
    anchor_alignment: dict | None
    constraints: dict | None
    preference_rank: tuple


@dataclass(frozen=True, slots=True)
class PlacementRanking:
    frame: ModelFrame | None
    position_preference: PositionPreference | None
    diagnostic_target: Pose | None

    def target_key(self, pose):
        if self.diagnostic_target is None:
            return (() if self.position_preference is None else
                    (self.position_preference.distance(self.frame, pose),))
        return (dist(pose.translation, self.diagnostic_target.translation),
                sum((a-b)**2 for a,b in zip(pose.rotation,self.diagnostic_target.rotation)))

    def priority(self, entry):
        """The shared target/preference/reverse ordering prefix."""
        proposal = entry.proposal
        return (self.target_key(proposal.pose), entry.preference_rank,
                proposal.kind is ProposalKind.REVERSE_STUD)

    def precheck_key(self, entry):
        """Rank eligible poses before spending the mechanical-check budget."""
        pose = entry.proposal.pose
        return (*self.priority(entry), pose.translation, pose.rotation)

    def verified_key(self, entry, contact_count):
        """Rank verified poses without changing the existing tie-breaks."""
        pose = entry.proposal.pose
        return (*self.priority(entry), (entry.anchor_alignment or {}).get('center_distance_squared_ldu', 0),
                -contact_count, sum(v*v for v in pose.translation), pose.translation, pose.rotation)
