"""The campaign's read side: what a stored row means once it comes back out.

Every function here is pure, so none of it needs a database. What is worth pinning is the
arithmetic a conclusion rests on -- which columns count as swept axes, what share of variance
an axis explains, and whether a stored row rebuilds into the parameters it came from.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
import pytest

from nqbt import archetypes, dataframes, stats, trades
from nqbt.sim.types import TARGET_R, ElasticBandParams, InsideBarParams, OpeningRangeParams
from tools import campaign_holdout, campaign_report
from tools.campaign_holdout import (
    GROUP_KEYS,
    JOIN_KEYS,
    TOP,
    half,
    held_out,
    rank_correlation,
    ranked_pairs,
    verdict,
)
from tools.campaign_report import (
    DECOMPOSITION,
    EXIT_ORDER,
    NET_TO_DRAWDOWN,
    RANKED_COLUMNS,
    SHARES,
    STATISTICS,
    TAGS,
    UNFILTERED,
    axis_influence,
    decompose_exits,
    dimension_influence,
    dimension_of,
    dimensions,
    eta_squared,
    exit_decomposition,
    in_dimension,
    log_key,
    narrowing,
    net_to_drawdown,
    parameter_columns,
    profile,
    rank,
    ratio_to_drawdown,
    stored_logs,
    swept_axes,
)
from tools.campaign_shortlist import rebuild
from tools.campaign_sweep import CONFLUENCE_SIZING, IBT_SIZING, IBT_SIZING_HIGH, VARIANT_SETS, variants_for

if TYPE_CHECKING:
    from nqbt.arrays import FloatArray


def combos(**columns: object) -> pd.DataFrame:
    """Build a results frame with the tag columns every stored row carries."""
    base = {
        "sweep_id": 1,
        "combo_id": range(4),
        "variant": "bracket",
        "stratum": "unfiltered",
        "window": "full",
        "strategy": "InsideBar",
        "resolution": 5,
        "contract": None,
        "tier2": "reconciled",
        "root": "MNQ",
        "profit_factor": [0.8, 0.9, 1.1, 1.2],
        "trades": [100, 200, 300, 400],
        "net_pnl": [-10.0, -5.0, 5.0, 10.0],
    }

    return pd.DataFrame({**base, **columns})


# -- what counts as an axis ----------------------------------------------------------------


def test_the_summary_columns_are_read_from_the_class_not_copied() -> None:
    """A statistic added to ``Summary`` would otherwise be reported as a swept parameter."""
    assert frozenset(stats.Summary.columns()) == STATISTICS


def test_a_constant_parameter_is_not_reported_as_an_axis() -> None:
    frame = combos(ema_period=[22, 22, 22, 22], atr_length=[3, 3, 14, 14])
    assert swept_axes(frame) == ["atr_length"]


def test_tags_and_statistics_are_never_axes() -> None:
    """``combo_id`` varies on every row and ``profit_factor`` is the thing being explained."""
    frame = combos(ema_period=[11, 22, 33, 44])
    assert set(swept_axes(frame)).isdisjoint(TAGS | STATISTICS)


def test_the_cost_fields_are_tags_rather_than_axes() -> None:
    """They vary with the root and nothing else.

    Reporting them would report the root twice under a name that hides it.
    """
    assert {"commission_per_contract", "slippage_ticks"} <= TAGS


# -- how much an axis explains -------------------------------------------------------------


def test_an_axis_that_separates_the_groups_completely_explains_everything() -> None:
    frame = combos(gate=["a", "a", "b", "b"], profit_factor=[1.0, 1.0, 2.0, 2.0])
    assert eta_squared(frame, "gate") == pytest.approx(1.0)


def test_an_axis_whose_groups_share_a_mean_explains_nothing() -> None:
    """Variance the axis does not move belongs to the residual, however wide it is."""
    frame = combos(gate=["a", "b", "a", "b"], profit_factor=[1.0, 2.0, 2.0, 1.0])
    assert eta_squared(frame, "gate") == pytest.approx(0.0)


def test_a_statistic_with_no_variance_explains_nothing_rather_than_dividing_by_zero() -> None:
    frame = combos(gate=["a", "a", "b", "b"], profit_factor=[1.0, 1.0, 1.0, 1.0])
    assert eta_squared(frame, "gate") == 0.0


def test_axis_influence_is_sorted_largest_first() -> None:
    frame = combos(
        strong=["a", "a", "b", "b"],
        weak=["x", "y", "x", "y"],
        profit_factor=[1.0, 1.1, 2.0, 2.1],
    )
    ranked = axis_influence(frame, ["weak", "strong"])
    assert list(ranked["axis"]) == ["strong", "weak"]
    assert ranked["eta2"].is_monotonic_decreasing


# -- the distribution tables ---------------------------------------------------------------


def test_profile_reports_the_profitable_share_not_the_best_row() -> None:
    """The headline claim of the whole report: distributions, not winners."""
    row = profile(combos(), ["root"]).iloc[0]
    assert row["combos"] == 4
    assert row["profitable_%"] == pytest.approx(50.0)
    assert row["pf_median"] == pytest.approx(1.0)
    assert row["pf_best"] == pytest.approx(1.2)


def test_profile_groups_by_every_column_it_is_given() -> None:
    frame = combos(resolution=[5, 5, 15, 15])
    assert len(profile(frame, ["root", "resolution"])) == 2


def test_every_table_carries_the_two_shares_a_result_is_read_wrong_without() -> None:
    """A coarse resolution and the final session phase are both misread without them.

    Optional columns are the ones nobody adds -- ``CONTRIBUTING.md`` § "Statistics and results".
    """
    frame = combos(session_close_share=[0.0, 0.1, 0.2, 0.3], ambiguous_share=[0.0, 0.0, 0.0, 0.4])
    row = profile(frame, ["root"]).iloc[0]
    assert row["session_close_share_med"] == pytest.approx(0.15)
    assert row["ambiguous_share_med"] == pytest.approx(0.0)


def test_a_frame_without_the_shares_is_profiled_rather_than_refused() -> None:
    """The campaign databases widened over time, so an older row can be short a column."""
    assert "session_close_share_med" not in profile(combos(), ["root"]).columns


# -- what the exits were worth -------------------------------------------------------------


def legs(reason: list[str], net_pnl: list[float], bars_held: list[int]) -> pd.DataFrame:
    """Build a stored trade log, cut to the three columns a decomposition reads."""
    return pd.DataFrame({"exit_reason": reason, "net_pnl": net_pnl, "bars_held": bars_held})


def test_a_decomposition_says_what_each_exit_reason_was_worth() -> None:
    """The claim ``session_close_share`` cannot make.

    A share counts the legs the flatten took and never what they returned -- ``docs/roadmap.md``
    §M28.9.
    """
    row = exit_decomposition(
        legs(
            ["stop", "stop", "target", "session_close"],
            [-2.0, -4.0, 5.0, 9.0],
            [10, 20, 30, 400],
        ),
    )
    assert row["stop_legs"] == 2
    assert row["stop_net"] == pytest.approx(-6.0)
    assert row["stop_bars_med"] == pytest.approx(15.0)
    assert row["target_net"] == pytest.approx(5.0)
    assert row["session_close_bars_med"] == pytest.approx(400.0)


def test_every_exit_reason_the_simulator_can_write_is_decomposed() -> None:
    """The reasons are read from ``trades.EXIT_REASONS`` rather than listed here.

    A reason added to the simulator is reported rather than dropped out of a total that still
    sums.
    """
    reasons = list(trades.EXIT_REASONS.values())
    log = legs(reasons, [float(n) for n in range(len(reasons))], list(range(1, len(reasons) + 1)))
    row = exit_decomposition(log)

    assert sum(row[f"{reason}_legs"] for reason in reasons) == len(log)
    assert sum(row[f"{reason}_net"] for reason in reasons) == pytest.approx(log["net_pnl"].sum())


def test_the_decomposition_reads_leg_summary_rather_than_defining_its_own_total() -> None:
    """A second definition of a net total would drift from the sweep's silently.

    That is because both numbers would look reasonable -- ``CONTRIBUTING.md`` § "Statistics and
    results".
    """
    log = legs(["stop", "target", "stop"], [-2.0, 5.0, -4.0], [10, 30, 20])
    row = exit_decomposition(log)
    stopped = stats.leg_summary(log[log["exit_reason"] == "stop"])

    assert row["stop_net"] == pytest.approx(stopped["net_pnl"])
    assert row["stop_legs"] == stopped["legs"]


def test_an_exit_reason_the_log_never_took_is_absent_rather_than_zero() -> None:
    """A route that returned nothing and a route never taken are different claims."""
    row = exit_decomposition(legs(["target"], [5.0], [30]))
    assert "target_net" in row
    assert not [column for column in row if column.startswith("stop_")]


def test_a_log_with_no_legs_decomposes_into_nothing() -> None:
    """An empty frame carries no ``exit_reason`` column at all, so the guard is the lookup's."""
    assert exit_decomposition(pd.DataFrame()) == {}


