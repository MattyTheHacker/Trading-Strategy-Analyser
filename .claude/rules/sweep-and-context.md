---
paths:
  - "nqbt/sweep.py"
  - "nqbt/context.py"
  - "nqbt/archetypes.py"
  - "nqbt/conditions.py"
  - "nqbt/bands.py"
  - "nqbt/results.py"
  - "nqbt/dispersion.py"
  - "nqbt/timeofday.py"
  - "nqbt/regime.py"
  - "nqbt/volume.py"
  - "nqbt/compression.py"
  - "nqbt/trend.py"
  - "nqbt/higher_timeframe.py"
  - "nqbt/sessionrange.py"
  - "tests/test_context.py"
  - "tests/test_bands.py"
  - "tests/test_regime.py"
  - "tests/test_volume.py"
  - "tests/test_compression.py"
  - "tests/test_trend.py"
  - "tests/test_higher_timeframe.py"
  - "tests/test_sessionrange.py"
  - "tests/test_sweep_stats.py"
  - "tests/test_archetypes.py"
---

# The sweep and the context

Rules for designing, running and reading a campaign are in `.claude/rules/campaigns.md`.

- **Register an archetype; do not fork the sweep.** `archetypes.py` is the registry, and
  `sweep.py` names no parameter class and no run function.
- **`sweepable` reads `dataclasses.fields()`, never `__slots__`** — `__slots__` holds only the
  fields declared on the class itself, so an inherited axis would vanish. A dropped axis does
  not raise; it makes every combination along it identical.
- **`prepare` builds what a `ContextSpec` declares, not everything.** Reading an undeclared
  series raises `ContextError` naming the field to set, rather than returning `None` into a
  boolean AND. **Grids are keyed by `(kind, period)` the whole way through** —
  `ContextSpec.ma_keys` carries the pairs, each gate has a `<gate>_kind` beside its
  `<gate>_period`, and a kind is a legal sweep axis. Adding a kind means adding it to
  `conditions.MA_KINDS`, and one that does not match NT8's recursion is a fidelity break rather
  than a feature. **Build the keys with `ma_keys_from_pairs` wherever the kinds come from
  separate gates** — `ma_keys(**{gate_kind: periods})` looks equivalent and silently loses a
  gate whenever two of them share a kind, which the stock `ema`/`sma`/`sma` set always does.
  `cli.py` asks for VWAP unconditionally on purpose — `--explain` exists to show what a sweep
  did *not* read.
- **`sweep_axes` is the one mechanism for strategy × resolution × contract.** The strategy axis
  is a list of grids, not archetype names; the contract axis is carried by `bars` itself. **Do
  not add a second wrapper for a new axis.** `combo_id` means the same parameters at every axis
  point but *not* across grids, which is why `strategy` is part of the log key.
- **`results` writes both DuckDB tables by name, never by position**, which is what makes a
  nullable column safe to add to a database that already has rows. A column the frame carries
  and the table does not is **added**, so one `combos` table holds several parameter classes and
  the earlier rows read null; nothing is dropped any more. Pin dtypes on a nullable tag: an
  all-null `object` column infers as INTEGER in DuckDB, and a column both sides carry keeps the
  **stored** type — `_append_or_create` raises `ResultsError` rather than let DuckDB round `2.5`
  into a BIGINT column, so a grid sweeping `[1, 2]` where an earlier one swept `[1.0, 2.0]` is a
  loud failure and not a silent one.
- **`keep_trades` changes what `run_combination` returns, never what it measures.**
- **A `Grid` is axes or an explicit combination list, never both.** `Grid.of_combinations` exists
  for a shortlist, which is an arbitrary subset of the product that produced it and cannot be
  stated as axes — twenty stored rows crossed is thousands of combinations rather than twenty,
  and the run still reports a clean number. `combo_id` stays the position in the list, and
  `axis_values` becomes the union over it so `required_context` covers every member. **Anything
  that rebuilds a grid must carry `combos` across**: `walk_forward`'s costed rebuild does, and
  dropping it there leaves the base alone while still reporting a fold of selection.
  `docs/findings/m27-6-walkforward-montecarlo.md`.
- **Everything expensive is precomputed once in `prepare`; the sweep loop must stay cheap.**
  Never recompute an indicator inside a combination. Moving-average grids keep only the boolean
  gate unless `keep_values=True` — an order-of-magnitude difference in memory.
