from __future__ import annotations

from types import SimpleNamespace

import polars as pl
import pytest

from processor.models import RunData
from processor.summarize.cache_types import strip_weights
from processor.summarize.summaries.demographics import population_totals
from processor.summarize.summaries.tour_profiles import tour_mode


def _config() -> SimpleNamespace:
    return SimpleNamespace()


def _person_travel_run(*, participant_rows: bool) -> RunData:
    person_ids = [1, 2, 3]
    person_weights = [2.0, 3.0, 4.0]
    if participant_rows:
        tour_ids = [101, 102, 103]
        tours = pl.DataFrame(
            {
                "tour_id": tour_ids,
                "person_id": person_ids,
                "tour_purpose": ["shopping"] * 3,
                "tour_category": ["joint"] * 3,
                "tour_mode": ["HOV3"] * 3,
                "NUMBER_HH": [3] * 3,
                "AUTOSUFF": [0] * 3,
                "finalweight": [97.0] * 3,
            }
        )
        trips = pl.DataFrame(
            {
                "tour_id": [tour_id for tour_id in tour_ids for _ in range(2)],
                "person_id": [person_id for person_id in person_ids for _ in range(2)],
                "tour_purpose": ["shopping"] * 6,
                "trip_purpose": ["shopping", "eatout"] * 3,
                "tour_category": ["joint"] * 6,
                "tour_mode": ["HOV3"] * 6,
                "trip_mode": ["HOV3"] * 6,
                "num_participants": [3] * 6,
                "od_dist": [1.2, 2.2] * 3,
                "out_dir_dist": [0.0, 3.2] * 3,
                "depart": [5, 6] * 3,
                "stops": [0, 1] * 3,
                "finalweight": [89.0] * 6,
            }
        )
        joint_participants = pl.DataFrame(
            {"tour_id": tour_ids, "person_id": person_ids}
        )
    else:
        tours = pl.DataFrame(
            {
                "tour_id": [10],
                "person_id": [1],
                "tour_purpose": ["shopping"],
                "tour_category": ["joint"],
                "tour_mode": ["HOV3"],
                "NUMBER_HH": [3],
                "AUTOSUFF": [0],
                "finalweight": [97.0],
            }
        )
        trips = pl.DataFrame(
            {
                "tour_id": [10, 10],
                "person_id": [1, 1],
                "tour_purpose": ["shopping", "shopping"],
                "trip_purpose": ["shopping", "eatout"],
                "tour_category": ["joint", "joint"],
                "tour_mode": ["HOV3", "HOV3"],
                "trip_mode": ["HOV3", "HOV3"],
                "num_participants": [3, 3],
                "od_dist": [1.2, 2.2],
                "out_dir_dist": [0.0, 3.2],
                "depart": [5, 6],
                "stops": [0, 1],
                "finalweight": [89.0, 89.0],
            }
        )
        joint_participants = pl.DataFrame(
            {"tour_id": [10, 10, 10], "person_id": person_ids}
        )

    return RunData(
        label="Raw participants" if participant_rows else "Model household",
        run_dir="C:/runs/test",
        skim_file=None,
        hh=pl.DataFrame({"finalweight": [4.0]}),
        per=pl.DataFrame(
            {"person_id": person_ids, "finalweight": person_weights}
        ),
        tours=tours,
        trips=trips,
        joint_participants=joint_participants,
        land_use=pl.DataFrame(),
        skim_matrix=None,
    )


@pytest.mark.parametrize(
    (
        "participant_rows",
        "unweighted",
        "expected_tour_count",
        "expected_trip_count",
    ),
    [
        # Single-row joint tour (ActivitySim-style): one tour, weighted once.
        (False, False, 97.0, 178.0),
        (False, True, 1.0, 2.0),
        # Three separate per-participant tour rows (raw-survey-style): each
        # row is its own tour/trip record and must count singularly, so the
        # total is three times the single-row case -- it must NOT collapse
        # to match the single-row model, since joint tours/trips are never
        # deduplicated or expanded across participants.
        (True, False, 291.0, 534.0),
        (True, True, 3.0, 6.0),
    ],
)
def test_person_travel_summaries_count_joint_rows_singularly(
    participant_rows: bool,
    unweighted: bool,
    expected_tour_count: float,
    expected_trip_count: float,
) -> None:
    run = _person_travel_run(participant_rows=participant_rows)
    if unweighted:
        run = strip_weights(run)

    totals = population_totals(run)
    assert totals["tour_count"][0] == pytest.approx(expected_tour_count)
    assert totals["trip_count"][0] == pytest.approx(expected_trip_count)

    mode_count = tour_mode(run, _config()).filter(
        pl.col("tour_purpose") == "shopping"
    )["tour_count_all_households"][0]
    assert mode_count == pytest.approx(expected_tour_count)
