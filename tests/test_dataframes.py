"""Rows from :func:`nqbt.dataframes.rows`, read against the frame they came from."""

import numpy as np
import pandas as pd

from nqbt import dataframes


def test_each_row_is_named_by_its_label_and_indexed_by_the_columns() -> None:
    """A row is found again by its label, whatever the index holds."""
    frame = pd.DataFrame({"sweep_id": [3, 4], "root": ["NQ", "MNQ"]}, index=["first", "second"])

    labelled = list(dataframes.rows(frame))

    assert [label for label, _ in labelled] == ["first", "second"]
    assert [row.name for _, row in labelled] == ["first", "second"]
    assert {label: row.to_dict() for label, row in labelled} == {
        "first": {"sweep_id": 3, "root": "NQ"},
        "second": {"sweep_id": 4, "root": "MNQ"},
    }


def test_a_mixed_row_holds_python_scalars_and_keeps_an_array_cell_whole() -> None:
    """Mixed columns give an object row of plain Python values, not NumPy scalars."""
    draws = np.arange(3.0)
    frame = pd.DataFrame(
        {"combo_id": [7], "profit_factor": [1.25], "held_out": [True], "root": ["NQ"], "draws": [draws]},
    )

    [(_, row)] = list(dataframes.rows(frame))

    assert row.dtype == object
    assert [type(value) for value in row] == [int, float, bool, str, np.ndarray]
    assert np.array_equal(row["draws"], draws)


def test_an_integer_beside_a_float_reads_back_as_a_float() -> None:
    """A numeric row takes its columns' common dtype, and an all-integer row stays integer."""
    mixed_numbers = pd.DataFrame({"trades": [12], "profit_factor": [1.5]})
    integers = pd.DataFrame({"sweep_id": [3], "combo_id": [7]})

    [(_, mixed_row)] = list(dataframes.rows(mixed_numbers))
    [(_, integer_row)] = list(dataframes.rows(integers))

    assert mixed_row.dtype == np.float64
    assert isinstance(mixed_row["trades"], float)
    assert integer_row.dtype == np.int64


def test_a_timestamp_keeps_its_zone() -> None:
    """A tz-aware column comes back as the same instant in the same zone."""
    stamps = pd.DatetimeIndex(["2026-01-02 14:30"]).tz_localize("America/New_York")
    frame = pd.DataFrame({"entry_time": stamps, "trades": [5]})

    [(_, row)] = list(dataframes.rows(frame))

    assert row["entry_time"] == stamps[0]
    assert str(row["entry_time"].tz) == "America/New_York"


def test_an_empty_frame_yields_no_rows() -> None:
    """No rows in, none out."""
    frame = pd.DataFrame({"sweep_id": pd.Series([], dtype="int64")})

    assert list(dataframes.rows(frame)) == []


def test_a_frame_with_no_columns_still_yields_one_row_per_label() -> None:
    """A row is yielded per label even when it holds nothing."""
    frame = pd.DataFrame(index=[1, 2])

    labelled = list(dataframes.rows(frame))

    assert [label for label, _ in labelled] == [1, 2]
    assert all(row.empty for _, row in labelled)


def test_a_repeated_label_yields_one_row_per_position() -> None:
    """Duplicate labels are walked by position, so neither row is lost or doubled."""
    frame = pd.DataFrame({"combo_id": [1, 2]}, index=[5, 5])

    assert [(label, row["combo_id"]) for label, row in dataframes.rows(frame)] == [(5, 1), (5, 2)]


def test_writing_to_a_row_leaves_the_frame_alone() -> None:
    """A row is a copy, so a caller cannot change the frame through it."""
    frame = pd.DataFrame({"trades": [12.0, 30.0], "profit_factor": [1.5, 0.8]})

    for _, row in dataframes.rows(frame):
        row["trades"] = 0.0

    assert frame["trades"].tolist() == [12.0, 30.0]