def test_the_decomposition_columns_follow_the_simulator_rather_than_the_alphabet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``session_close`` sorts ahead of ``stop`` and ``target``.

    An alphabetical grouping would put the flatten before the bracket legs that decide whether
    it is reached.
    """
    log = legs(["stop", "target", "session_close"], [-2.0, 5.0, 9.0], [10, 30, 400])
    monkeypatch.setattr(campaign_report, "load_trades", lambda *_: log)

    columns = list(decompose_exits(combos(), Path("unused.duckdb")).columns)
    assert columns == [
        f"{reason}_{field}" for reason in ("stop", "target", "session_close") for field in DECOMPOSITION
    ]
    assert EXIT_ORDER.index("stop") < EXIT_ORDER.index("session_close")


def test_a_ranked_row_with_no_stored_log_is_blank_rather_than_dropped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Most ranked rows have no stored log and are still rows.

    ``campaign_report`` ranks every stored row and ``tools/campaign_shortlist.py`` stores a log
    for a chosen few.
    """
    logged = {0: legs(["stop"], [-2.0], [10])}
    monkeypatch.setattr(
        campaign_report,
        "load_trades",
        lambda _sweep, combo, _path: logged.get(combo, pd.DataFrame()),
    )
    frame = combos()

    decomposed = decompose_exits(frame, Path("unused.duckdb"))
    assert list(decomposed.index) == list(frame.index)
    assert decomposed["stop_net"].iloc[0] == pytest.approx(-2.0)
    assert decomposed["stop_net"].iloc[1:].isna().all()


