"""Parser for the canonical ``prepare`` section."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .common import normalize_optional_bool
from .models import PrepareAutoSufficiencySettings
from .normalize_categories import normalize_student_types
from .normalize_prepare import (
    normalize_prepare_category_mappings,
    normalize_prepare_cdap_from_tours,
    normalize_prepare_non_motorized_distance_skim,
    normalize_prepare_relationship_checks,
    normalize_prepare_synthetic_day,
    normalize_prepare_time_periods,
    normalize_prepare_vot_bins,
    normalize_prepared_output_file_format,
)
from .sections import mapping


@dataclass(frozen=True)
class ParsedPrepareSection:
    """Config constructor fields resolved from ``prepare``."""

    config_fields: dict
    distance_skim: dict


def parse_prepare(raw_value, *, config_dir: Path) -> ParsedPrepareSection:
    prepare = mapping(raw_value, field_name="prepare")
    output = mapping(prepare.get("output"), field_name="prepare.output")
    validation = mapping(
        prepare.get("validation"), field_name="prepare.validation"
    )
    distance_skim = mapping(
        prepare.get("distance_skim"), field_name="prepare.distance_skim"
    )

    basis_raw = prepare.get("auto_sufficiency_basis")
    if basis_raw is None:
        auto_sufficiency = PrepareAutoSufficiencySettings()
    elif isinstance(basis_raw, dict):
        column = basis_raw.get("household_column")
        if set(basis_raw) != {"household_column"} or not isinstance(column, str) or not column.strip():
            raise ValueError("prepare.auto_sufficiency_basis requires a non-empty household_column.")
        auto_sufficiency = PrepareAutoSufficiencySettings(
            basis="household", household_column=column.strip()
        )
    elif not isinstance(basis_raw, str) or basis_raw.strip().lower() not in {
        "licensed_drivers",
        "workers",
        "adults",
    }:
        raise ValueError(
            "prepare.auto_sufficiency_basis must be one of "
            "'licensed_drivers', 'workers', or 'adults'."
        )
    else:
        auto_sufficiency = PrepareAutoSufficiencySettings(
            basis=basis_raw.strip().lower()
        )

    return ParsedPrepareSection(
        config_fields={
            "prepare_category_mappings": normalize_prepare_category_mappings(
                prepare.get("category_mappings"),
                field_name="prepare.category_mappings",
            ),
            "prepare_vot_bins": normalize_prepare_vot_bins(
                prepare.get("vot_bins"), field_name="prepare.vot_bins"
            ),
            "prepare_assume_all_workers_internal": normalize_optional_bool(
                prepare.get("assume_all_workers_internal"),
                field_name="prepare.assume_all_workers_internal",
            ) or False,
            "prepare_auto_sufficiency": auto_sufficiency,
            "prepare_synthetic_day": normalize_prepare_synthetic_day(
                prepare.get("synthesize_single_day_per_person"),
                field_name="prepare.synthesize_single_day_per_person",
            ),
            "prepare_cdap_from_tours": normalize_prepare_cdap_from_tours(
                prepare.get("derive_cdap_activity_from_tours"),
                field_name="prepare.derive_cdap_activity_from_tours",
            ),
            "prepare_time_periods": normalize_prepare_time_periods(
                prepare.get("time_periods"),
                field_name="prepare.time_periods",
                config_dir=config_dir,
            ),
            "prepare_non_motorized_distance_skim": (
                normalize_prepare_non_motorized_distance_skim(
                    prepare.get("non_motorized_distance_skim"),
                    field_name="prepare.non_motorized_distance_skim",
                    config_dir=config_dir,
                )
            ),
            "prepare_output_file_format": normalize_prepared_output_file_format(
                output.get("file_format"), field_name="prepare.output.file_format"
            ),
            "prepare_relationship_checks": normalize_prepare_relationship_checks(
                validation.get("relationship_checks"),
                field_name="prepare.validation.relationship_checks",
            ),
            "student_types": normalize_student_types(
                prepare.get("student_types"), field_name="prepare.student_types"
            ),
        },
        distance_skim=distance_skim,
    )