- **A label gate is shared, so narrow a copy of it.** The phase, slot, regime, volume,
  compression, trend and higher-timeframe gates are built on the first read of their
  arguments and handed read-only to every later reader (#407). A signal that ANDs into one in
  place raises rather than corrupting the next combination's entry; `squeeze_signal` copies its
  squeeze for exactly that. `nqbt/README.md` § "context.py".
- **`phase_filter`, `slot_filter`, `regime_filter`, `volume_filter`, `trend_filter` and
  `higher_timeframe_filter` are bitmask ints so they are sweepable**, and each signal skips the
  conjunction entirely at
  `ALL_PHASES`/`ALL_SLOTS`/`ALL_REGIMES`/`ALL_STATES`/`ALL_TRENDS`/`ALL_SIDES`.
  That is not an optimisation: an efficiency-ratio warm-up bar, a session with no volume
  baseline yet, a bar whose slope cannot be measured and a bar no coarse bar has closed before
  each pass *no* mask, so ANDing at the default would quietly drop them. A mask is therefore
  off at its everything value, not at zero, which is what `archetypes.INERT_AT` tells
  `dead_axes`.
- **A raw regime threshold is not one cut, and sweeping it against `regime_lookback` is the
  confound rather than the measurement.** `0.5` is the 59th percentile of a driftless random walk
  at a lookback of 5 and the 99.6th at 50, and the share of bars it admits moves with the bar
  size too, so cells cut by it cannot be read against each other. State the cut with
  `regime.thresholds_from_quantiles` — fitted on the selection window alone — or with
  `regime.thresholds_from_multiples` against `random_walk_ratio`, and carry the lookback in the
  stratum's name rather than crossing it with the thresholds as a second axis.
  `docs/findings/m27-5-regime-threshold.md`.
- **A higher-timeframe average is stamped from the last *completed* coarse bar, and that is the
  one thing in this module that fails silently.** A fine bar reads the coarse bar closing
  alongside it and never one closing after; anything else manufactures an edge no summary
  statistic would show. `tests/test_higher_timeframe.py` pins it with a series whose current
  coarse close is the only thing that could flip the label — do not "simplify" the projection
  without running it. `docs/roadmap.md` § "Multi-timeframe moving averages".
- **The trend label must not switch `keep_values` on, and does not.** `trend.trend_grid` builds
  a values-carrying grid over its own two periods and drops it, so the shared grids stay
  boolean-only however a sweep is configured. Do not "simplify" it into reading
  `Dataset.ma_values` — that is the 8-bytes-against-1 switch, per period, per worker.
- **The band grid is keyed by period alone, and the multiple is free.** `bands.band_grid` builds
  basis, standard deviation and stretch per period; every `entry_std`, `max_entry_std` and
  stretch target reads the same three rows, so sweeping a multiple costs nothing. Do not add the
  multiple to the key "for symmetry" with `ma_keys` — it would multiply the grid for no
  information. `docs/findings/m26-elastic-band.md`.
- **The VWAP band is the second source and has no period axis at all.** `bands.vwap_band` is one
  row rather than a grid, because its window is the session so far — so `band_period` is read
  under `BAND_BOLLINGER` alone and `vwap_min_session_bars` under `BAND_VWAP` alone.
  `elasticband_context` builds only the bands a grid's `band_source` values actually name; a
  pure-VWAP sweep builds no period grid. `docs/findings/m26-4-vwap-band.md`.
- **`dead_axes` knows one inert value per toggle, and `volume_rolling_bars` needs two.** An axis
  may name several toggles and is dead where any one of them is inert everywhere -- EmaPullback's
  third-grid trail axes name `trail_ma_stop` and `trail_on_slow` -- or, named through
  `archetypes.AnyOf`, dead only where every one of them is: every archetype reads a label's axes
  under its filter, its `size_on_*` label *or* an early exit on it (the regime, the trend, the
  volume and the higher timeframe), `archetypes.CONTEXT_GATES`. Each toggle is still compared
  against one value. `volume_rolling_bars` is inert while `volume_filter` admits everything *and*
  at every `volume_form` but `ROLLING`; only the first is caught. Sweeping the window under a
  per-bar form runs identical combinations. **Build the axes through `volume.key`** wherever a
  sweep crosses the form with the window — it drops the window from every form that does not read
  it, so the axis cannot vary where it is inert; `campaign_sweep._volume_axes` is the shape. The
  stop, target and entry modes with the same blind spot are in `.claude/rules/campaigns.md`.
- **A raw volume threshold pair is not one cut either**, for the same reason a raw regime
  threshold is not. 0.7/1.5 admits 28% of bars under `PER_BAR` and 8% under `ROLLING` on the same
  series, and the share moves with the bar size within a form too, so cells cut by it cannot be
  read against each other across either axis. State the cut with
  `volume.thresholds_from_quantiles`, fitted on the selection window alone, and carry the tail
  size in the stratum name rather than crossing it with the thresholds.
  `docs/findings/m27-8-volume.md`.
- **The two volume windows are cells and not axes, and so is anything else the fit reads.**
  `volume_rolling_bars` and `volume_baseline_sessions` change the ratio's own distribution, so
  the fitted pair moves with them exactly as it moves with the lookback -- an axis crossed
  inside one cell would read a cut fitted for a different window. `volume.describe_key` has
  always carried both, so a ladder needs no new naming; `campaign_sweep.volume_series` takes the
  rungs and `volume.key` drops the rolling one from the two forms that do not read it, which is
  what keeps a rung from being one series wearing three names.
  `docs/findings/m32-volume-windows.md`.
- **Compression is filtered on a trailing rank, never on the raw width, and that is what makes
  its raw thresholds comparable.** The width spans a factor of 17,000 across the roots,
  resolutions, forms and periods a campaign crosses, so a threshold on it is a different cut in
  every cell; the rank puts every cell within five points of the share it names. Do not
  "simplify" `compression.py` into gating the width, and do not add a quantile calibration pass
  to `campaign_sweep.py` for it without re-measuring the table first --
  `docs/findings/m19-1-compression-condition.md`.
- **The bandwidth form reads `bands.BandGrid` rather than building a Bollinger of its own**, so
  `ContextSpec.band_periods_needed()` -- not `band_periods` -- is what `prepare` builds the band
  from. A bandwidth key implies its period the way `needs_vwap_band` implies `needs_vwap`.
  `docs/findings/m26-elastic-band.md`.
- **A session range is stored per session, not per bar.** `sessionrange.SessionRangeGrid` holds
  the levels as `[n_keys, n_sessions]` and only the armed flag per bar, read through a per-bar
  `session_id`. Stamping the level per bar instead costs 16 bytes a bar **per window**, which
  every parallel worker pays; as stored it is about 5 bytes a bar whatever a sweep asks for. Do
  not "simplify" it into a per-bar level. `docs/findings/m28-1-openingrange-swept.md`.
- **`yesterday` is a session range read one session late, and not across a roll.** The campaign
  runs on raw prices, so the first session of a contract would read a low in the old contract's
  prices; `sessionrange.previous_session` blanks it from `SessionRangeGrid.new_contract`. A level
  draw replaces one row of the grid and keeps the rest, because FailedBreak's second target reads
  the other two. `docs/findings/m66-failed-break-spec.md`.
- **A rolling window's high and low are per bar, because the window moves every bar**, and keyed
  by period alone like the band grid: `compression.window_range_grid` builds them once per
  `squeeze_period`, and `compression.rolling_extremes` is the one window `range_to_atr` also
  reads. SqueezeBreakout's context builds its squeeze's own compression series on every
  combination; the shared compression filter's stay conditional on the filter.
  `docs/findings/m19-3-squeeze-breakout-swept.md`.
- **The range window and anchor are not free axes: the bar size has to divide both.** A
  cash-anchored range needs `N | 930`, which with §M13's `N | 60` leaves **`N | 30`** and rules
  60-minute bars out entirely. `sessionrange.validate_key` raises rather than measuring a window
  over a different span than it names, so a sweep crossing an unbuildable pair fails loudly.
  That is also why `campaign_sweep.Variant` carries `resolutions`: which windows exist depends on
  the resolution, and a grid crosses its axes uniformly at every axis point, so the window is a
  variant dimension rather than an axis. `tests/test_sessionrange.py` pins the divisor set.
- **A price basis is stated, never inferred, and the default is the refusing one.**
  `prepare(price_basis=...)` defaults to `PriceBasis.UNKNOWN`, and a rule that reads an
  absolute level -- round-number stop avoidance is the only one -- runs on `RAW` alone. An
  attribute carried on the frame was rejected: it fails to propagate silently and the default
  would then be the permissive answer. `docs/roadmap.md` § "The build spec's three loose ends".
  **Which wrapper forwards it is not arbitrary**: `sweep.sweep` does not, because it takes an
  already-prepared `data=` and that is the route for a caller who needs one; `prepare_for`,
  `sweep_axes` and `walk_forward` do, because each builds a dataset the caller cannot reach
  into. **The cost of forgetting falls at run time and as a crash**, twice so far: issues #330
  and #340 each blocked a whole gate on EmaCrossover's round-number arm. So
  `tests/test_price_basis.py` now reads every call site and fails on one that does not state a
  basis. A call that genuinely cannot state one goes in that file's `EXEMPT` with its reason.
- **Parallel sweeps top out around 5×, not 16×, and that is the hardware.** Per-core throughput
  drops when all physical cores are busy (mobile Ryzen, high single-core boost against a much
  lower all-core clock); SMT adds almost nothing for twice the memory. Measured, not guessed —
  don't "fix" it. Figures in `README.md`, "Performance".
- **`tier2` is written per row, not per sweep.** A combination moving any field but a cost or
  one mirroring a `[NinjaScriptProperty]` of its reconciled port -- `Archetype.fields_off_port`,
  beside `Archetype.departs_from_port` -- is `TIER1_ONLY`, so `sweep.row_tier2` stamps the
  column before `results.save_sweep`, which keeps a frame's own values. **Anything else that
  saves a sweep has to do the same** or a filtered stratum is stored as `reconciled`, as
  `tools/rerun_sweeps.py` did until #394. **A field added to a reconciled parameter class leaves
  the port by default**; name it in that archetype's `*_PROPERTIES` only once the NinjaScript has
  the property. Stored rows are re-stamped by `tools/restamp_tier2.py`.
  `docs/roadmap.md` § "Decisions taken".
- **The `annotations` table widens by name exactly as `combos` does**, so a dataset prepared
  with one more series needs no migration and the earlier rows read null. It is keyed
  `(sweep_id, combo_id, trade_id)` and joined to the other two by `results.create_trade_view`;
  the reason a parameter may filter that view but never group it is in
  `.claude/rules/stats-and-trades.md`.
