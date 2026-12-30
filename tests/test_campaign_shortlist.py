"""Getting a shortlisted configuration's trade log into the database it was ranked from.

The selection half is pure and needs no database. The storing half is a real round trip through
DuckDB, because what it has to prove is that a stored log belongs to the row it is filed under
-- a log attributed to the wrong configuration is worse than no log, and no summary statistic
would show it. ``store_logs`` reads ``cache/continuous``, so the loader is substituted; the
grouping is the part worth pinning and reading a file is not.
"""

from __future__ import annotations

from datetime import time
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

from nqbt import archetypes, context, dataframes, resample, results, sessions, splice, sweep
from nqbt.instruments import get_instrument
from nqbt.sim.types import EmaCrossoverParams, InsideBarParams
from tools import campaign_shortlist
from tools.campaign_report import load_trades
from tools.campaign_shortlist import (
    best_row,
    flat_by_mask,
    rerun_group,
    shortlist,
    source,
    store_group,
    store_logs,
    swept_series,
    verify,
)

if TYPE_CHECKING:
    from pathlib import Path

ROOT = "MNQ"
STRATEGY = "InsideBar"


def stored_rows(**columns: object) -> pd.DataFrame:
    """Build a ranked frame with the tag columns a selection reads."""
    base = {
        "root": ROOT,
        "stratum": "unfiltered",
        "resolution": 5,
        "profit_factor": [0.8, 1.4, 1.1, 1.2],
        "trades": [100, 200, 300, 400],
    }

    return pd.DataFrame({**base, **columns})


# -- picking the rows ----------------------------------------------------------------------


def test_the_shortlist_takes_the_top_rows_by_the_named_statistic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: stored_rows())
    ranked = shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 2)
    assert list(ranked["profit_factor"]) == [1.4, 1.2]
    assert list(shortlist(STRATEGY, ROOT, ["full"], "trades", 2)["trades"]) == [400, 300]


def test_the_shortlist_is_restricted_to_one_root_stratum_and_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same five flags the other campaign tools select with.

    Two tools reading one shortlist read the same rows.
    """
    frame = stored_rows(
        root=[ROOT, ROOT, "NQ", "NQ"],
        stratum=["unfiltered", "phase=OPEN", "unfiltered", "unfiltered"],
        resolution=[5, 5, 5, 15],
    )
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: frame)
    picked = shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 10, "unfiltered", 5)
    assert list(picked["trades"]) == [100]


def test_a_variant_restricted_shortlist_holds_only_rows_of_that_variant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The selection side of the dilution.

    A pool drawn over a mixture of geometries ranks the fattest tail in it rather than the one
    being asked about -- ``docs/roadmap.md`` §M28.9.
    """
    frame = stored_rows(variant=["breakout", "fade", "breakout", "fade"])
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: frame)
    confined = shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 10, None, None, "breakout")
    assert set(confined["variant"]) == {"breakout"}
    assert len(confined) == 2
    assert len(shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 10)) == 4


def test_a_shortlist_over_several_variants_holds_every_one_named_and_no_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A campaign with several variants of its own ranks them together, and a later set's rows not at all."""
    frame = stored_rows(variant=["breakout", "fade", "retest", "fade"])
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: frame)
    confined = shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 10, None, None, {"breakout", "retest"})
    assert set(confined["variant"]) == {"breakout", "retest"}


def test_a_selection_matching_no_stored_row_raises_rather_than_ranking_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: stored_rows())
    with pytest.raises(RuntimeError, match="no stored rows"):
        shortlist(STRATEGY, "NQ", ["full"], "profit_factor", 10)


def test_the_best_row_is_the_first_row_of_the_shortlist(monkeypatch: pytest.MonkeyPatch) -> None:
    """``campaign_null`` and ``campaign_contracts`` take the best of what this ranks.

    The two must not be able to disagree about which row that is.
    """
    monkeypatch.setattr(campaign_shortlist, "load", lambda *_: stored_rows())
    best = best_row(STRATEGY, ROOT, ["full"], "profit_factor")
    assert best["profit_factor"] == pytest.approx(1.4)
    assert best["trades"] == shortlist(STRATEGY, ROOT, ["full"], "profit_factor", 5).iloc[0]["trades"]