def test_a_shortlists_logs_are_keyed_by_the_ids_its_rows_carry(monkeypatch: pytest.MonkeyPatch) -> None:
    """The mapping every gate-4 tool works from.

    A stored log and one re-run by ``tools/campaign_swept.py`` are read through the same loop.
    """
    logged = {0: legs(["stop"], [-2.0], [10])}
    monkeypatch.setattr(
        campaign_report,
        "load_trades",
        lambda _sweep, combo, _path: logged.get(combo, pd.DataFrame()),
    )
    frame = combos()
    stored = stored_logs(frame, Path("unused.duckdb"))

    assert set(stored) == {log_key(row) for _, row in dataframes.rows(frame)}
    assert stored[log_key(frame.iloc[0])]["net_pnl"].iloc[0] == pytest.approx(-2.0)
    assert stored[log_key(frame.iloc[1])].empty, "a row with no log is absent rather than invented"


def test_the_one_table_that_ranks_carries_the_shares_the_decomposition_sits_beside() -> None:
    """The distribution tables carry them and the ranking table did not.

    That is the half of the reading rule a shortlist most needs -- ``CONTRIBUTING.md`` §
    "Statistics and results".
    """
    assert set(SHARES) <= set(RANKED_COLUMNS)


# -- reading a dimension of the strata -----------------------------------------------------


def test_a_stratum_name_says_which_dimension_it_cuts() -> None:
    assert dimension_of("phase=CASH_OPEN") == "phase"
    assert dimension_of("regime=DIRECTIONAL@n=20") == "regime"
    assert dimension_of("volume=HEAVY@per_bar_20 q=0.20/0.80") == "volume"


def test_the_unfiltered_stratum_names_no_dimension() -> None:
    """It is the baseline every other stratum is read against, not a cut of its own."""
    assert dimension_of(UNFILTERED) == UNFILTERED
    assert dimensions(combos(stratum=[UNFILTERED] * 4)) == []


def test_every_dimension_present_is_reported_and_each_exactly_once() -> None:
    """§M27 swept twenty strata and read one pooled row per stratum.

    That is how session phase and volume went into the campaign and no finding about either came
    out.
    """
    frame = combos(stratum=["phase=MIDDAY", "phase=CLOSE", "volume=HEAVY", UNFILTERED])
    assert dimensions(frame) == ["phase", "volume"]
    assert len(in_dimension(frame, "phase")) == 2


def test_a_dimensions_influence_is_measured_inside_a_resolution_and_never_across_it() -> None:
    """Bar size is the largest lever in the campaign.

    A figure pooled over resolutions reports that instead of the dimension --
    ``docs/roadmap.md`` §M27.
    """
    frame = combos(
        stratum=["phase=MIDDAY", "phase=CLOSE", "phase=MIDDAY", "phase=CLOSE"],
        resolution=[5, 5, 15, 15],
        profit_factor=[2.0, 1.0, 2.0, 1.0],
    )
    influence = dimension_influence(frame)
    assert list(influence["resolution"]) == [5, 15]
    assert influence["eta2"].to_numpy() == pytest.approx([1.0, 1.0])
    assert set(influence["cells"]) == {2}


def test_a_frame_with_no_stratified_rows_has_no_influence_table() -> None:
    assert dimension_influence(combos(stratum=[UNFILTERED] * 4)).empty


# -- the held-out test ---------------------------------------------------------------------


def test_rank_correlation_is_one_for_an_order_that_survives_and_minus_one_for_a_reversal() -> None:
    """Spearman without scipy, which is not a dependency and must not become one."""
    order = pd.DataFrame({"profit_factor_sel": [1.0, 2.0, 3.0], "profit_factor_hold": [4.0, 5.0, 9.0]})
    reversed_order = pd.DataFrame(
        {"profit_factor_sel": [1.0, 2.0, 3.0], "profit_factor_hold": [9.0, 5.0, 4.0]},
    )
    assert rank_correlation(order) == pytest.approx(1.0)
    assert rank_correlation(reversed_order) == pytest.approx(-1.0)


