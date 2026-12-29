---
paths:
  - "tools/campaign_*.py"
  - "nqbt/randomentry.py"
  - "nqbt/walkforward.py"
  - "nqbt/montecarlo.py"
  - "nqbt/disambiguate.py"
  - "tests/test_campaign_*.py"
  - "tests/test_randomentry.py"
  - "tests/test_walkforward.py"
  - "tests/test_montecarlo.py"
  - "tests/test_disambiguate.py"
---

# Campaigns, shortlists and nulls

How the sweep itself works, how to state a regime or volume cut, and what `dead_axes` can see are
in `.claude/rules/sweep-and-context.md`.

## Choosing the variants and axes

- **ElasticBand's stop and target axes cannot be gated at all, and that is a known blind spot.**
  They are inert at every `stop_mode`/`target_mode` but one, and `dead_axes` compares a toggle
  against a single off value. Sweeping `atr_stop_multiple` under `STOP_EXCURSION` runs identical
  combinations and nothing will say so — same shape as `volume_rolling_bars`. **`band_period`,
  `vwap_min_session_bars` and `noise_lookback_sessions` are the same blind spot against
  `band_source`**, so sweeping any of them under a source that does not read it runs identical
  combinations silently. The noise trail is refused off the noise area instead. **So are the two
  signal-bar requirements**: `rejection_close_fraction` is read under `SHAPE_REJECTION` alone and
  `one_sided_lookback` only while `min_one_sided_bars` is above 0, which is why the shape is a
  variant dimension in `campaign_sweep.py` and the count is an axis carrying its own off value —
  `ELASTIC_SHAPES` is the shape. **`recovery_fraction` joins them**: it is read under
  `TRIGGER_RECOVERY` alone, so the trigger and its depth are one variant dimension
  (`ELASTIC_RECOVERY_ARMS`) rather than two crossed axes.
  `docs/findings/m26-5-signal-bar-shape.md` and `docs/findings/m26-6-recovery-entry.md`. **`invert_signal`
  belongs with them as a variant dimension**: it changes what `target_stretch_levels` and
  `band_stop_std` mean, two of the four `ELASTIC_LADDERS` ladders are refused under it and the
  other two become different targets, and the same band-stop depth is a different stop.
  `docs/nt8-fidelity.md` §M26.7.
- **An axis another entry rule made a duplicate can come back to life, and nothing reports that
  either.** §M26.5 measured `min_bars_outside` as inert under `reclaim` on 100% of cells and
  under `reversal` on 82.7%, because those shapes imply the run; the recovery trigger reads the
  run at the bar *before* the signal and so does not, and its η² is an order of magnitude higher
  there. **Do not carry an axis's measured deadness across to a variant set with a different
  entry rule** — re-measure it, because the interaction that killed it was with the rule and not
  with the axis. `docs/findings/m26-6-recovery-entry.md`.
- **OpeningRange's stop and entry axes are ElasticBand's blind spot again.** `atr_period`,
  `atr_stop_multiple` and `min_bracket_dollars` are read under `ORB_STOP_ATR` alone,
  `stop_range_fraction` under `ORB_STOP_FRACTION` alone, `entry_offset_ticks` under every entry
  mode but `ORB_ENTRY_RETEST`, `retest_offset_ticks` under that one alone, and
  `break_confirm_ticks` under `ORB_ENTRY_FADE` and `ORB_ENTRY_RETEST` alone; `dead_axes` knows
  one off value per axis, so none of them is caught. The *memory* cost is avoided —
  `openingrange_context` builds no ATR unless some combination selects the ATR stop — but
  sweeping any of them under a mode that does not read it runs identical combinations silently.
  **The stop mode and the entry mode are therefore variant dimensions rather than axes** in
  `campaign_sweep.py`, which is what keeps each variant's axes to the ones it actually reads —
  `ORB_ENTRIES` is the shape.
- **A parameter in `not_sweepable` is held at its default forever unless a variant moves it, and
  nothing reports that either.** `target_r_multiples` and `target_width_multiples` are tuples, so
  no axis can reach them; every ORB campaign from §M28.1 to §M28.8 therefore ran
  `ORB_TARGET_WIDTH` at `(1.0, nan)` and read a target axis that only the R scheme varied. This
  is worse than an inert axis rather than milder: an inert axis at least appears in the stored
  `axes` column. **Check `not_sweepable` before claiming a campaign swept a bracket** —
  `ORB_WIDTH_LADDERS` and `ELASTIC_LADDERS` are the shape a ladder has to take.
  `docs/findings/m28-11-truncated-bracket-axes.md`.
- **An axis whose best value is its last value has been truncated, not swept**, and extending it
  belongs in a new variant set built from the stored list rather than a rewritten one, so the two
  tables share cells — `ORB_LADDER_FRACTIONS` is `[*ORB_FRACTIONS, ...]` for exactly that, and
  the 1,024 shared rows are checked to agree exactly.
  `docs/findings/m28-11-truncated-bracket-axes.md`.