# -- which rows --held-out asks for --------------------------------------------------------


def test_held_out_takes_the_pair_and_the_default_takes_the_ranked_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The two routes pick different rows.

    A flag that parses without reaching either reads exactly like one that works --
    ``docs/roadmap.md`` §M28.13.
    """
    asked: list[str] = []

    def fake_held_out(*_: object) -> pd.DataFrame:
        asked.append("pair")

        return stored_rows().head(1)

    def fake_shortlist(*_: object) -> pd.DataFrame:
        asked.append("window")

        return stored_rows()

    monkeypatch.setattr(campaign_shortlist, "held_out", fake_held_out)
    monkeypatch.setattr(campaign_shortlist, "shortlist", fake_shortlist)
    monkeypatch.setattr(campaign_shortlist, "store_logs", lambda *_: 0)

    argv = ["campaign_shortlist.py", "--strategy", STRATEGY]
    assert campaign_shortlist.main(argv) == 0
    assert campaign_shortlist.main([*argv, "--held-out"]) == 0
    assert asked == ["window", "pair"]


# -- the bars a stored row was measured on -------------------------------------------------


def test_the_full_window_is_every_bar_and_the_split_windows_partition_them() -> None:
    """A row re-run over the wrong window reproduces nothing.

    This is what ``verify`` would otherwise have to catch.
    """
    bars = synthetic_bars(n=1000)
    assert source(bars, "full").equals(bars)
    selection, holdout = source(bars, "selection"), source(bars, "holdout")
    assert len(selection) + len(holdout) == len(bars)
    assert pd.concat([selection, holdout]).index.equals(bars.index)


def test_the_swept_series_is_cut_back_to_where_the_archive_stood() -> None:
    """An extended archive moves the 60/40 split under every row stored before it.

    A re-run over the whole series reads a holdout the stored row never measured.
    """
    bars = synthetic_bars(n=1000)
    stored_last = bars.index[799]
    cut = swept_series(bars, stored_last)

    assert cut.index[-1] == stored_last
    assert len(cut) == 800
    assert source(cut, "holdout").index[0] != source(bars, "holdout").index[0]


def test_a_series_that_has_not_moved_is_returned_untouched() -> None:
    bars = synthetic_bars(n=1000)

    assert swept_series(bars, bars.index[-1]) is bars


def test_the_rerun_takes_the_flatten_cutoff_it_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """``tools/campaign_flatten.py`` is the one caller that moves it off the one default.

    A cutoff that never reached ``prepare`` would read as a ladder that binds nothing.
    """
    asked: list[int] = []
    real = context.prepare

    def spy(frame: pd.DataFrame, spec: context.ContextSpec, **kwargs: object) -> context.Dataset:
        seconds = kwargs["exit_on_close_seconds"]
        assert isinstance(seconds, int)
        asked.append(seconds)

        return real(frame, spec, **kwargs)  # type: ignore[arg-type]  # prepare's own keywords, passed through

    monkeypatch.setattr(context, "prepare", spy)
    bars = resample.resample(synthetic_bars(n=3000), 5)
    block = pd.DataFrame([{"atr_multiplier": 5.0}])
    list(rerun_group(block, bars, archetypes.INSIDEBAR, ROOT, 5, context.PriceBasis.RAW))
    list(rerun_group(block, bars, archetypes.INSIDEBAR, ROOT, 5, context.PriceBasis.RAW, 180))

    assert asked == [sessions.EXIT_ON_CLOSE_SECONDS, 180]


def eastern_bars(day: str, first: str, last: str, minutes: int) -> pd.DatetimeIndex:
    """Return end-of-bar stamps in UTC for one stretch of an Eastern day."""
    return pd.date_range(
        f"{day} {first}", f"{day} {last}", freq=f"{minutes}min", tz=sessions.EASTERN
    ).tz_convert("UTC")


@pytest.mark.parametrize("day", ["2025-01-15", "2025-07-15"])
@pytest.mark.parametrize(
    ("minutes", "first_flat"),
    [(5, "16:10"), (15, "16:00"), (1, "16:10")],
)
def test_the_first_flat_bar_is_the_last_to_end_by_the_firms_time(
    day: str, minutes: int, first_flat: str
) -> None:
    """A 15-minute bar has no 16:10 close, and the next one is five minutes late.

    Both halves of the year, because the time is Eastern and the bars are UTC.
    """
    bars = eastern_bars(day, "09:00", "17:00", minutes)
    flat = sessions.to_eastern(bars[flat_by_mask(bars, time(16, 10))])

    assert flat[0].strftime("%H:%M") == first_flat
    assert flat[-1].strftime("%H:%M") == "17:00"
    assert len(flat) == len(eastern_bars(day, first_flat, "17:00", minutes)), "every later bar is flat too"


def test_the_evening_open_and_an_early_close_are_left_alone() -> None:
    """Neither is past the firm's time: one belongs to the next session, the other stopped before it."""
    evening = eastern_bars("2025-01-15", "18:05", "23:55", 5)
    half_day = eastern_bars("2025-11-28", "09:35", "13:15", 5)

    assert not flat_by_mask(evening, time(16, 10)).any()
    assert not flat_by_mask(half_day, time(16, 10)).any()