def paired_rows(stratum: str, holdout: FloatArray, size: int = TOP + 10) -> pd.DataFrame:
    """Build one stratum's paired window, ranked so the shortlist is the last ``TOP`` rows."""
    return pd.DataFrame(
        {
            "root": "MNQ",
            "stratum": stratum,
            "profit_factor_sel": np.arange(size, dtype=float),
            "profit_factor_hold": holdout,
            "net_pnl_hold": np.zeros(size),
            "net_to_drawdown_sel": np.arange(size, dtype=float),
            "net_to_drawdown_hold": holdout,
        },
    )


def test_the_verdict_compares_the_shortlist_against_not_shortlisting() -> None:
    """The benchmark is the holdout median of every configuration, not zero."""
    size = TOP + 10
    row = verdict("InsideBar", paired_rows("unfiltered", np.linspace(0.4, 0.6, size))).iloc[0]
    assert row["paired"] == size
    assert row["hold_all_median_pf"] == pytest.approx(0.5)
    assert row["hold_top20_pf"] < 1.0
    assert row["top20_profitable"] == 0
    assert not row["passes"]


def test_a_shortlist_that_beats_1_but_not_the_unselected_median_does_not_pass() -> None:
    """Gate 2 is two conditions and the second is the one a profit factor alone hides.

    Selecting can be profitable and still be worse than not selecting at all.
    """
    size = 5 * TOP
    holdout = np.full(size, 3.0)
    holdout[-TOP:] = 1.5
    row = verdict("InsideBar", paired_rows("unfiltered", holdout, size)).iloc[0]
    assert row["hold_top20_pf"] == pytest.approx(1.5)
    assert row["hold_all_median_pf"] == pytest.approx(3.0)
    assert row["top20_profitable"] == TOP
    assert not row["passes"]


def test_a_stratum_is_shortlisted_within_itself_and_never_pooled() -> None:
    """The hazard §M27.4 exists to avoid.

    Pooling lets the twenty largest selection-window profit factors come from the fattest-tailed
    stratum, so a weak stratum inherits a shortlist it never produced and reads as having been
    tested.
    """
    size = TOP + 10
    unselected = np.full(size - TOP, 1.0)
    fat = paired_rows("regime=DIRECTIONAL", np.r_[unselected, np.full(TOP, 2.0)])
    fat["profit_factor_sel"] += 1000.0
    thin = paired_rows("regime=CONSOLIDATING", np.r_[unselected, np.full(TOP, 0.5)])

    rows = verdict("InsideBar", pd.concat([fat, thin], ignore_index=True)).set_index("stratum")
    assert len(rows) == 2
    assert rows.loc["regime=DIRECTIONAL", "hold_top20_pf"] == pytest.approx(2.0)
    assert rows.loc["regime=CONSOLIDATING", "hold_top20_pf"] == pytest.approx(0.5)
    assert rows.loc["regime=CONSOLIDATING", "paired"] == size


def test_a_shortlist_is_chosen_within_one_root_and_one_stratum() -> None:
    """Both are choices the selection window would otherwise get to make for free."""
    assert GROUP_KEYS == ["root", "stratum"]


def test_the_windows_are_paired_on_a_key_that_identifies_one_configuration() -> None:
    """``combo_id`` is a position in a deterministic product.

    It only means the same parameters within the same grid, root and resolution.
    """
    assert JOIN_KEYS == ["root", "resolution", "variant", "stratum", "combo_id"]


# -- the held-out half of a pair -------------------------------------------------------------


def windowed(window: str, profit_factor: list[float], **columns: object) -> pd.DataFrame:
    """Build one window's stored rows for four configurations of one cell."""
    return pd.DataFrame(
        {
            "sweep_id": 1 if window == "selection" else 2,
            "combo_id": range(4),
            "root": "MNQ",
            "resolution": 5,
            "variant": "breakout",
            "stratum": "phase=MIDDAY",
            "window": window,
            "ema_period": [20, 21, 22, 23],
            "profit_factor": profit_factor,
            "net_pnl": [1.0, 2.0, 3.0, 4.0],
            "max_drawdown": [1.0, 1.0, 1.0, 1.0],
            NET_TO_DRAWDOWN: profit_factor,
            **columns,
        },
    )


def both_windows(monkeypatch: pytest.MonkeyPatch, selection: pd.DataFrame, holdout: pd.DataFrame) -> None:
    """Serve one frame per window, the way ``load`` reads the stored databases."""
    monkeypatch.setattr(
        campaign_holdout,
        "load",
        lambda _, windows: selection if windows == ["selection"] else holdout,
    )


def test_the_held_out_rows_are_the_ones_the_selection_window_ranked(monkeypatch: pytest.MonkeyPatch) -> None:
    """The whole point of the pair.

    Reading the rows the holdout window ranks itself is the trap §M28.12 records, and both
    orders look like a shortlist afterwards.
    """
    both_windows(
        monkeypatch,
        windowed("selection", [1.9, 1.1, 1.0, 0.9]),
        windowed("holdout", [0.5, 0.6, 0.7, 2.5]),
    )
    rows = held_out("OpeningRange", "MNQ", top=2)
    assert list(rows["combo_id"]) == [0, 1], "ranked on selection, not on the window it is read on"
    assert list(rows["profit_factor"]) == [0.5, 0.6], "and every figure returned is the holdout's"


