"""
AcuCalyx Validation Package: Real Human CT & Clinical Geometry Validation (M1/M2)
"""

from acucalyx.validation.harness import (
    clopper_pearson_upper_bound,
    compute_brier_score,
    compute_dice_coefficient,
    compute_hd95,
    compute_relative_absolute_volume_difference,
    compute_surface_distances,
    compute_target_localization_error,
    compute_trajectory_angular_error,
    extract_surface_voxels,
)

__all__ = [
    "clopper_pearson_upper_bound",
    "compute_brier_score",
    "compute_dice_coefficient",
    "compute_hd95",
    "compute_relative_absolute_volume_difference",
    "compute_surface_distances",
    "compute_target_localization_error",
    "compute_trajectory_angular_error",
    "extract_surface_voxels",
]