- **A gate can be near-empty rather than inert, and a sweep reports that as too few trades rather
  than as a defect.** ElasticBand's engulfing shape was built, measured at **138 signals in 1.66M
  MNQ bars** and removed before it reached a grid: the extension threshold is defined on the
  close, so a bar whose body ran the other way *and* covered its predecessor has usually stopped
  being beyond the band. Count the signals a new entry gate leaves before crossing it with
  anything — `MIN_TRADES` would have dropped the cells silently.
  `docs/findings/m26-5-signal-bar-shape.md`.
- **Measure what an entry already selects before adding a filter that selects the same thing.**
  ElasticBand's unfiltered 2σ VWAP extension already sits in `HEAVY` at 2.1× the base rate under
  `PER_BAR` and *below* it under `SESSION_TO_DATE`, so "require volume on the break" was partly
  already in force and partly its own reverse, decided by a form nobody had chosen. A gate's
  overlap with the signal is one boolean AND to measure and it bounds what the sweep can find.
  `docs/findings/m26-9-volume-requirement.md`.
- **A stratification yields one state per cell, so a multi-state mask is never among the cells.**
  `volume_filter` is a bitmask and `NORMAL | HEAVY` is a legal value, but `_volume_cells` — and
  every other generator in `STRATUM_GROUPS` — yields exactly one state each. A campaign that
  finds one state helping and its neighbour hurting has therefore not tested the union of them,
  and nothing in the table says so. `docs/findings/m26-9-volume-requirement.md`.
- **A re-sweep that adds an axis is its own variant set, never an edit to `VARIANTS`.** That dict
  is what §M27 and §M28.1 measured, so an added axis would leave the stored rows and the code
  that produced them disagreeing. `VARIANT_SETS` names them and each carries a `STRATUM_SETS`
  entry naming its strata **before** it runs — `docs/findings/m28-2-deferral-list.md`. **The
  variant name is the only thing separating two runs in one database**, so a set that re-runs a
  stored range has to name it differently: `ORB_GEOMETRY_VARIANTS` writes `cash-open+30m` where
  `ORB_VARIANTS` wrote `cash=30m`, and `campaign_holdout` pairs the two windows one-to-one.
- **SqueezeBreakout's stop axes carry OpeningRange's blind spot unchanged**, which is why
  `squeeze_variants` makes the stop mode a variant dimension. **The campaign's compression
  stratum reads the 20-bar bandwidth**, which is the squeeze's own series for a sixth of its
  grid, so `compression=NORMAL` and `EXPANDED` trade nothing there by construction.
  `docs/findings/m19-3-squeeze-breakout-swept.md`.

## Running a campaign

- **The sweep skips any cell already stored, and refuses one stored on other bars.** A cell is a
  variant, stratum, root, resolution and window; no reading tool de-duplicates, so a second copy
  would be counted twice. So a run interrupted part-way is resumed by running it again, and a
  cell whose `sweeps` row names other bars has to be moved aside or renamed first. **It compares
  the bars alone**, never the grid or the code, so it warns on every skip: a cell re-run after
  either changed is skipped just the same and has to be moved aside or renamed too.
- **A pool costs more than it returns on a small sweep call, and `--n-jobs` is applied per
  *call* rather than per run.** `campaign_sweep.run_point` made one call per (variant ×
  stratum) until #407, so §M33's four arms × 28 cells × 18 combinations were 112 calls of 18,
  and eight workers ran them slower than one. It now hands every cell at a point to one
  `sweep.sweep_grids` call, which `campaign_sweep.workers_for` keeps in-process below
  `SERIAL_BELOW_COMBINATION_BARS` and pools at `--n-jobs` above it. **The line is
  combinations × bars, not combinations** — a combination's cost scales with the bars and the
  pool's overhead does not, so the same count is worth pooling at one minute and not at
  fifteen. Anything else that loops over sweep calls pays the same cost.
  `docs/roadmap.md` § "A sweep call's worker count".
- **InsideBarTrailing's sizing arms share one grid and read cuts fitted before they run.**
  `ibt-sizing` holds the split and crosses `order_quantity` at 3/4/6/8 -- two contracts round a
  quarter and a half to the same lot and the params refuse it -- and every threshold the arms
  read comes from `tools/campaign_sizing.py fit` on the selection window alone. Pairs are read
  with `tools/campaign_paired.py --stratum`, because a report row otherwise pools strata.
  `docs/findings/m45-ibt-sizing-preregistration.md`.
- **`confluence-sizing` is that on every archetype, and its regime and volume strata are the
  fit's.** Each stored variant runs once per arm over its own axes, and the cut is fitted per
  root, resolution and variant into one sizing-cuts file per archetype; **a cut already in the file
  is kept**, so arms stored against it keep the cut they ran at. The symmetric arm counts labels
  of its own, fitted beside the add-only ones: a cut stored without them gains them at its own
  thresholds, and the arm refuses a cut that has none. The regime and volume cells take
  the fit's thresholds under names carrying the cut, and the sweep refuses the raw `volume`
  group, which would carry the fitted cut under the raw name.
  `docs/findings/m47-confluence-sizing-preregistration.md`.