def test_the_held_out_half_comes_back_under_the_names_a_stored_row_carries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tool reading stored logs uses these rows where it would use a shortlist.

    A ``_hold`` suffix reaching one is a KeyError at every call site.
    """
    both_windows(monkeypatch, windowed("selection", [1.9, 1.1, 1.0, 0.9]), windowed("holdout", [1.2] * 4))
    rows = held_out("OpeningRange", "MNQ", top=1)
    assert not [column for column in rows.columns if column.endswith(("_sel", "_hold"))]
    assert set(rows["window"]) == {"holdout"}
    assert set(rows["sweep_id"]) == {2}, "the holdout sweep, since that is where its log is filed"
    assert rows["ema_period"].iloc[0] == 20, "the parameters travel with it"


def test_no_selection_window_figure_survives_into_the_returned_row(monkeypatch: pytest.MonkeyPatch) -> None:
    """One row must not carry two windows' statistics under one set of names.

    That is how a selected maximum gets reported as a held-out result.
    """
    both_windows(monkeypatch, windowed("selection", [1.9, 1.1, 1.0, 0.9]), windowed("holdout", [1.2] * 4))
    rows = held_out("OpeningRange", "MNQ", top=4)
    assert list(rows["profit_factor"]) == [1.2] * 4
    assert NET_TO_DRAWDOWN in rows.columns
    assert list(rows[NET_TO_DRAWDOWN]) == [1.2] * 4


def test_each_confinement_narrows_the_pair_before_it_is_ranked(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cell is one root x resolution x variant x stratum.

    A flag that parses without reaching the filter reads exactly like one that works.
    """
    selection = pd.concat(
        [windowed("selection", [1.0] * 4), windowed("selection", [9.0] * 4, resolution=15)],
        ignore_index=True,
    )
    holdout = pd.concat(
        [windowed("holdout", [1.2] * 4), windowed("holdout", [9.9] * 4, resolution=15)],
        ignore_index=True,
    )
    both_windows(monkeypatch, selection, holdout)
    assert set(held_out("OpeningRange", "MNQ", resolution=5)["profit_factor"]) == {1.2}
    assert set(held_out("OpeningRange", "MNQ", resolution=15)["profit_factor"]) == {9.9}
    assert len(held_out("OpeningRange", "MNQ")) == 8, "unconfined, the pair holds both"


def test_several_variants_rank_as_one_pool_and_one_name_keeps_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A latch arm spans four stored variants, and §M19.3 ranked its four as one pool."""
    names = ["stop=atr latch=3", "stop=opposite latch=3", "stop=opposite latch=off"]
    selection = pd.concat(
        [
            windowed("selection", [pf] * 4, variant=name)
            for pf, name in zip([1.0, 2.0, 9.0], names, strict=True)
        ],
        ignore_index=True,
    )
    holdout = pd.concat(
        [
            windowed("holdout", [pf] * 4, variant=name)
            for pf, name in zip([1.1, 2.2, 9.9], names, strict=True)
        ],
        ignore_index=True,
    )
    both_windows(monkeypatch, selection, holdout)

    pooled = held_out("SqueezeBreakout", "MNQ", top=8, variant=names[:2])
    assert set(pooled["variant"]) == set(names[:2])
    assert list(pooled["profit_factor"]) == [2.2] * 4 + [1.1] * 4, (
        "ranked across both on the selection window"
    )
    assert set(held_out("SqueezeBreakout", "MNQ", top=8, variant=names[0])["variant"]) == {names[0]}


def test_the_holdout_command_line_hands_every_named_variant_to_the_pair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: dict[str, object] = {}

    def record(_name: str, variant: object = None) -> pd.DataFrame:
        asked["variant"] = variant

        return pd.DataFrame()

    monkeypatch.setattr(campaign_holdout, "paired", record)
    argv = ["campaign_holdout.py", "--strategies", "SqueezeBreakout", "--variant", "a latch=3", "b latch=3"]
    assert campaign_holdout.main(argv) == 0
    assert asked["variant"] == ["a latch=3", "b latch=3"]


def test_a_ranking_with_no_top_keeps_every_pair_in_selection_order_and_both_halves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pool filtered after ranking needs the whole ranking, or it ends smaller than asked."""
    both_windows(
        monkeypatch, windowed("selection", [1.1, 1.9, 0.9, 1.0]), windowed("holdout", [0.5, 0.6, 0.7, 2.5])
    )
    ranked = ranked_pairs("OpeningRange", "MNQ", top=None)
    assert list(ranked["combo_id"]) == [1, 0, 3, 2]

    selection = half(ranked, "_sel")
    held = half(ranked, "_hold")
    assert list(selection["profit_factor"]) == [1.9, 1.1, 1.0, 0.9]
    assert list(held["profit_factor"]) == [0.6, 0.5, 2.5, 0.7], "the same configurations, held out"
    assert set(selection["window"]) == {"selection"}


