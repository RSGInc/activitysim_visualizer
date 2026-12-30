"""Prepared non-motorized trip distance lookup."""

from __future__ import annotations

from pathlib import Path

from runtime.logging import get_logger
import numpy as np
import polars as pl

from processor.prepare.enrichment.types import _PrepareState
from processor.prepare.enrichment.zones import (
    _nullable_float_numpy,
    _record_prepare_metric,
    _skim_lookup,
    _skim_series,
)
from runtime.config import Config

LOGGER = get_logger("processor.prepare")
OUTPUT_COLUMN = "prepared_non_motorized_distance"
DIAGNOSTIC_ID = f"trips.{OUTPUT_COLUMN}"
NON_MOTORIZED_MODES = {"WALK", "BIKE", "EBIKE"}


def _load_matrix(path: str, matrix_name: str) -> tuple[np.ndarray, dict[int, int] | None]:
    import openmatrix as omx

    handle = omx.open_file(path)
    try:
        matrix = np.array(handle[matrix_name])
        zone_map: dict[int, int] | None = None
        mappings = handle.list_mappings()
        if mappings:
            raw_map = handle.mapping(mappings[0])
            normalized: dict[int, int] = {}
            for key, value in raw_map.items():
                normalized_key = (
                    key.decode("utf-8")
                    if isinstance(key, (bytes, bytearray))
                    else key
                )
                try:
                    normalized[int(normalized_key)] = int(value)
                except Exception:
                    continue
            zone_map = normalized or None
        return matrix, zone_map
    finally:
        handle.close()


def _eligible_non_motorized_expr() -> pl.Expr:
    return (
        pl.col("trip_mode")
        .cast(pl.Utf8)
        .str.to_uppercase()
        .is_in(sorted(NON_MOTORIZED_MODES))
    )


def _record_diagnostics(
    state: _PrepareState,
    *,
    source_type: str,
    source_file: str,
    matrix_or_column: str | None,
    total: int,
    unresolved: int,
) -> None:
    eligible_unresolved = 0
    if "trip_mode" in state.trips.columns and OUTPUT_COLUMN in state.trips.columns:
        eligible_unresolved = state.trips.filter(
            _eligible_non_motorized_expr() & pl.col(OUTPUT_COLUMN).is_null()
        ).height
    _record_prepare_metric(
        state,
        DIAGNOSTIC_ID,
        total=total,
        unresolved=unresolved,
        details={
            "source_type": source_type,
            "source_file": source_file,
            "matrix": matrix_or_column,
            "value_column": matrix_or_column if source_type == "csv" else None,
            "eligible_non_motorized_unresolved": int(eligible_unresolved),
        },
    )


def _derive_from_csv(state: _PrepareState, config: Config) -> _PrepareState:
    settings = config.prepare_non_motorized_distance_skim
    required = {"o_maz", "d_maz"}
    if not required.issubset(set(state.trips.columns)):
        LOGGER.info(
            "[prepare_data] Non-motorized CSV distance skipped for '%s'; trips need o_maz and d_maz.",
            state.label,
        )
        return state

    trips = state.trips.drop(OUTPUT_COLUMN, strict=False)
    keys = ["o_maz", "d_maz"]

    def lookup(source, pairs: pl.DataFrame) -> pl.DataFrame:
        return (
            pl.scan_csv(source.file)
            .select(
                pl.col("OMAZ").cast(pl.Int64).alias("o_maz"),
                pl.col("DMAZ").cast(pl.Int64).alias("d_maz"),
                pl.col(source.value_column).cast(pl.Float64).alias(OUTPUT_COLUMN),
            )
            .join(pairs.lazy(), on=keys, how="semi")
            .unique(subset=keys, keep="last")
            .collect(engine="streaming")
        )

    if settings.bike and "trip_mode" in trips.columns:
        is_bike = pl.col("trip_mode").cast(pl.String).str.to_uppercase().is_in(["BIKE", "EBIKE"])
        trips = trips.with_columns(is_bike.fill_null(False).alias("_nm_bike"))
        pairs = trips.select(*keys, "_nm_bike").unique()
        distances = pl.concat([
            lookup(source, pairs.filter(pl.col("_nm_bike") == flag).select(keys))
            .with_columns(pl.lit(flag).alias("_nm_bike"))
            for flag, source in [(False, settings), (True, settings.bike)]
        ])
        state.trips = trips.join(
            distances, on=[*keys, "_nm_bike"], how="left", maintain_order="left"
        ).drop("_nm_bike")
    else:
        distances = lookup(settings, trips.select(keys))
        state.trips = trips.join(distances, on=keys, how="left", maintain_order="left")
    total = state.trips.filter(
        pl.col("o_maz").is_not_null() & pl.col("d_maz").is_not_null()
    ).height
    unresolved = state.trips.filter(
        pl.col("o_maz").is_not_null()
        & pl.col("d_maz").is_not_null()
        & pl.col(OUTPUT_COLUMN).is_null()
    ).height
    _record_diagnostics(
        state,
        source_type="csv",
        source_file=settings.file,
        matrix_or_column=settings.value_column,
        total=total,
        unresolved=unresolved,
    )
    return state


def _derive_from_omx(state: _PrepareState, config: Config) -> _PrepareState:
    settings = config.prepare_non_motorized_distance_skim
    required = {"OTAZ", "DTAZ"}
    if not required.issubset(set(state.trips.columns)):
        LOGGER.info(
            "[prepare_data] Non-motorized OMX distance skipped for '%s'; trips need OTAZ and DTAZ.",
            state.label,
        )
        return state

    matrix, zone_map = _load_matrix(settings.file, settings.matrix)
    origins = _nullable_float_numpy(state.trips["OTAZ"])
    destinations = _nullable_float_numpy(state.trips["DTAZ"])
    distances = _skim_lookup(matrix, origins, destinations, zone_map)
    state.trips = state.trips.drop(OUTPUT_COLUMN, strict=False).with_columns(
        _skim_series(OUTPUT_COLUMN, distances)
    )
    total = state.trips.filter(
        pl.col("OTAZ").is_not_null() & pl.col("DTAZ").is_not_null()
    ).height
    unresolved = state.trips.filter(
        pl.col("OTAZ").is_not_null()
        & pl.col("DTAZ").is_not_null()
        & pl.col(OUTPUT_COLUMN).is_null()
    ).height
    _record_diagnostics(
        state,
        source_type="omx",
        source_file=settings.file,
        matrix_or_column=settings.matrix,
        total=total,
        unresolved=unresolved,
    )
    return state


def _derive_non_motorized_distance(state: _PrepareState, config: Config) -> _PrepareState:
    settings = config.prepare_non_motorized_distance_skim
    if not settings.enabled:
        return state
    if state.trips.is_empty():
        return state

    source_file = Path(settings.file)
    LOGGER.info(
        "[prepare_data] Computing non-motorized distances for '%s' from %s",
        state.label,
        source_file,
    )
    if settings.source_type == "csv":
        return _derive_from_csv(state, config)
    if settings.source_type == "omx":
        return _derive_from_omx(state, config)
    return state
