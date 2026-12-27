"""How a verified pose is described to clients."""
from .mechanics import ROTATIONS


def quarter_turns(pose):
    return ROTATIONS.index(pose.rotation) if pose.rotation in ROTATIONS else None


def checks(connection_types):
    return {'stud_contact': 'verified' if 'stud' in connection_types else 'not_applicable',
            'side_stud_contact': 'verified' if 'side_stud' in connection_types else 'not_applicable',
            'axle_contact': 'verified' if 'axle' in connection_types else 'not_applicable',
            'pin_contact': 'verified' if 'pin' in connection_types else 'not_applicable',
            'wheel_pin_contact': 'verified' if 'wheel_pin' in connection_types else 'not_applicable',
            'tyre_seat_contact': 'verified' if 'tyre_seat' in connection_types else 'not_applicable',
            'bar_socket_contact': 'verified' if 'bar_socket' in connection_types else 'not_applicable',
            'bar_hole_contact': 'verified' if 'bar_hole' in connection_types else 'not_applicable',
            'clip_contact': 'verified' if 'clip' in connection_types else 'not_applicable',
            'minifig_neck_contact': 'verified' if 'minifig_neck' in connection_types else 'not_applicable',
            'minifig_hip_contact': 'verified' if 'minifig_hip' in connection_types else 'not_applicable',
            'hinge_click_contact': 'verified' if 'hinge' in connection_types else 'not_applicable',
            'formblocks_overlap': 'verified' if connection_types else 'not_applicable',
            'assembly_path': 'unknown', 'physical_build': 'not_tested'}