def test_a_cell_with_no_paired_rows_raises_rather_than_returning_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An empty frame reads downstream as a shortlist whose logs were never stored.

    That sends the reader to re-run a step that would not have helped.
    """
    both_windows(monkeypatch, windowed("selection", [1.0] * 4), windowed("holdout", [1.2] * 4))
    with pytest.raises(RuntimeError, match="no paired windows"):
        held_out("OpeningRange", "NQ")

    with pytest.raises(RuntimeError, match="no paired windows"):
        held_out("OpeningRange", "MNQ", stratum="phase=CLOSE")


def test_a_split_that_was_never_run_raises_rather_than_pairing_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``paired`` returns an empty frame where one window has no rows at all.

    That is the state before ``tools/campaign_sweep.py --split`` has ever run.
    """
    both_windows(monkeypatch, windowed("selection", [1.0] * 4).iloc[:0], windowed("holdout", [1.2] * 4))
    with pytest.raises(RuntimeError, match="no paired windows"):
        held_out("OpeningRange", "MNQ")


def test_a_ranking_statistic_undefined_on_every_paired_row_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """``rank`` drops the rows it cannot order, so an undefined statistic empties the shortlist silently.

    The defect ``rank`` exists for, one level up.
    """
    both_windows(
        monkeypatch,
        windowed("selection", [float("nan")] * 4),
        windowed("holdout", [1.2] * 4),
    )
    with pytest.raises(RuntimeError, match="no profit_factor_sel to rank on"):
        held_out("OpeningRange", "MNQ")


# -- rebuilding a stored row ---------------------------------------------------------------


def test_a_stored_row_rebuilds_into_the_parameters_it_came_from() -> None:
    """What the null test is actually run on, so a coerced type here is a different strategy."""
    params = InsideBarParams(ema_period=33, atr_length=7, atr_multiplier=12.5)
    row = pd.Series({**params.as_dict(), "variant": "bracket"})
    assert rebuild(row, archetypes.INSIDEBAR) == params


def test_rebuilding_restores_the_elastic_ladder_the_variant_names() -> None:
    """``target_stretch_levels`` is not sweepable.

    It is popped from every stored row and only the variant name says which ladder ran.
    """
    row = pd.Series({**archetypes.ELASTICBAND.params_cls().as_dict(), "variant": "target=+2.0s"})
    del row["target_stretch_levels"]
    rebuilt = rebuild(row, archetypes.ELASTICBAND)
    assert isinstance(rebuilt, ElasticBandParams)
    assert rebuilt.target_stretch_levels[0] == pytest.approx(2.0)


def test_an_elastic_row_on_r_targets_rebuilds_without_a_ladder_in_its_name() -> None:
    """Neither ladder is stored, and an R-target name carries no stretch level to read."""
    params = ElasticBandParams(invert_signal=True, target_mode=TARGET_R)
    row = pd.Series({**params.as_dict(), "variant": "invert=on target=R"})
    del row["target_stretch_levels"]
    del row["target_r_multiples"]
    assert rebuild(row, archetypes.ELASTICBAND) == params


def test_an_elastic_row_on_r_targets_without_the_token_is_refused_rather_than_given_the_default() -> None:
    row = pd.Series({**ElasticBandParams(target_mode=TARGET_R).as_dict(), "variant": "invert=on"})
    del row["target_stretch_levels"]
    del row["target_r_multiples"]
    with pytest.raises(KeyError, match="no target=R token"):
        rebuild(row, archetypes.ELASTICBAND)


def test_an_inverted_elastic_row_takes_its_ladder_past_the_close_off_the_name() -> None:
    row = pd.Series(
        {**ElasticBandParams().as_dict(), "invert_signal": True, "variant": "invert=on target=+2.0s"}
    )
    del row["target_stretch_levels"]
    rebuilt = rebuild(row, archetypes.ELASTICBAND)
    assert isinstance(rebuilt, ElasticBandParams)
    assert rebuilt.invert_signal
    assert rebuilt.target_stretch_levels[0] == pytest.approx(2.0)


def test_rebuilding_restores_the_opening_range_width_ladder_the_variant_names() -> None:
    """``target_width_multiples`` is not sweepable either, and §M28.5's fade varies it by name.

    Rebuilt at the default instead, a ``target=width+mid`` row re-ran to a different net and
    ``verify`` refused it.
    """
    row = pd.Series({**OpeningRangeParams().as_dict(), "variant": "cash=30m entry=fade target=width+mid"})
    del row["target_width_multiples"]
    rebuilt = rebuild(row, archetypes.OPENINGRANGE)
    assert isinstance(rebuilt, OpeningRangeParams)
    np.testing.assert_array_equal(rebuilt.target_width_multiples, (0.5, 1.0, np.nan))