## Reading the results

- **A stored log read from the window that ranked it is a selected maximum, not a result.**
  `campaign_shortlist.shortlist` ranks and reads one window at a time, so `--window holdout`
  takes the twenty best *holdout* rows and every figure computed off their logs carries that
  selection. `campaign_holdout.held_out` is the pair instead — the held-out rows of the
  configurations the **selection** window ranked highest — and `--held-out` is the flag that
  reaches it from `campaign_shortlist.py` and `campaign_montecarlo.py`.
  `tools/campaign_propaccount.py` and `tools/campaign_exits.py` take no `--window` at all for the
  same reason, and `tools/campaign_propobjectives.py` ranks on selection and reads the holdout in
  one pass. `docs/findings/m28-13-account-read.md`.
- **A shortlist is the wrong instrument for an A/B variant pair, and the bias is in the design
  rather than the data.** Two arms of a variant set rarely hold the same number of
  combinations -- a treatment carries the axes its rule reads -- so its shortlist is a
  best-of-more and wins on size. Measured: EmaCrossover's trailing arm has 384 combinations
  against its control's 32, its best beats the control's best in several cells, and paired
  cell by cell it is a consistent *cost*. Use `tools/campaign_paired.py` for a control/treatment
  pair and `tools/campaign_holdout.py` for a ranking. `docs/roadmap.md` § "The build spec's
  three loose ends, measured".
- **A shortlist drawn over a mixture of geometries dilutes the one that works.** Ranking across
  every range a grid swept and then testing the top twenty against a matched null pools the cells
  that separate with the cells that do not, and the excess reported is the average of both.
  Measured on OpeningRange: §M28.2's null over all five ranges put one cell under p < 0.05, and
  the same null confined to one range put seven to twelve of twenty under it on both roots — at
  two of the four lengths and neither of the others. **Rank within the variant when the variant
  dimension is the thing being measured**, which is what `--variant` is for.
  `docs/findings/m28-8-range-cross.md`.
- **An axis that is a duplicate in one arm and live in another duplicates the shortlist rather
  than shrinking it.** `dead_axes` reports an axis nothing reads; it cannot report one whose
  values a *different* rule in the same variant set collapses. Measured on ElasticBand's
  §M26.8 grid: `min_bars_outside` produced byte-identical cells on 64.7% of `shape=reversal`
  rows and 0% of `shape=any` rows, so a top-20 shortlist drawn inside a reversal arm is closer
  to a top 10 counted twice — and the sign test over paired cells counts each pair twice with
  it. Count the distinct cells a shortlist actually holds before quoting its size.
- **A pool ranked on profit factor is a pool ranked on `ambiguous_share`.** Not a tendency —
  §M28.7 measured it and §M40 walked into it: OpeningRange's unfiltered top 500 came back
  100% above `disambiguate.MIN_AMBIGUOUS_SHARE` on both roots, at a median share of 0.879 and
  profit factors between 28 and 266, every one an `entry=rejection` arm. Filter the pool by the
  stored share **before** ranking it, not after reading the result.
  `docs/findings/m40-prop-objectives.md` § "The pool, and the archive it was re-run on".
- **Read `sel_top20_pf` beside `passes`.** The held-out gate is defined on the test window
  alone, so a shortlist drawn from a space containing nothing profitable can clear it by
  luck -- DeadCatBounce does, on MNQ, with a selection-window shortlist averaging 0.940.
- **A `combos` table widening by name is what breaks the paired read, and it fails silently.**
  `campaign_crossread.paired` joins a stratum to its unfiltered twin on every parameter, so a
  column a later campaign added is null in the earlier rows and equal to nothing — **every pair
  across that column is dropped and the tool reports a clean zero**. It cost §M30 an entire
  first read: ten columns across three archetypes, from §M29, §M28.10 and three §M26 campaigns.
  `campaign_crossread.ran_at` fills a null parameter with the archetype's own default, which is
  what a row stored before the column ran at. **Do not turn that back into a list of column
  names** — the list was ten long after one campaign. `docs/findings/m30-volume-regime-recut.md`.
- **`tools/campaign_gates.py` reads a variant set's every cell from one load per archetype.**
  It calls the per-cell tools' own functions, ranks inside one arm, root, resolution and stratum
  as they do when given all four, and re-runs each shortlisted configuration once for every read.
  It opens a database only once the sweep has stopped writing it, because `results.connect`
  opens a file read-write.
- **A dense signal has no matched random-entry null, and a near-dense one fails the same way.**
  `randomentry` refuses the draw below `MIN_DRAW_FREEDOM` rather than returning the observation
  as its own null, and `campaign_null.py` exits 2 so a gate that could not run is not read as one
  that passed. A check for *zero* freedom is not enough. A context filter that thins the signal
  restores the null. Unfiltered, a trigger that is a level needs `matched_random_ranges`, which
  permutes which session's range is traded and holds the bars and the armed flags fixed.
  `docs/findings/m28-1-openingrange-swept.md` and `docs/findings/m28-2-deferral-list.md`.
