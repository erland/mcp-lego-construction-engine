"""Proposal provenance and the two ranking phases must stay consistent."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.connect import Pose

from lego_engine.mechanics import Mechanics, PlacementProposal, ProposalKind, ROTATIONS
from lego_engine.placement_ranking import EligiblePlacement, PlacementRanking
from lego_engine.placement_validation import PositionPreference


def entry(kind, position, *, preference=(), alignment=None):
    return EligiblePlacement(PlacementProposal(Pose(ROTATIONS[0], position), kind),
                             alignment, None, preference)


class RankingPolicyTest(unittest.TestCase):
    def test_shared_precedence_and_verified_tie_breaks(self):
        forward = entry(ProposalKind.TOP_STUD,(20,-8,0))
        reverse = entry(ProposalKind.REVERSE_STUD,(0,8,0))
        plain = PlacementRanking(None,None,None)
        self.assertLess(plain.precheck_key(forward),plain.precheck_key(reverse))
        self.assertLess(plain.verified_key(forward,1),plain.verified_key(reverse,9))
        # Diagnostic distance and requested preferred position have priority
        # over generation path, in both ranking phases.
        for ranked in (PlacementRanking(None,PositionPreference(raw=(0,8,0)),None),
                       PlacementRanking(None,PositionPreference(raw=(20,-8,0)),reverse.proposal.pose)):
            self.assertLess(ranked.precheck_key(reverse),ranked.precheck_key(forward))
            self.assertLess(ranked.verified_key(reverse,1),ranked.verified_key(forward,9))
        soft = entry(ProposalKind.REVERSE_STUD,(0,8,0),preference=(0,))
        worse = entry(ProposalKind.TOP_STUD,(20,-8,0),preference=(1,))
        self.assertLess(plain.precheck_key(soft),plain.precheck_key(worse))
        self.assertLess(plain.verified_key(soft,1),plain.verified_key(worse,9))
        close = entry(ProposalKind.TOP_STUD,(20,-8,0),alignment={'center_distance_squared_ldu':0})
        far = entry(ProposalKind.TOP_STUD,(0,-8,0),alignment={'center_distance_squared_ldu':1})
        self.assertLess(plain.verified_key(close,1),plain.verified_key(far,9))
        self.assertLess(plain.verified_key(close,2),plain.verified_key(close,1))
        self.assertLess(plain.verified_key(entry(ProposalKind.TOP_STUD,(0,-8,0)),1),
                        plain.verified_key(close,1))


@unittest.skipUnless(os.environ.get('LDRAW_ROOT'), 'Requires LDraw')
class TypedProposalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cache = TemporaryDirectory()
        cls.addClassCleanup(cache.cleanup)
        cls.mechanics = Mechanics(Path(os.environ['LDRAW_ROOT']),Path(cache.name))

    def test_order_deduplication_and_pose_projection(self):
        m = self.mechanics
        anchor = m.placed('anchor',0,'3020',Pose())
        typed = list(m.typed_proposals('3024',[anchor]))
        self.assertTrue(typed)
        self.assertEqual(len({p.pose for p in typed}),len(typed))
        self.assertEqual(typed[0].kind,ProposalKind.TOP_STUD)
        reverse = next(p for p in typed if p.kind is ProposalKind.REVERSE_STUD)
        self.assertEqual(list(m.typed_proposals('3024',[anchor],include_reverse=False)),
                         [p for p in typed if p.kind is not ProposalKind.REVERSE_STUD])
        legacy_reverse = set()
        self.assertEqual(list(m.proposals('3024',[anchor],reverse_poses=legacy_reverse)),
                         [p.pose for p in typed])
        self.assertEqual(legacy_reverse,{p.pose for p in typed if p.kind is ProposalKind.REVERSE_STUD})
        # The same pose may occur through different generation paths.
        # Deduplication must preserve the earliest path, even if a later
        # reverse-stage proposal would otherwise receive a ranking penalty.
        with patch.object(m,'side_stud_proposals',return_value=iter([typed[0].pose,reverse.pose])):
            overlap = list(m.typed_proposals('3024',[anchor]))
        kinds = {p.pose:p.kind for p in overlap}
        self.assertEqual(kinds[typed[0].pose],ProposalKind.TOP_STUD)
        self.assertEqual(kinds[reverse.pose],ProposalKind.SIDE_STUD)
        self.assertEqual(len(kinds),len(typed))

    def test_connection_generation_paths(self):
        for target,moving,kind in [
            ('30414','3023',ProposalKind.SIDE_STUD),
            ('32316','2780',ProposalKind.LINEAR),
            ('30374','4085c',ProposalKind.LINEAR),
            ('3705','56145',ProposalKind.LINEAR),
            ('44301b','39893',ProposalKind.HINGE),
            ('21445','93595',ProposalKind.SEATED),
        ]:
            with self.subTest(target=target,moving=moving):
                anchor = self.mechanics.placed('anchor',0,target,Pose())
                entries = list(self.mechanics.typed_proposals(moving,[anchor]))
                self.assertIn(kind,{p.kind for p in entries})
                self.assertEqual(len({p.pose for p in entries}),len(entries))