def test_an_opening_range_name_without_a_ladder_token_rebuilds_at_the_default_ladder() -> None:
    row = pd.Series({**OpeningRangeParams().as_dict(), "variant": "window=15m stop=opposite target=R"})
    del row["target_width_multiples"]
    rebuilt = rebuild(row, archetypes.OPENINGRANGE)
    assert isinstance(rebuilt, OpeningRangeParams)
    np.testing.assert_array_equal(rebuilt.target_width_multiples, OpeningRangeParams().target_width_multiples)


def test_a_width_token_with_no_known_ladder_is_refused_rather_than_given_the_default() -> None:
    """The default would re-run a different bracket, which only ``verify`` might notice."""
    row = pd.Series({**OpeningRangeParams().as_dict(), "variant": "cash-br+15m target=w5.0"})
    del row["target_width_multiples"]
    with pytest.raises(KeyError, match=r"no width ladder for 'target=w5\.0'"):
        rebuild(row, archetypes.OPENINGRANGE)


SIZING_SETS = (IBT_SIZING, IBT_SIZING_HIGH, CONFLUENCE_SIZING)
"""The sets built from fitted cuts, which exist only where the fit ran.

Every ladder they carry is another set's, so leaving them out loses nothing."""


def test_every_variant_outside_the_sizing_sets_rebuilds_at_its_ladders() -> None:
    """No stored column carries a ladder, so each must come back off the variant's name.

    The row holds only the name and the target mode, the two things a ladder is read from. One
    root suffices because a root moves only the costs, and a name shared by two ladders is
    checked against both, since a rebuild could not tell them apart.
    """
    checked: set[tuple[str, str, str]] = set()
    for which in sorted(set(VARIANT_SETS) - set(SIZING_SETS)):
        for name, build in variants_for(which).items():
            archetype = archetypes.get(name)
            for variant in build("MNQ"):
                unstored = sorted(field for field in archetype.not_sweepable if hasattr(variant.base, field))
                key = (name, variant.name, repr([getattr(variant.base, field) for field in unstored]))
                if key in checked:
                    continue

                checked.add(key)
                mode = getattr(variant.base, "target_mode", 0)
                rebuilt = rebuild(pd.Series({"variant": variant.name, "target_mode": mode}), archetype)
                for field in unstored:
                    np.testing.assert_array_equal(
                        getattr(rebuilt, field),
                        getattr(variant.base, field),
                        err_msg=f"{which}: {variant.name}",
                    )

    assert checked, "no variant was built; the test proves nothing"


def test_rebuilding_keeps_the_default_for_a_column_the_row_does_not_carry() -> None:
    row = pd.Series({"ema_period": 44, "variant": "bracket"})
    rebuilt = rebuild(row, archetypes.INSIDEBAR)
    assert isinstance(rebuilt, InsideBarParams)
    assert rebuilt.ema_period == 44
    assert rebuilt.atr_length == InsideBarParams().atr_length


# -- net-to-drawdown, the ranking Gate 4 is actually about ----------------------------------


def test_net_to_drawdown_divides_the_profit_by_the_worst_peak_to_trough() -> None:
    frame = combos(net_pnl=[100.0, -100.0, 50.0, 0.0], max_drawdown=[50.0, 25.0, 200.0, 10.0])
    assert list(net_to_drawdown(frame)) == pytest.approx([2.0, -4.0, 0.25, 0.0])


def test_a_row_with_no_drawdown_is_undefined_rather_than_infinite() -> None:
    """The defect §M27.5's tally records against profit factor, one statistic along.

    An unbounded value wins a ranking it was never measured on.
    """
    frame = combos(net_pnl=[100.0, 1.0, 1.0, 1.0], max_drawdown=[0.0, 10.0, 10.0, 10.0])
    assert np.isnan(net_to_drawdown(frame).iloc[0])
    assert not np.isinf(net_to_drawdown(frame)).any()


def test_nlargest_pads_with_undefined_rows_which_is_why_rank_exists() -> None:
    """The premise of :func:`rank`, pinned because it is the opposite of what it looks like.

    A shortlist drawn straight through ``nlargest`` carries rows it could not measure.
    """
    frame = combos(net_pnl=[100.0, 1.0, 1.0, 1.0], max_drawdown=[0.0, 10.0, 10.0, 10.0])
    frame["ntd"] = net_to_drawdown(frame)

    assert len(frame.nlargest(4, "ntd")) == 4, "premise gone; nlargest now drops them itself"
    assert frame.nlargest(4, "ntd")["ntd"].isna().any()
    assert len(rank(frame, 4, "ntd")) == 3
    assert not rank(frame, 4, "ntd")["ntd"].isna().any()