def test_a_late_print_after_a_halt_does_not_hold_a_position_past_the_firms_time() -> None:
    """Labor Day 2025 halts at 13:00 and prints once more at 16:16, which is past 16:10."""
    halted = eastern_bars("2025-09-01", "09:35", "13:00", 5)
    bars = pd.DatetimeIndex([*halted, *eastern_bars("2025-09-01", "16:16", "16:16", 5)])
    flat = sessions.to_eastern(bars[flat_by_mask(bars, time(16, 10))])

    assert list(flat.strftime("%H:%M")) == ["13:00", "16:16"]


def test_a_re_run_flat_by_a_firms_time_holds_nothing_past_it() -> None:
    bars = resample.resample(synthetic_bars(n=6000), 5)
    block = pd.DataFrame([{"atr_multiplier": 5.0}])
    [(_, _, held)] = rerun_group(block, bars, archetypes.INSIDEBAR, ROOT, 5)
    [(_, _, early)] = rerun_group(block, bars, archetypes.INSIDEBAR, ROOT, 5, flat_by=time(16, 10))

    def late_exits(log: pd.DataFrame) -> int:
        eastern = sessions.to_eastern(pd.DatetimeIndex(log["exit_time"]))
        minute = eastern.hour * 60 + eastern.minute

        return int(((minute > 16 * 60 + 10) & (minute <= 17 * 60)).sum())

    assert late_exits(held) > 0, "nothing was held late; the check proves nothing"
    assert late_exits(early) == 0


# -- refusing a re-run that did not reproduce the row --------------------------------------


def summary_row(trades: int = 40, net_pnl: float = 1234.5) -> pd.Series:  # type: ignore[explicit-any]  # a row of mixed dtypes
    return pd.Series({"sweep_id": 1, "combo_id": 2, "trades": trades, "net_pnl": net_pnl})


def test_verify_accepts_a_rerun_that_reproduces_the_stored_summary() -> None:
    verify(summary_row(), {"trades": 40, "net_pnl": 1234.5})


def test_verify_refuses_a_rerun_with_a_different_trade_count() -> None:
    with pytest.raises(RuntimeError, match="41 trades, not the 40 stored"):
        verify(summary_row(), {"trades": 41, "net_pnl": 1234.5})


def test_verify_refuses_a_rerun_with_a_different_net_pnl() -> None:
    """Same trades, different money.

    A filter rebuilt wrong picks the same signals and brackets them differently.
    """
    with pytest.raises(RuntimeError, match="net 1300"):
        verify(summary_row(), {"trades": 40, "net_pnl": 1300.0})


def test_verify_reads_agreement_numerically_rather_than_textually() -> None:
    """A round trip through DuckDB and back is not required to be bit-identical.

    A last-bit difference is not a different configuration.
    """
    verify(summary_row(), {"trades": 40, "net_pnl": np.nextafter(1234.5, 2000.0)})


# -- storing the logs ----------------------------------------------------------------------