def test_rank_returns_the_largest_rows_in_order() -> None:
    frame = combos(net_pnl=[10.0, 40.0, 20.0, 30.0], max_drawdown=[10.0] * 4)
    frame["ntd"] = net_to_drawdown(frame)
    assert list(rank(frame, 2, "ntd")["net_pnl"]) == [40.0, 30.0]


def test_the_scalar_and_the_vectorised_guard_agree_exactly() -> None:
    """Two implementations of one rule.

    The faster route is pinned to the slower one rather than re-derived -- the shape
    ``guard.separate`` and ``review.rank_conditions`` use.
    """
    frame = combos(net_pnl=[100.0, -50.0, 7.0, 0.0], max_drawdown=[50.0, 25.0, 0.0, 10.0])
    scalar = [
        ratio_to_drawdown(net, dd) for net, dd in zip(frame["net_pnl"], frame["max_drawdown"], strict=True)
    ]
    assert net_to_drawdown(frame).to_numpy() == pytest.approx(scalar, nan_ok=True)


def test_a_negative_drawdown_is_undefined_too() -> None:
    """``_max_drawdown`` cannot return one, so this pins the guard rather than the producer."""
    frame = combos(net_pnl=[10.0] * 4, max_drawdown=[-1.0, 1.0, 1.0, 1.0])
    assert np.isnan(net_to_drawdown(frame).iloc[0])


def test_a_derived_statistic_is_never_reported_as_a_swept_axis() -> None:
    """It varies on every row and is not a parameter, so the predicate has to know it by name."""
    frame = combos(ema_period=[11, 22, 33, 44], net_to_drawdown=[1.0, 2.0, 3.0, 4.0])
    assert swept_axes(frame) == ["ema_period"]
    assert NET_TO_DRAWDOWN not in parameter_columns(frame)


def test_the_two_predicates_agree_on_what_a_parameter_is() -> None:
    """``swept_axes`` is ``parameter_columns`` plus a variance filter and nothing else.

    That is what stops the holdout's parameter check and the report's axis table from drifting
    apart.
    """
    frame = combos(ema_period=[11, 22, 33, 44], atr_length=[3, 3, 3, 3])
    assert set(swept_axes(frame)) <= set(parameter_columns(frame))
    assert "atr_length" in parameter_columns(frame)


# -- the holdout ranks on whichever statistic it is given -----------------------------------


def test_the_holdout_can_shortlist_on_net_to_drawdown_instead_of_profit_factor() -> None:
    """§M27.3's instruction: the two disagree on this dataset.

    The tool has to be able to take the other one.
    """
    size = 2 * TOP
    rows = paired_rows("unfiltered", np.linspace(0.9, 1.1, size), size)
    # The two rankings pick disjoint halves: profit factor ascends, net-to-drawdown descends.
    rows["profit_factor_sel"] = np.arange(size, dtype=float)
    rows["net_to_drawdown_sel"] = np.arange(size, dtype=float)[::-1]
    rows["net_to_drawdown_hold"] = np.r_[np.full(TOP, 5.0), np.full(TOP, 0.1)]

    by_drawdown = verdict("InsideBar", rows, NET_TO_DRAWDOWN).iloc[0]
    by_profit_factor = verdict("InsideBar", rows).iloc[0]

    assert by_drawdown["hold_top20_ntd"] == pytest.approx(5.0)
    assert by_drawdown["clears_drawdown"]
    assert by_profit_factor["hold_top20_ntd"] == pytest.approx(0.1)
    assert not by_profit_factor["clears_drawdown"]


def test_the_shortlisted_count_is_reported_because_an_undefined_ranking_drops_rows() -> None:
    """A cell whose rows mostly had no drawdown would otherwise report a twenty that was five."""
    size = TOP + 10
    measurable = 6
    rows = paired_rows("unfiltered", np.linspace(0.9, 1.1, size), size)
    rows["net_to_drawdown_sel"] = np.nan
    rows.loc[: measurable - 1, "net_to_drawdown_sel"] = 1.0

    row = verdict("InsideBar", rows, NET_TO_DRAWDOWN).iloc[0]
    assert row["paired"] == size
    assert row["shortlisted"] == measurable


def test_a_variant_can_be_held_out_on_its_own() -> None:
    """A narrow re-sweep lands in the same database as the campaign it follows.

    A shortlist drawn without ``--variant`` would pool two grids inside one stratum -- §M27.3.
    """
    frame = combos(variant=["bracket", "bracket", "narrow", "narrow"], window="selection")
    assert list(frame[frame["variant"] == "narrow"]["combo_id"]) == [2, 3]
    assert "variant" not in parameter_columns(frame), "variant is a tag, not an axis"


def test_narrowing_to_a_stratum_quotes_it_and_refuses_one_holding_a_quote() -> None:
    assert narrowing(strata=["phase=MIDDAY"]) == " AND c.stratum IN ('phase=MIDDAY')"
    with pytest.raises(ValueError, match="cannot be read"):
        narrowing(strata=["regime='x"])