def synthetic_bars(n: int = 6000, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2024-01-02 00:00", periods=n, freq="min", tz="UTC")
    close = 16000.0 + np.cumsum(rng.normal(0, 1.0, n))
    open_ = np.concatenate([[close[0]], close[:-1]])
    frame = pd.DataFrame(
        {
            "open": open_,
            "high": np.maximum(open_, close) + np.abs(rng.normal(0, 2.0, n)),
            "low": np.minimum(open_, close) - np.abs(rng.normal(0, 2.0, n)),
            "close": close,
            "volume": rng.integers(1, 500, n).astype(float),
        },
        index=idx,
    )
    frame["trading_day"] = sessions.classify(idx).trading_day

    return frame


def grid() -> sweep.Grid:
    """Build two InsideBar combinations, both of which trade on the synthetic bars."""
    return sweep.Grid.of(
        InsideBarParams(slow_sma_period=50, bars_required_to_trade=60),
        atr_multiplier=[5.0, 10.0],
    )


def store_point(db: Path, bars: pd.DataFrame, minutes: int, window: str) -> int:
    """Sweep one grid at one point and store it the way ``campaign_sweep.run_point`` does."""
    frame = resample.resample(bars, minutes)
    table, _ = sweep.sweep(frame, grid(), get_instrument(ROOT))
    table.insert(0, "variant", "bracket")
    table.insert(1, "stratum", "unfiltered")
    table.insert(2, "window", window)
    table["combo_id"] = range(len(table))

    return results.save_sweep(
        table,
        root=ROOT,
        instrument=ROOT,
        bars=frame,
        axes=grid().axis_values(),
        strategy=STRATEGY,
        resolution=minutes,
        db_path=db,
    )


def combos(db: Path) -> pd.DataFrame:
    return results.query("SELECT * FROM combos ORDER BY sweep_id, combo_id", db)


def logs(db: Path) -> pd.DataFrame:
    return results.query("SELECT * FROM trades", db)


def test_a_stored_log_is_filed_under_the_row_that_produced_it(tmp_path: Path) -> None:
    """The whole point: the per-trade P&L a bootstrap reads has to belong to the summary the sweep ranked.

    ``(sweep_id, combo_id)`` is what says so.
    """
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    store_point(db, bars, 5, "full")
    block = combos(db)
    assert block["trades"].sum() > 0, "fixture produced no trades; the test proves nothing"

    frame = resample.resample(bars, 5)
    assert store_group(block, frame, archetypes.INSIDEBAR, ROOT, 5, db) == len(block)

    stored = logs(db)
    assert set(stored["source"]) == {"sim"}
    for _, row in dataframes.rows(block):
        mine = stored[(stored["sweep_id"] == row["sweep_id"]) & (stored["combo_id"] == row["combo_id"])]
        assert len(mine) > 0
        assert mine["net_pnl"].sum() == pytest.approx(row["net_pnl"])


def test_a_round_number_configuration_can_be_stored_rather_than_refused(tmp_path: Path) -> None:
    """``store_logs`` declares its raw bars ``RAW``, so a rule reading an absolute level re-runs ([#330])."""
    db = tmp_path / "EmaCrossover.duckdb"
    bars = synthetic_bars()
    frame = resample.resample(bars, 5)
    grid = sweep.Grid.of(
        EmaCrossoverParams(round_number_points=25.0, bars_required_to_trade=60),
        atr_stop_multiple=[2.0, 3.0],
    )
    data = context.prepare(frame, grid.required_context(), bar_minutes=5, price_basis=context.PriceBasis.RAW)
    table, _ = sweep.sweep(frame, grid, get_instrument(ROOT), data=data)
    table.insert(0, "variant", "stop=atr")
    table.insert(1, "stratum", "unfiltered")
    table.insert(2, "window", "full")
    table["combo_id"] = range(len(table))
    results.save_sweep(
        table,
        root=ROOT,
        instrument=ROOT,
        bars=frame,
        axes=grid.axis_values(),
        strategy="EmaCrossover",
        resolution=5,
        db_path=db,
    )
    block = combos(db)

    assert store_group(block, frame, archetypes.EMACROSSOVER, ROOT, 5, db) == len(block)


def test_storing_a_shortlist_twice_replaces_each_log_rather_than_doubling_it(tmp_path: Path) -> None:
    """A doubled log halves nothing visibly.

    It changes every statistic taken from it and still validates, so re-running has to be
    idempotent.
    """
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    store_point(db, bars, 5, "full")
    block, frame = combos(db), resample.resample(bars, 5)

    store_group(block, frame, archetypes.INSIDEBAR, ROOT, 5, db)
    once = len(logs(db))
    store_group(block, frame, archetypes.INSIDEBAR, ROOT, 5, db)
    assert len(logs(db)) == once


def test_a_row_the_rerun_does_not_reproduce_stores_no_log(tmp_path: Path) -> None:
    """A drifted database is the case this exists for.

    It must fail loudly rather than file a log against a configuration that did not produce it.
    """
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    store_point(db, bars, 5, "full")
    block = combos(db)
    block.loc[:, "trades"] = block["trades"] + 1

    with pytest.raises(RuntimeError, match="trades, not the"):
        store_group(block, resample.resample(bars, 5), archetypes.INSIDEBAR, ROOT, 5, db)
    assert not results.query(
        "SELECT COUNT(*) c FROM information_schema.tables WHERE table_name = 'trades'", db
    ).loc[0, "c"]


def test_every_shortlisted_row_is_stored_whatever_window_and_resolution_it_came_from(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One shortlist spans several sweep points.

    Each row's own window and resolution say which bars reproduce it -- get either wrong and
    ``verify`` refuses the whole block.
    """
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    for window, minutes in (("selection", 5), ("holdout", 5), ("full", 10)):
        store_point(db, source(bars, window), minutes, window)

    monkeypatch.setattr(splice, "load_continuous", lambda _: bars)
    monkeypatch.setattr(campaign_shortlist, "db_path", lambda _: db)

    block = combos(db)
    assert store_logs(STRATEGY, block, ROOT) == len(block)
    stored = logs(db)
    assert set(zip(stored["sweep_id"], stored["combo_id"], strict=True)) == set(
        zip(block["sweep_id"], block["combo_id"], strict=True),
    )


# -- reading the logs back, which ``tools/campaign_report.py`` does ------------------------


def test_a_stored_log_reads_back_as_the_log_that_was_stored(tmp_path: Path) -> None:
    """The read half of the same key.

    A bootstrap takes its per-trade vector from here, so reading a neighbouring combination's
    rows would resample the wrong configuration.
    """
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    store_point(db, bars, 5, "full")
    block = combos(db)
    store_group(block, resample.resample(bars, 5), archetypes.INSIDEBAR, ROOT, 5, db)

    for _, row in dataframes.rows(block):
        mine = load_trades(int(row["sweep_id"]), int(row["combo_id"]), db)
        assert len(mine) > 0
        assert set(mine["combo_id"]) == {row["combo_id"]}
        assert mine["net_pnl"].sum() == pytest.approx(row["net_pnl"])


def test_a_combination_with_no_stored_log_reads_back_empty(tmp_path: Path) -> None:
    db = tmp_path / "InsideBar.duckdb"
    bars = synthetic_bars()
    store_point(db, bars, 5, "full")
    store_group(combos(db).head(1), resample.resample(bars, 5), archetypes.INSIDEBAR, ROOT, 5, db)
    assert load_trades(1, 999, db).empty


def test_a_database_with_no_trades_table_reads_back_empty_rather_than_raising(tmp_path: Path) -> None:
    """``trades`` is created lazily by the first ``save_trades``.

    Every campaign database is in this state until this tool has been run against it.
    """
    db = tmp_path / "InsideBar.duckdb"
    store_point(db, synthetic_bars(), 5, "full")
    assert load_trades(1, 0, db).empty


def test_a_database_that_does_not_exist_reads_back_empty_rather_than_creating_one(tmp_path: Path) -> None:
    """``results.connect`` creates what it opens.

    A typo in the path would otherwise leave a new empty database behind and report no logs.
    """
    missing = tmp_path / "NoSuchArchetype.duckdb"
    assert load_trades(1, 0, missing).empty
    assert not missing.exists()
