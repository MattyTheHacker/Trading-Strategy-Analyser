# Tools

The scripts in this folder drive `nqbt` from the command line: [sweeping](../README.md#sweep) a [campaign](../README.md#campaign), reading what it stored, reconciling against NinjaTrader, and the checks CI runs. Each one is a thin command line over the package. This file says what each tool is for, how to run it, and why its options and defaults are what they are; the module docstring of each tool carries its one-line summary, its usage lines and a pointer back here.

## Running a tool

Run every tool from the repository root through uv:

```bash
uv run tools/campaign_report.py --help
```

Run directly, `sys.path[0]` is `tools/` rather than the repository root, so a tool importing a sibling (`from tools.campaign_report import load`) would fail. Each such tool therefore puts the repository root on `sys.path` before its sibling imports. Tests import the tools as the `tools` package instead: `tests/` is a package, so pytest puts the repository root on `sys.path` itself.

The campaign tools read and write **one DuckDB database per [archetype](../README.md#archetype)**, `results/campaign/<Strategy>.duckdb`, which `tools/campaign_sweep.py` creates. `results/` is not committed.

## Rules every campaign reader shares

These hold across the reading tools below, so they are stated once here rather than in each section.

- **A [shortlist](../README.md#shortlist) is chosen on the [selection window](../README.md#selection-window) and read on the [held-out](../README.md#holdout) one.** A figure read from the window that chose it measures a selected maximum, not the strategy -- `docs/roadmap.md` §M28.13. `--held-out` (or `campaign_holdout.held_out`, which the tools use internally) builds that pair: the held-out rows of the [configurations](../README.md#configuration) the *selection* window ranked highest.
- **A database holding more than one [variant](../README.md#variant) needs `--variant`.** A shortlist drawn over a mixture of geometries ranks the fattest tail in it rather than the one being asked about -- `docs/roadmap.md` §M28.9.
- **Tools that read per-trade logs need `tools/campaign_shortlist.py` to have stored them first.** A row with no log, or one that cannot honestly be joined to its [bars](../README.md#bar), is named and skipped rather than silently dropped.
- **`--rerun` builds the logs in the tool instead**, on the bars the stored rows were swept on. That is the only way to read a campaign the archive has moved under -- see `campaign_swept.py` below.
- **A stored row belongs to the archive it was swept on.** Extending the archive moves the 60/40 split under every campaign stored before it, so a re-run on different bars is refused (by `campaign_null.py`) or reported (by the re-running readers), and a re-run that misses its row on the bars it was swept on is refused by `campaign_swept.py`, `campaign_gates.py`, `campaign_propobjectives.py`, `campaign_walkforward.py` and `campaign_sizing.py` as well -- `docs/roadmap.md` § "Standing traps". A refusal means the campaign needs re-sweeping or `rebuild` is wrong, not that the tool is broken.
- **Re-runs use raw prices.** `splice.load_continuous` is called without `back_adjust`, so the bars are `PriceBasis.RAW`: the prices that traded, which is what the sweep measured them as. A rule reading an absolute level therefore runs rather than being refused -- `docs/roadmap.md` § "The build spec's three loose ends".
- **Re-runs are grouped by window and [resolution](../README.md#resolution)**, because the resample and the prepared dataset are the expensive parts and every row sharing those two can share both.
- **Nothing a reader prints is a ranking unless it says so.** The distribution of a pre-chosen set is the reading; picking the best row of an output re-introduces the selection bias one level up -- `docs/findings/README.md`.

## The tools at a glance

| group                             | tools                                                                                                                                                                                                                                                                                        |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Sweeping                          | `campaign_sweep.py`, `rerun_sweeps.py`, `restamp_tier2.py`, `campaign_compare.py`                                                                                                                                                                                                            |
| Storing and re-running trade logs | `campaign_shortlist.py`, `campaign_swept.py`, `campaign_annotate.py`                                                                                                                                                                                                                         |
| Reading a campaign                | `campaign_report.py`, `campaign_holdout.py`, `campaign_paired.py`, `campaign_crossread.py`, `campaign_crossroot.py`, `campaign_labels.py`, `campaign_hold.py`, `campaign_early_exit.py`                                                                                                      |
| Testing a shortlist               | `campaign_null.py`, `campaign_contracts.py`, `campaign_montecarlo.py`, `campaign_walkforward.py`, `campaign_exits.py`, `campaign_ambiguity.py`, `campaign_review.py`, `campaign_confluence.py`, `campaign_flatten.py`, `campaign_sizing.py`, `geometry_contribution.py`, `campaign_gates.py` |
| Prop-firm accounts                | `campaign_propaccount.py`, `campaign_propobjectives.py`                                                                                                                                                                                                                                      |
| Reconciling against NinjaTrader   | `reconcile_nt8.py`, `reconcile_sim.py`, `reconcile_higher_timeframe.py`, `reconcile_order_lifetime.py`, `reconcile_passed_target.py`, `compare_exports.py`                                                                                                                                   |
| The regression gate and CI        | `capture_trade_logs.py`, `compare_trade_logs.py`, `trade_log_gate_ci.py`, `lint_commit_messages.py`, `submodule_tree_payload.py`, `numba_tuple_probe.py`                                                                                                                                     |
| Documentation                     | `findings_index.py`                                                                                                                                                                                                                                                                          |

A campaign usually runs in this order: `campaign_sweep.py --split` to store the grid on both windows; `campaign_report.py` and `campaign_holdout.py` to read it; `campaign_shortlist.py --held-out` to store the shortlist's logs; then the tests of that shortlist. `campaign_gates.py` runs those per-cell reads over every [cell](../README.md#cell) of a variant set in one pass.

## Sweeping

### campaign_sweep.py

Sweeps every registered archetype across resolution, market [regime](../README.md#regime) and [session phase](../README.md#session-phase), so "which strategy is worth improving" is a query rather than six incomparable runs.

```bash
uv run tools/campaign_sweep.py --n-jobs 8
uv run tools/campaign_sweep.py --strata context --n-jobs 8
uv run tools/campaign_sweep.py --split --n-jobs 8
uv run tools/campaign_sweep.py --split --strata phase --n-jobs 8
```

Both [roots](../README.md#root), the spliced continuous series, every resolution in `RESOLUTIONS` (a set whose arms are minutes or bar counts takes `RESOLUTIONS_BELOW_THIRTY` instead -- `docs/roadmap.md` §M13), at the root's real commission and one tick of slippage. `--split` re-runs the same grids on a selection window and a held-out window instead of the whole series, which is what makes a shortlist testable rather than a ranking of noise -- `docs/findings/m26-elastic-band.md` § "Held out, and then the test it fails".

**`--n-jobs` is applied to each sweep call**, one per archetype, root, resolution and window that runs every (variant x [stratum](../README.md#stratum)) cell together, and a call smaller than `SERIAL_BELOW_COMBINATION_BARS` (combinations x bars) stays in-process whatever it asks for, because below that a pool costs more than its workers return -- `docs/roadmap.md` § "A sweep call's worker count".

**One database per archetype**, under `results/campaign/`. A convention rather than a constraint since `_append_or_create` learned to widen a table instead of dropping what it does not recognise -- `docs/roadmap.md` §M27. Rows carry their variant's own name, so a re-sweep lands in the same database as the campaign it follows and stays separable: pass `--variant <name>` to the reading tools. **A cell already stored is skipped**, keyed by variant, stratum, root, resolution and window, and one stored on other bars is refused: no reading tool de-duplicates, and `tools/campaign_holdout.py` pairs the windows one-to-one, so a second copy of a cell would be counted twice. A pass interrupted part-way is resumed by running it again. **The skip compares the bars alone**, not the grid, the costs or the code that produced the rows, so every skip is logged as a warning; a cell re-run after any of those changed has to be moved aside or run under another name. **`--extend-stored`** sweeps a stored cell again and adds its rows where this run's grid tries an axis value the cell does not hold yet, which is how `orb-fade` adds its tighter stops to the fade cells `orb` stores. It compares axis values, not a grid's fixed settings, and adds the whole grid, so a value both grids try is stored twice and every reader counts both copies, as it did when the two sets were first stored. A cell already holding every value is still skipped. [`resweep.md`](resweep.md) lists the commands that re-sweep every stored campaign from scratch, and then every other sweep the code can run.

**Commission is per root and never one figure for both sizes**: the point value differs tenfold and the commission does not, so [MNQ](../README.md#nq-and-mnq)'s number applied to NQ flatters it. The micros take MNQ's figure and the full-size roots take NQ's -- `docs/roadmap.md` § "Commission on the roots beyond NQ".

#### Strata

**Strata are one dimension at a time, never crossed.** `--strata core` is unfiltered, then once per regime and once per session phase; `--strata context` adds the volume, compression, trend and higher-timeframe [cuts](../README.md#cut) and appends to the same databases. Each dimension is also nameable on its own -- `unfiltered`, `regime`, `phase`, `volume`, `compression`, `trend`, `htf` -- which is how a held-out pass adds one at a time. A held-out test of a stratified shortlist is a smaller sample twice over, so `--split` defaults to the unfiltered stratum alone unless one is named.

Some groups **re-cut** a dimension another group already owns, so `--strata all` leaves them out rather than running that dimension twice under two sets of names: `directional` and `consolidating` (one regime cell each, without its four siblings), `trend-up` (one trend cell), `midday` (one phase), `volume-forms` (the volume dimension under all three forms and a fitted cut) and `compression-forms` (the compression dimension under both its forms).

- **`--strata slot`** cuts the cash hours into the 13 half-hour slots from 09:30 to 16:00 ET, a cell each named by the Eastern time it begins (`slot=0930` to `slot=1530`), through `slot_filter`. It is the phases' clock cut finer, so it is a re-cut and `all` leaves it out, as does every set that runs every dimension. Every bar size the campaign runs divides a slot; one that does not is refused -- `docs/nt8-fidelity.md`, "Entries in one half-hour slot of the session", and `docs/findings/m56-session-slots-preregistration.md`.

```bash
uv run tools/campaign_sweep.py --split --strata slot --resolutions 2 5 10 15
```

- **`--strata volume-forms`** makes a cell per (form, tail size, state), so "an unusually busy bar" and "an unusually busy session so far" are separable statements rather than one of three the campaign happened to ask. **`--volume-quantiles`** fits each form's thresholds to its own distribution on the selection window, because a raw pair is a different share of bars under each form. Three tail sizes are fitted rather than one, because the cut decides who is in `HEAVY` and a stratification read off a single unexamined cut is the cut's result -- `docs/roadmap.md` §M27.8.
- **`--volume-rolling-bars` and `--volume-baseline-sessions`** move the two windows every stored row holds at 30 and 20. **A rung is a cell and not an [axis](../README.md#axis)**, for the reason a regime lookback is: the window changes the ratio's distribution, so the threshold pair moves with it. The cell name already carries both windows (`volume.describe_key`), so a ladder lands beside the stored rows rather than on top of them. **`--volume-forms`** narrows which forms a pass runs, which keeps a rolling ladder from re-running the two forms that do not read the window. The series are built through `nqbt.volume.key`, which drops the rolling window from every form but `ROLLING`, and deduplicated after that drop so a ladder does not build one identical per-bar series per rung -- `docs/findings/m32-volume-windows.md`.
- **`--regime-quantiles`** replaces the regime stratum's raw thresholds with a pair fitted to the efficiency ratio's own distribution at each `(resolution, lookback)`, and splits the stratum into one cell per lookback -- `regime=DIRECTIONAL@n=20 q=0.20/0.80`. A cell rather than an axis because the thresholds move with the lookback and a sweep crosses its axes. The fit is taken on the selection window at every window, so a held-out run reads a cut it did not see. Why a raw pair cannot be swept against the lookback, and what the quantiles are chosen for: `docs/roadmap.md` §M27.5. **The cell size is in the name**, so two of them can live in one database -- the rows §M30 wrote carry the earlier bare `@n=20` and are the stated pair, which `docs/roadmap.md` §M31 re-ran under the name that says so.

```bash
uv run tools/campaign_sweep.py --strata volume-forms --split --volume-quantiles --n-jobs 8
uv run tools/campaign_sweep.py --strata volume-forms --split --volume-quantiles --volume-forms ROLLING --volume-rolling-bars 10 90 --n-jobs 8
uv run tools/campaign_sweep.py --strategies OpeningRange --strata directional --split --regime-quantiles 0.10 0.90 --n-jobs 8
```

**A stratum that would change what an arm is gets refused before anything runs.** A cell's fields are laid over the variant's, so where an arm sets a field the cell also sets, the cell overwrites it: `side-count`'s phase gate, `spec`'s confluence filters, a sizing arm's fitted thresholds under `--regime-quantiles`. Under an arm that counts its gates (`confluence_required` of 1 or more), the cell's filter would be one vote among them rather than a filter. Either way the rows would be stored under the stratum's name. A cell holding the value the arm already runs at is allowed, which is how `confluence-sizing` runs its regime and volume cells at its own fit; under an arm that counts its gates, any filtered cell is refused.

#### Variant sets

`--variants` picks the grid. `campaign` (the default) is what §M27 measured, per archetype, and **a re-sweep that changes an axis gets its own variant set** rather than an edit to that grid, where it would leave the stored rows and the code that produced them disagreeing. Most sets come with a `--strata` group of the same name holding the cells stated for them in advance. A variant the resolution cannot express is skipped rather than raising; only a session-anchored range does this, because its anchor and window must both be whole numbers of bars (a 5-minute range does not exist on 10-minute bars) -- `docs/roadmap.md` §M28.

| `--variants`           | what it runs                                                                                                                                                            | record                                                            |
| ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| `campaign`             | every archetype's campaign grid                                                                                                                                         | `docs/roadmap.md` §M27                                            |
| `narrow`               | InsideBar's entry held fixed per bar size, its [bracket](../README.md#bracket) pair crossed; each variant declares its own resolution, so `--resolutions` is not needed | `docs/roadmap.md` §M27.3                                          |
| `spec`                 | EmaCrossover's moving-average trail, round-number avoidance and confluence count, each against a control in the same pass                                               | `docs/roadmap.md` § "The build spec's three loose ends, measured" |
| `orb`                  | OpeningRange's deferred anchors, entry mechanisms and stop levels                                                                                                       | `docs/roadmap.md` §M28.2                                          |
| `orb-fade`             | §M28.2's parked fade, over the bracket it was parked for                                                                                                                | `docs/roadmap.md` §M28.5                                          |
| `orb-rejection`        | the fourth ORB entry over that same bracket, so the two reversion entries differ by their entry rule alone                                                              | `docs/roadmap.md` §M28.7                                          |
| `orb-geometry`         | the range's anchor crossed with its length, on all four entries, each at the bracket its own campaign swept                                                             | `docs/roadmap.md` §M28.8                                          |
| `orb-followthrough`    | the bracket denominated in the **trailing** follow-through rather than the session's own range width, against a control on the same bars                                | `docs/roadmap.md` §M28.10                                         |
| `orb-bracket`          | the stop fraction carried past `1.0`, crossed with the width target ladder                                                                                              | `docs/roadmap.md` §M28.11                                         |
| `elastic-shape`        | what the signal bar itself has to look like, over the VWAP source §M26.4 left standing, with the no-requirement control in the same pass                                | `docs/roadmap.md` §M26.5                                          |
| `elastic-volume`       | the shape §M26.5 carried forward crossed with the volume states, each cell cut on its own distribution (run with `--volume-quantiles`)                                  | `docs/roadmap.md` §M26.9                                          |
| `elastic-channel`      | that shape pair crossed with the channel, over the same held bracket, so a volume cell's sign can be attributed to one of them                                          | `docs/roadmap.md` §M33                                            |
| `elastic-recovery`     | the bar that closes back inside once the run outside the band ends, against the shapes read on a bar still outside                                                      | `docs/roadmap.md` §M26.6                                          |
| `elastic-band-stop`    | a stop on the channel the entry was measured against, beside the three that are a distance or a bar extreme                                                             | `docs/roadmap.md` §M26.8                                          |
| `elastic-invert`       | the fade and the inverted signal on the same signal bars, both on R targets and each on its own stretch ladder, in every stratum                                        | `docs/findings/m26-7-inverted-signal-preregistration.md`          |
| `elastic-noise`        | the noise area's rule, it decided on every bar, it without the trail, and its fade, in every stratum                                                                    | `docs/findings/m57-noise-area-preregistration.md`                 |
| `hold`                 | **every** archetype's stored campaign grid once per maximum hold time, the uncapped arm included                                                                        | `docs/findings/m29-maximum-hold-time.md`                          |
| `emapullback-trail`    | EmaPullback's stored grid with its stop fixed, and trailed on the slow average that placed it                                                                           | `docs/findings/m37-ema-pullback-trail-on-slow.md`                 |
| `side-count`           | EmaCrossover's confluence count over the phase and the three filters relative to the trade's side: the control, each gate alone and at least one to all four            | `docs/findings/m55-side-count-preregistration.md`                 |
| `emapullback-ma-trail` | §M37's two stops under new names, and the stop trailed on an average of its own over the grid EmaCrossover's trail ran                                                  | `docs/findings/m53-ema-pullback-ma-trail-preregistration.md`      |
| `emapullback-confirm`  | EmaPullback's market entry against its confirmation entry at two order lifetimes, both kind axes held at `ema`                                                          | `docs/findings/m39-ema-pullback-confirmation-entry.md`            |
| `ibt-sizing`           | InsideBarTrailing's stored grid with its split held, crossed with a quantity axis, once per sizing arm, over the cuts `tools/campaign_sizing.py fit` wrote first        | `docs/findings/m45-ibt-sizing-preregistration.md`                 |
| `ibt-sizing-high`      | §M45's splits and tiers again at 0.6 and 0.8 rather than a quarter and a half, over the same fitted cuts                                                                | `docs/findings/m45-ibt-sizing-result.md`                          |
| `confluence-sizing`    | the confluence size on every archetype: each stored grid once per arm, the regime and volume strata cut at the fit's own thresholds                                     | `docs/findings/m47-confluence-sizing-preregistration.md`          |
| `early-exit`           | **every** archetype's stored campaign grid once per conditional early-exit arm, the control with every rule off included                                                | `docs/findings/m48-early-exit-preregistration.md`                 |
| `early-exit-2`         | **every** archetype's stored campaign grid once per arm of #369's second tier and two breakeven arms, the control with every rule off included                          | `docs/findings/m50-early-exit-tier-2-preregistration.md`          |
| `early-exit-3`         | **every** archetype's stored campaign grid once per arm of #369's third tier, the control with every rule off included                                                  | `docs/findings/m52-early-exit-tier-3-preregistration.md`          |
| `ibt-structure`        | InsideBarTrailing's stored grid once per structure-trail arm, the runner trailing the high-water mark included as the control                                           | `docs/findings/m49-structure-trail-preregistration.md`            |
| `ibt-structure-ends`   | §M49's structure-trail variants under their stored names, and every arm past the ends of its ladders                                                                    | `docs/findings/m49-structure-trail-result.md`                     |

```bash
uv run tools/campaign_sweep.py --variants narrow --strata narrow --split --regime-quantiles --n-jobs 8
uv run tools/campaign_sweep.py --variants orb-fade --strata orb-fade --split --extend-stored
uv run tools/campaign_sweep.py --variants elastic-volume --split --strata elastic-volume --volume-quantiles
uv run tools/campaign_sweep.py --strategies ElasticBand --variants elastic-invert --split --strata elastic-invert --resolutions 1 2 5 10 15
uv run tools/campaign_sweep.py --strategies ElasticBand --variants elastic-noise --split --strata elastic-noise --resolutions 1 2 5 10 15
uv run tools/campaign_sweep.py --variants hold --split --strata hold --resolutions 1 2 5 10 15
uv run tools/campaign_sweep.py --variants emapullback-confirm --split --strata emapullback-confirm --resolutions 2 5 10 15 --n-jobs 12
uv run tools/campaign_sweep.py --variants emapullback-ma-trail --split --strata emapullback-ma-trail --resolutions 2 5 10 15
uv run tools/campaign_sweep.py --strategies EmaCrossover --variants side-count --split --strata side-count --resolutions 1 2 5 10 15
uv run tools/campaign_sweep.py --strategies SqueezeBreakout --variants squeeze-latch --split --strata squeeze-latch --resolutions 2 5 10 15
uv run tools/campaign_sizing.py fit --resolutions 5
uv run tools/campaign_sweep.py --strategies InsideBarTrailing --variants ibt-sizing --split --strata ibt-sizing --resolutions 5 --n-jobs 12
uv run tools/campaign_sweep.py --strategies InsideBarTrailing --variants ibt-sizing-high --split --strata ibt-sizing-high --resolutions 5 --n-jobs 12
uv run tools/campaign_sizing.py fit --strategy ElasticBand --resolutions 2 5 10 15
uv run tools/campaign_sweep.py --strategies ElasticBand --variants confluence-sizing --split --strata confluence-sizing --resolutions 2 5 10 15
uv run tools/campaign_sweep.py --variants early-exit --split --strata early-exit --resolutions 2 5 10 15 --n-jobs 12
uv run tools/campaign_sweep.py --strategies InsideBarTrailing OpeningRange --variants early-exit --split --strata midday --resolutions 2 5 10 15 --n-jobs 12
uv run tools/campaign_sweep.py --variants ibt-structure --split --strata ibt-structure --resolutions 15
uv run tools/campaign_sweep.py --variants ibt-structure-ends --split --strata ibt-structure-ends --resolutions 5 10 15
```

#### Why the grids look the way they do

**A mode is a variant, not an axis.** Where one parameter is read only under some values of another -- a trail's period with the trail off, a rejection depth under a non-rejection shape -- crossing the two as axes runs identical combinations that `dead_axes` cannot see. So every such mode is a variant dimension, and each variant carries only the axes it reads -- `.claude/rules/sweep-and-context.md`. A tuple (a target ladder, for instance) is not sweepable either, so it too is one variant per value, and a stored ElasticBand ladder is read back off the variant name's `target=` token.

- **`campaign`.** EmaPullback sweeps both moving-average kinds and both periods, which no earlier campaign here did: its two averages are the level price returns to *and* the level the stop sits on, so this is where §M27's "the averages are nearly inert" reading was least safe. `touch_mode` and `require_turn` are axes because every value reads every other axis; the trail is held off -- `docs/findings/m34-ema-pullback-spec.md`. SqueezeBreakout is one variant per (stop, target) for OpeningRange's reason, with the squeeze form as an axis because both forms read the period, baseline and threshold -- `docs/findings/m19-2-squeeze-breakout-spec.md`.
- **`campaign` on FailedBreak.** One variant per level, target scheme and re-break exit, 18 in all, each over the same four axes. The level is what is measured and a target ladder is a tuple, so neither can be an axis; the re-break is a variant so `campaign_paired.py` can read it as a pair. `docs/findings/m66-failed-break-spec.md` § "The axes".
- **`narrow`.** InsideBar's entry is held per resolution, so the re-sweep varies the bracket and nothing else. Each value is the one held by more than half of the stored campaign's `regime=DIRECTIONAL` top twenty: the selection window's best twenty per root on [profit factor](../README.md#profit-factor), because §M27 ranked that way, pooled over both roots. Where no value has a majority, the NinjaScript default stands rather than a coin flip, which is the campaign's own finding that the moving-average axes barely matter. On §M27's own rows that rule gives exactly the five- and ten-minute entries §M27.3 chose. The entries are now read from the rows §M44 re-swept, at every resolution but one minute, which has no selection window; thirty's from the campaign's first 30-minute rows, swept on 2026-10-20; held, never re-tuned -- `docs/roadmap.md` §M27.3. **An entry belongs to the archive its campaign rows were swept on**: after the campaign is re-swept on newer data, re-read the entries before `narrow` runs on it.
- **`spec`.** The shared axes are deliberately a coarse cut, with the moving-average kind dropped: §M27's [gate 1](../README.md#gate) puts every kind axis below 0.04 eta-squared, and a large shared grid would bury the three new axes the set exists to ask about. The ATR and swing stops are variants because each one's axis is inert under the other. The trail is a variant with `trail=off` as the control in the same pass. Round numbers are tried at 5 and 25 points, the two spacings a discretionary NQ trader would name: the rule only ever moves a stop that lands exactly on one, so a denser ladder buys resolution the rule does not have, and every one of those cells needs raw prices. The confluence count is measured over the regime, volume and compression filters, all side-neutral; trend and higher-timeframe name a direction and would measure the long half rather than the count, and three is the smallest number that makes the count interesting (at two, the only legal count is the union).
- **`side-count`.** `spec`'s grid and stops again, with the count moved onto gates that point the trade's way: the cash-open and midday phases as one gate, and the trend, the higher-timeframe side and the VWAP side relative to the side each bar would be entered on, which do not measure the long half as the absolute filters would. Nine arms per stop -- the control, each gate alone and at least one to all four -- so each gate's own effect is read beside the count. Unfiltered alone, because a stratum is a filter too. Every name carries a `gates=` token no stored EmaCrossover row has -- `docs/findings/m55-side-count-preregistration.md`.
- **`orb`.** The ranges add §M28's anchor axis, which §M28.1 never left: `overnight` is the session open through to the cash open (what "the overnight range" and FX's "London breakout" both name) and `london=60m` is the first hour of the European cash session. The three entry mechanisms are variants because `entry_offset_ticks` is inert for a retest and `retest_offset_ticks` for the other two; `tp_multiplier` is swept only under the R target, where it lives. The stop fraction `[0.25, 0.5, 0.75, 1.0]` is **one axis where §M28.1 had two modes**: `1.0` reproduces the opposite-extreme stop exactly, offset included, and `0.5` is the midpoint stop, so the axis contains the only stop that passed gate 1. The ATR stop is gone -- §M28.1's own deferral, 0 of 10 cells and half the runtime. The strata add the one trend cell §M28.1's gate 3 passed on both roots, as its own group so the re-sweep names its strata before it runs rather than picking them afterwards -- `docs/roadmap.md` §M28.2.
- **`orb-fade` and `orb-rejection`.** A fade's stop runs **outward** where a breakout's runs inward, because the extreme it enters at is the one it stops behind; §M28.2's axis never placed it anywhere tight. `[0.02, 0.05, 0.10, 0.25]` extends the same axis downward and keeps `0.25` as its endpoint, so new and parked rows share a cell exactly -- `docs/roadmap.md` §M28.5. `target=width+mid` adds the range **midpoint** as a first target, which is what a rejection trade aims at and the first target in the band-reversion convention §M26 records. The rejection's limit rests `[0, 1, 4, 8]` ticks inside the extreme: `0` is not the setup, since a limit on the extreme needs price to trade *through* it under `IsFillLimitOnTouch = false`; from one tick in, a [fill](../README.md#fill) measures "came this close and turned" -- `docs/roadmap.md` §M28.7. The rejection's bracket is held at exactly what §M28.5 swept, so the entry is the only thing that moved. Both reversion entries are asked about `unfiltered` and `regime=CONSOLIDATING`, stated before either ran: a range that holds is a range worth trading back from.
- **`orb-geometry`.** All four entries each carry the bracket their own campaign gave them rather than one shared grid, so the range is the only thing that moves; a single bracket would move two things at once on two of them. The windows are §M28's three, the hour most sources mean by "the ORB", and the lengths that bracket it, plus the overnight span because it reproduces §M28.2's `overnight` range and anchors the gradient to a stored measurement. Which (anchor, window) cells exist is derived from the session template -- a range must complete before the phase the [forced flat](../README.md#forced-flat) falls in -- and whether a resolution can express one is computed, since both anchor and window must be whole bars. Range names carry `+` where stored ones carry `=`, so the two cannot collide -- `docs/roadmap.md` §M28.8.
- **`orb-followthrough` and `orb-bracket`.** Both run only the 15- and 30-minute cash ranges, the two §M28.8's gate 3 separated from a permuted range, so the question is asked where there is an edge to lose. The trailing median is taken over 20, 60 and 250 sessions (a month, a quarter, a year), because the lookback decides whether the scale tracks the regime or averages over it. The scale applies to the target, the stop or both, one arm each, since [#261] names both halves. The follow-through mode is a variant because `follow_through_sessions` is inert at `ORB_SCALE_NONE`, with the control on the same bars in the same pass -- `docs/roadmap.md` §M28.10. `orb-bracket` carries the stop fraction past `1.0`, where it sat on the boundary as the winner on both roots and windows ([#262]), built from the original axis so every stored cell re-runs at exactly its own fraction; past `1.0` the stop sits outside the range. Its width ladders include the parameter default (the ladder every ORB campaign ran without varying it), `target=runner` (no target, both [legs](../README.md#leg) to the forced flat) and the only two-distance scale-out. Names carry `cash-ft+` and `cash-br+` because the variant name is the only thing separating two runs in one database -- `docs/roadmap.md` §M28.11.
- **`elastic-shape`.** Of the four target ladders it keeps two, the midline and the one patience found, named out of the ladder dict rather than restated so the two campaigns cannot drift on what a ladder means. `shape=any` is the control: the same axes over the entry §M26.4 left, with no requirement on the bar -- `docs/roadmap.md` §M26.5.
- **`elastic-volume` and `elastic-channel`.** Both hold the same bracket (`entry_std`, `stop_mode`, `max_hold_bars`), named once so the two sets can be read against each other and copied into each variant so nothing can mutate both. Three of §M26.5's axes are held rather than swept, so the added cells are the volume strata and not a wider grid: `min_one_sided_bars` (a dead value at its low end and a cost at its high end), `min_bars_outside` (a duplicate of the reversal shape on 82.7% of cells) and the target ladder -- `docs/roadmap.md` §M26.9. §M26.9 and §M30 returned opposite answers from grids differing three ways at once, so `elastic-channel` moves only the channel and the shape; the channel is a variant because `band_period` is read only under Bollinger and `vwap_min_session_bars` only under VWAP, and the Bollinger period is pinned at 20 (its default and the middle of §M30's ladder), which costs that arm §M30's best-of-three -- `docs/findings/m33-channel-volume.md`.
- **`elastic-recovery`.** The trigger and its depth are one variant because the depth is inert under the extended trigger. There are two controls, because §M26.5 asked whether requiring a reaction beats requiring nothing and this asks whether waiting for it beats reading it off a bar still outside. A fourth depth, 0.5, was measured and left out: it leaves 140 signals in 1.66M MNQ bars. `min_one_sided_bars` is dropped for §M26.5's reason; `min_bars_outside` stays, because under the recovery trigger it is not a duplicate -- `docs/roadmap.md` §M26.6.
- **`elastic-band-stop`.** `stop_mode` becomes the arm, so a cell differs from its control only by where the stop went; the band depth is part of the arm because it is inert under the other three schemes, and the three existing stops are arms rather than stored rows because a stored row came from a different grid. The entry is held at `shape=any` and `shape=reversal` -- one with a measured excess and one without -- to tell a stop scheme being ranked from the bars under it -- `docs/roadmap.md` §M26.8.
- **`elastic-invert`.** Five arms over one shared bracket: the fade and the inverted signal on R targets, then the fade at the midline and the inversion at `+1.0` and `+2.0` standard deviations. Only the R pair can share a ladder: an inverted stretch level is measured past the signal bar's close rather than from the basis, so the `target=+1.0s` and `target=+2.0s` tokens name the same tuples as the fade's sets and a different level, and `campaign_shortlist.rebuild` reads them back that way. The bracket keeps the three stops that mean the same thing on either side, and both R arms run the default R ladder, the only one a rebuild can restore. Every stratum, as `emapullback-trail` ran -- `docs/findings/m26-7-inverted-signal-preregistration.md`.
- **`elastic-noise`.** Four arms over one grid on the noise area: the paper's rule, decided on the half hour and trailed on the band's edge or the VWAP; the same decided on every bar; the same without the trail; and the half-hour signals faded back to the nearer anchor. The grid is the band's multiple at `1.0`, `1.5` and `2.0`, flat at the cash close or the session close, and the account stop or one in ATRs. The momentum arms hold one runner, as the paper has no target. Every stratum; a phase the band cannot reach trades nothing. Every name carries a `noise=` token no stored ElasticBand row has, and a `target=` token the shortlist rebuild reads the ladder back from -- `docs/nt8-fidelity.md`, "The noise area", and `docs/findings/m57-noise-area-preregistration.md`.
- **`hold`.** The ladder `(0, 5, 10, 20, 40, 80)` is a **bar count, not a duration** -- 20 bars is 20 minutes at one resolution and five hours at fifteen -- so it is never read pooled across resolutions. Its top is deliberately past where the session flatten binds at coarse resolutions: an arm that cannot bind has to read as its control. The axes are otherwise §M27's, so every arm holds the same number of combinations and the comparison is paired, and the `hold=0` arm is also the check that generalising the cap moved nothing. `max_hold_bars` is dropped from the axes, because ElasticBand sweeps it at `[0, 30]` and an axis beats the base it is crossed with -- leaving it would run six identical arms and report the ladder as inert. Every name carries a `hold=` token no stored row has. It skips 30 minutes, where a session is 46 bars -- `docs/roadmap.md` §M13.
- **`emapullback-trail` and `emapullback-confirm`.** The `trail=off` arm is §M35's grid under a name no stored row carries, so it is both the control and the check that adding the mode moved no stored row. The confirmation run holds both kind axes at `ema`, since §M35 measured them as inert and inverting across the split, which keeps three arms inside §M35's run time.
- **`emapullback-ma-trail`.** Three arms over §M35's grid: §M37's fixed stop and slow-average trail under `trail2=` names, which neither the stored rows nor §M37's carry, and the stop trailed on a third average over exactly the grid `spec`'s `trail=on` ran on EmaCrossover, so the archetype is the only change against that test. Only the third arm carries the trail's three axes, which the other two leave unread. Where its average is the slow one at the stop's 2-tick offset it trails the same stop as the slow arm, so those rows must reproduce the slow arm's exactly -- `docs/findings/m53-ema-pullback-ma-trail-preregistration.md`.
- **`squeeze-latch`.** §M19.3's four stop and target variants, each once unlatched and once per latch length of `(3, 6, 12)` bar closes, so every arm holds the same 1,728 combinations and a gate-2 count is not a best-of-more. `latch=off` is §M19.3's grid under a name no stored row carries, so it is both the control and the check that adding the latch moved no stored row; the arms are named as the early-exit sets' are, so `campaign_early_exit.py --set squeeze-latch` pairs them. The lengths are a bar count, so like `hold` they are never read pooled across resolutions -- `docs/findings/m58-squeeze-latch-preregistration.md`.
- **`early-exit`.** Twenty-seven arms, one rule on in each: the control; the not-working exit at bars `(3, 5, 10, 20)` crossed with thresholds `(-0.5, 0, 0.25, 0.5)` R; losing inside `(15, 30, 60, 120)` minutes of the close; the regime exit; and the trend exit under both forms -- the last two with and without "only if losing". **Every stored axis is kept**, unlike `hold`: ElasticBand's `max_hold_bars` of `[0, 30]` sits past the ladder's top bar, so no combination is refused as unable to fire. Its stratum is unfiltered; the two #344 candidates' midday cell is a second pass named with `--strategies`, because `--strata midday` would otherwise run it for all nine. Every name carries an `exit=` token no stored row has -- `docs/findings/m48-early-exit-preregistration.md`.
- **`early-exit-2`.** Thirty-nine arms, one rule on in each: the control; the excursion exit at bars `(3, 5, 10, 20)` crossed with `0.5` and `1` R; the not-working exit timed at `(15, 30, 60)` minutes, losing or short of a `0.5` R excursion; the invalidation exit with and without "only if losing"; the stepped age stop at bars `(3, 5, 10)` crossed with fractions `0.5` and `1`, and at `0.5` only while losing; the age stop's line over 10 and 20 bars; the late stop inside `(15, 30, 60)` minutes of the close at each of its three levels; and the breakeven stop at `0.5` and `1` R. Every bar-timed arm acts before ElasticBand's hold cap of 30, so every stored axis is kept. It runs as `early-exit` does, unfiltered and then the two midday cells by `--strategies`. Every name carries an `exit2=` token, which neither the stored rows nor `early-exit`'s carry -- `docs/findings/m50-early-exit-tier-2-preregistration.md`.
- **`early-exit-3`.** Thirty-seven arms, one rule on in each: the control; the stall at `(3, 5, 10)` closes; the higher-timeframe, thin-bar and heavy-bar exits; closes against at `(2, 3, 4)` in a row; one close against by `0.5` and `1` ATR; each of those with and without "only if losing"; the phase exit; the volatility exit at `(1.25, 1.5, 2)` times the entry's ATR; the give-back armed at `0.5` and `1` R crossed with giving back half and all of it; and the not-working exit at bars `(5, 10, 20)` with and without a shorter count of `(3, 5, 10)` against the trend. Every label is read at its default, the same on every archetype, and every bar count acts before ElasticBand's hold cap of 30, so every stored axis is kept. It runs as `early-exit-2` does. Every name carries an `exit3=` token, which no earlier set's names carry -- `docs/findings/m52-early-exit-tier-3-preregistration.md`.
- **`ibt-sizing`.** Every sizing arm crosses contract counts `[3, 4, 6, 8]`. Three is the floor because a quarter and a half both round up to one lot of two contracts, and every tier would run as its own control there -- `docs/nt8-fidelity.md` §M45.
- **`ibt-sizing-high`.** Eight arms, §M45's shape one rung up: the 0.8 and 0.6 splits, and each earliness rule with an early entry banking 0.6 and an established one 0.8, beside its inverse. `split=0.8` is the control, as `split=0.5` was §M45's. The contract counts are `[5, 6, 8, 10]`: below five a 0.8 split rounds up to the whole position and leaves no runner, which the parameter class refuses, and six and eight are kept so a rung can be set beside §M45's at the same size. It reads the cuts `tools/campaign_sizing.py fit` wrote for §M45 and fits nothing new. Tier names carry `@0.6/0.8`, so none collides with §M45's in one database -- `docs/findings/m45-ibt-sizing-result.md` § "What this settles, and what it does not".
- **`ibt-structure`.** Twenty-five arms: the runner trailing the high-water mark, under a name no stored row has, so it is both the control and the check that adding the mode moved no stored row; and the runner trailed to structure at boxes of `(2, 3, 5, 10, 20, 40)` bars crossed with cushions of `(0, 0.25, 0.5, 1.0)` ATR. The 20- and 40-bar boxes and the 1.0 ATR cushion are there because a first look at 2 to 10 bars and 0 to 0.5 ATR cost least at its loosest setting, and an axis whose best value is its last has been cut short. Every stored axis is kept. Its strata are every dimension, and `--strata ibt-structure` has to be passed, because `--split` alone runs unfiltered. Every name carries a `structure=` token no stored row has -- `docs/findings/m49-structure-trail-preregistration.md`.
- **`ibt-structure-ends`.** §M49's twenty-five variants under their stored names, and the twenty-four arms its ladders left out: boxes of `(1, 2, 3, 5, 10, 20, 40, 80)` bars crossed with cushions of `(0, 0.25, 0.5, 1.0, 1.5, 2.0)` ATR, the boxes one rung past each end of §M49's ladder and the cushions two rungs past its top. Its best rung sat at a different edge at each bar size, so the set runs at all three of §M49's bar sizes. At 15 minutes an 80-bar box spans most of a session; like every box, it reads back across the session open. On the bars §M49 swept, the sweep skips §M49's variants as stored and runs only the new arms, and the paired read sets every rung, old and new, against §M49's control. On any other bars the sweep refuses them rather than mix two archives, and §M49's rows have to be moved aside to run the whole set again. Every stored axis is kept, and its strata are `ibt-structure`'s. Each new arm's name carries a `structure_ends=` token, which neither the stored rows nor §M49's carry -- `docs/findings/m49-structure-trail-result.md` § "What this does not settle".
- **`confluence-sizing`.** Each stored variant runs once per arm over its own axes -- the control, every kept label together, each alone, and the together arm symmetric where the base can shed a step -- so an arm and its control pair cell by cell. InsideBarTrailing's arms are §M45's nine and the new ones, on §M45's grid. The regime and volume cells take the fit's thresholds under names carrying the cut, and the sweep refuses the raw `volume` group, which would carry the fitted cut under the raw name -- `docs/findings/m47-confluence-sizing-preregistration.md`.

### rerun_sweeps.py

Clears the sweep database and re-runs the grids that still matter, stratified.

```bash
uv run tools/rerun_sweeps.py            # drop, then re-run
uv run tools/rerun_sweeps.py --n-jobs 8
```

**This deletes `sweeps`, `combos` and `trades`**, and the drop is not optional. Every row stored before it was computed against a continuous series with different roll dates, at a commission that is not the real one, and before the market-context labels existed, so those rows answer a different question and go rather than being appended to -- `docs/roadmap.md` § "Stored sweeps -- dropped and re-run, stratified".

**One dimension at a time, never crossed**: eleven strata per root -- unfiltered, once per regime, once per session phase -- rather than the 32 cells the product would give. The point is to tell "no edge anywhere" from "edge in one stratum, drowned by the others"; crossing them is what #48's guard refuses. Every stratum runs the same 96-combination grid, which is the dropped grid minus `ambiguity_policy`: that axis is fixed at `1`, what NT8 does, because `0` is a blanket worst case more pessimistic than NT8 and the two were measured 0.009 profit factor apart.

**Each row carries its own `tier2`**, so every filtered stratum is stored `tier-1-only` -- `docs/roadmap.md` § "Decisions taken".

### restamp_tier2.py

Re-stamps stored `reconciled` rows that leave their NinjaScript as `tier-1-only`, by the rule `sweep.row_tier2` applies to a new sweep.

```bash
uv run tools/restamp_tier2.py                    # report, write nothing
uv run tools/restamp_tier2.py --write
uv run tools/restamp_tier2.py results/sweeps.duckdb --write
```

**The `tier2` column is stamped when a sweep is saved, so a change to the rule reaches no stored row on its own.** Named no database, the tool reads `results/sweeps.duckdb` and every campaign database in `results/campaign/`. It rebuilds each `reconciled` row of a reconciled archetype from the row's own columns and stamps it `tier-1-only` where `Archetype.tier2_for` now says so, and the report names the fields each such row leaves its port on. The rule and what it reaches: `docs/roadmap.md` § "Decisions taken".

- **Without `--write` it opens every database read-only and changes nothing.** Run `--write` once no sweep is writing the database.
- **A field the row holds no value for ran at its default**, because the field did not exist when the row was stored — the reading `campaign_crossread.ran_at` already takes. Each row is rebuilt by `campaign_shortlist.rebuild`, as the re-running readers rebuild theirs.
- **It cannot see a field no sweep stores.** `sweep.run_combination` drops an archetype's `not_sweepable` fields, `target_r_multiples` on DeadCatBounce and PullBackAndGo among them, so a variant whose base moved one reads here as its default.
- **It only downgrades, and reads only rows stamped `reconciled`.** A `tier-1-only` row is never promoted, a row stored with no stamp is not read, and the `sweeps` table's own `tier2` stays the archetype's.
- **A row it cannot rebuild keeps its stamp and the tool exits 2**, naming the first error, so a database it could not fully check is not read as one that passed.

### campaign_compare.py

Compares two folders of campaign databases [cell](../README.md#cell) by cell and row for row, and exits 1 when a stored cell changed or is missing from the second.

```bash
uv run tools/campaign_compare.py OLD NEW
uv run tools/campaign_compare.py OLD NEW --strategies InsideBar --out cells.csv
```

**It is the comparison step of [`resweep.md`](resweep.md).** A fill fix moves stored rows, so once the campaigns are re-swept into an empty `results/campaign/`, only a campaign whose rows changed needs its reads and findings redone. OLD is the folder moved aside and NEW the re-run.

- **A cell is the unit the sweep stores and skips**: one archetype's variant, stratum, root, resolution and window. Each is reported `identical`, `changed`, `old only` or `new only`, beside both sides' row counts, the rows each side holds that the other does not, total trades, median profit factor, and whether both ran on the same bars, blank for a one-sided cell. `--out` writes that table.
- **Rows are compared as multisets over every column the stored cell fills**, so neither the order they were stored in nor their `combo_id` matters, and a row stored twice and reproduced once counts once. Equal numbers match whatever their bytes: `-0.0` matches `0.0`, and NaN and null match themselves.
- **A column is compared only where every sweep that stored rows in the cell filled it.** One no stored row fills was added by a later campaign, and the stored rows ran at its default, the reading `campaign_crossread.ran_at` takes. A cell a later sweep extended, as `--extend-stored` does, holds rows from two versions of the code, so a column only the later sweep wrote is left out of that whole cell rather than read as changed in the earlier rows, and a change confined to it there goes unseen. A filled column NEW lacks altogether is named and left out rather than failing every row. `tier2` is not compared either: it is a stamp `restamp_tier2.py` can change, not a measurement.
- **Only a changed or missing cell fails it.** A cell only NEW holds is listed and passes, so the same command works after the re-sweep's later parts have added cells. A folder with no databases, an OLD one holding no rows, a `--strategies` name in neither folder, or a database DuckDB cannot open exits 2, so a mistyped path or a locked file cannot pass or fail as a result.
- **It opens both folders read-only**, which DuckDB refuses while a sweep is writing the file, so compare once the sweep has stopped or against a copy.

## Storing and re-running trade logs

### campaign_shortlist.py

Re-runs a campaign shortlist with its trade logs kept, and stores them beside the summary rows.

```bash
uv run tools/campaign_shortlist.py --strategy InsideBar --root MNQ
uv run tools/campaign_shortlist.py --strategy OpeningRange --held-out
```

The sweep stores summary rows and nothing per trade, and turning `keep_trades` on there is not the fix: every combination's log is not a thing to store, and `keep_trades` changes what `sweep.run_combination` returns and never what it measures. A bootstrap, a permutation test and a time-of-day review each need a per-trade vector, so the logs are made here: rebuild a stored `combos` row, run that configuration again with its log kept, and save it under the `(sweep_id, combo_id)` the summary row already carries. A stored log replaces whatever sits under the same key, so a second run refreshes rather than doubles. `verify` refuses to file a log whose trade count or net P&L disagrees with the row it is filed against.

**`--held-out` logs the pair a gate should read** -- `docs/roadmap.md` §M28.13.

It is also the home of `rebuild`, `shortlist` and `best_row`, which every tool starting from a stored row needs. `rebuild` reads an ElasticBand row's stretch ladder off its variant name, because the ladder is not a stored column, and leaves a row on R targets at the default R ladder; it reads an OpeningRange or SqueezeBreakout row's width ladder off its name the same way, at the default where the name carries none, and refuses a width token it does not know; `tools/campaign_report.py`'s `load_trades` reads back what `store_logs` wrote. The dataset for a block of rows is built from them as a combination grid, so its context is `Grid.required_context`'s union rather than a second copy of it. `swept_series` cuts the archive back to where it stood when a campaign was stored, so `source` names the same window again; the control arm reproducing the stored figures is what says the earlier bars are unchanged too. `exit_on_close_seconds` moves the forced flat off the value every stored row was swept at, which only `tools/campaign_flatten.py` should pass; `flat_by` flattens at an Eastern clock time as well, for `campaign_propaccount.py --flat-by`.

### campaign_swept.py

Re-runs one stored shortlist's held-out logs on the bars it was swept on, and hands them to the caller instead of storing them. It is what `--rerun` does in the reading tools.

```bash
uv run tools/campaign_exits.py --strategy InsideBarTrailing --rerun
uv run tools/campaign_montecarlo.py --strategy InsideBarTrailing --rerun
```

Extending the archive leaves a gate-4 read of an older campaign with no log at all, because `campaign_shortlist.py`'s `verify` refuses to file one that disagrees with its row. Re-running here, over the archive cut back to where it stood when the row was swept, keeps that guard intact. **On the bars a row was swept on, its `trades` and `net_pnl` have to reproduce, and a row that misses them is refused by name** ([#490]), because a re-run at the wrong parameters reads exactly like a real result. **On any other bars the difference is reported rather than required** (per root x resolution and never across resolutions, since one figure spanning two bar sizes would hide a root that reproduced at one of them and not the other): a decomposition or a bootstrap of one book does not rest on reproducing a figure measured months ago, while which bars it ran on is part of the reading either way -- `docs/findings/m41-flatten-timing.md` § "The stored rows no longer reproduce".

**A size ladder or a book re-runs rows away from their stored figures**, so `refuse_unreproduced` checks them once at the size they were swept at and the rungs themselves pass `require_stored=False`. That adds one re-run per ladder.

**Cutting back recovers one root and not the other**, so it is attempted rather than assumed, and `SWEPT_BARS` says per cell which window actually ran. An archive that only grew at the end is recovered by cutting it back; one that gained history earlier moves the 60/40 split and cannot be.

### campaign_annotate.py

Annotates a shortlist's stored trade logs and persists the annotation, so filtering trades is a query.

```bash
uv run tools/campaign_shortlist.py --strategy OpeningRange --root MNQ
uv run tools/campaign_annotate.py  --strategy OpeningRange --root MNQ
```

`tools/campaign_review.py` annotates the same logs and discards the annotation. This stores it, keyed by `(sweep_id, combo_id, trade_id)`, and builds `nqbt.results.TRADE_VIEW` over the three tables -- after which "which trades were profitable, taken in an uptrend, by a configuration on a 20-period EMA" is one `SELECT`.

**Parameters come along as a filter and never as a ranking.** Two combinations differing in one axis share most of their entries, so grouping the view's rows by a parameter counts the same trade many times and would make `nqbt.guard`'s null far too tight; `tools/campaign_report.py`'s `axis_influence` is where that comparison belongs. A row that cannot honestly be joined to its bars is skipped, and that is not hypothetical -- see `nqbt.annotate.annotate_trades`' price check.

Every cut a configuration ran at is read off its stored row by name (`LabelThresholds`' fields and `ContextFilterParams`' threshold parameters are the same words). **A stored threshold is the configuration's cut, not a chosen one**: where its filter was inert the pair is the default nobody picked, and a raw pair is a different share of bars at every form and resolution -- `docs/roadmap.md` §M27.8. That is why `nqbt.results.save_annotation` stamps the pair onto every row it writes.

## Reading a campaign

### campaign_report.py

Reads the campaign databases and says which archetype is worth improving.

```bash
uv run tools/campaign_report.py
uv run tools/campaign_report.py --window selection holdout
```

**It reports distributions, not winners.** The best profit factor in a 300,000-row sweep is a statement about the size of the sweep; the median and the profitable share are statements about the strategy -- `docs/findings/m26-elastic-band.md` § "Selecting on one contract is worse than not selecting".

**Every stored stratum is read, one dimension at a time.** §M27 reported one pooled row per stratum, which is how session phase and relative volume went into the campaign and no finding about either came out -- `docs/roadmap.md` §M27.7 and §M27.8. A cell is only comparable within a resolution, so the dimension tables are cut by it rather than pooled over it. **Every table carries `session_close_share` and `ambiguous_share`**, because a result is read wrong without them: the final session phase holds the forced flat, so a stratification by the clock always shows it as anomalous -- `docs/roadmap.md` §M10.4 -- and `ambiguous_share` is the same obligation at a coarse resolution.

**Pooled over variants deliberately, which is why there is no `--variant`.** The dilution §M28.9 measured is a selection effect and this tool selects nothing; a variant is read on its own in the `by variant` table -- `docs/roadmap.md` §M28.9.

**The one table that ranks carries what its exits were worth**, wherever `tools/campaign_shortlist.py` has stored the log: legs, net P&L and median bars held per exit reason. A share says how often a leg left by one route and never what that route was worth, and on the opening range the two point opposite ways -- `docs/roadmap.md` §M28.9, "The bracket is a net cost, which `session_close_share` cannot say". The decomposition uses `stats.leg_summary` and defines no statistic of its own; an exit reason the log never took is absent rather than zero.

Notes on its helpers, which other tools import:

- **`ratio_to_drawdown`** (net-to-drawdown) is undefined rather than infinite at no drawdown, because an unbounded statistic wins a ranking it was never measured on -- the defect `docs/findings/m27-registry-campaign.md` § "Reading the per-contract tally" records against profit factor.
- **Rank with `rank`, never `DataFrame.nlargest` directly.** `nlargest` pads its result with undefined rows rather than returning fewer, which would hand the null test configurations whose ranking statistic was never measured; `tests/test_campaign_report.py` pins it.
- **Derived statistics are kept apart from `stats.Summary`'s fields**, and **run tags are kept apart from parameters**, so `parameter_columns` never calls a derived statistic or a tag an axis. The two cost fields are tags because they vary with the root and nothing else; reported as axes they would report the root twice.
- **`narrowing`** appends window, variant and resolution clauses to the query, so a database many campaigns deep is read for the rows asked about. A name holding a quote is refused rather than escaped; no stored variant carries one.
- **`load_trades` returns empty rather than raising** when no log is stored, and `stored_logs` serves a stored log and a re-run one through the same mapping, so a caller can name every row without a log instead of stopping at the first.

### campaign_holdout.py

Tests whether a shortlist chosen on the selection window survives the held-out one.

```bash
uv run tools/campaign_sweep.py --split --n-jobs 8
uv run tools/campaign_holdout.py
```

The question is the one that decides whether an archetype is worth more work: **does picking the best 20 on the first 60% of the series beat not picking at all on the last 40%?** On this project's own data it has come out *below* the median of every configuration -- `docs/findings/m26-elastic-band.md` § "Selecting on one contract is worse than not selecting".

**One row per root and stratum.** A stratum is its own held-out test, never pooled with the others: pooling lets the selection window pick the stratum as well as the parameters, and the twenty largest profit factors then come from whichever stratum has the fattest tail -- `docs/roadmap.md` §M27.4. Variant is not a group key, and the same argument applies to it, so a database holding more than one needs `--variant` -- `docs/roadmap.md` §M27.3. **`--variant` takes several names**, which then rank as one pool: an arm spanning several stored variants, as §M58's latch lengths span §M19.3's four, is ranked the way §M19.3 ranked those four, and `campaign_null.py`'s `--variant` takes several the same way. A stratum the split never ran simply has no row.

The windows are joined on `root, resolution, variant, stratum, combo_id`. `combo_id` is the position in a deterministic product and both windows run the same grids in the same order, so equal ids are equal parameters; the paired columns are checked rather than trusted. `held_out` returns rows shaped like `campaign_report.load`'s, so a tool reading stored logs can use it wherever it would use `campaign_shortlist.shortlist`. In `verdict`, a row the ranking statistic is undefined on is not shortlistable and is dropped, so `shortlisted` can come back below the target count and is reported rather than assumed.

### campaign_paired.py

Compares one variant against its control cell by cell, rather than distribution to distribution.

```bash
uv run tools/campaign_paired.py --strategy EmaCrossover --control "stop=atr trail=off" --treatment "stop=atr trail=on"
```

`campaign_report.py` compares distributions and `campaign_holdout.py` compares shortlists. Neither answers what an A/B variant asks -- **does switching this one rule on help, holding everything else at the same value?** -- and both are biased when the arms are different sizes: the treatment's extra axes make its shortlist a best-of-more.

So this pairs instead. Every parameter the two arms agree about becomes part of the key, the treatment's own axes are collapsed to their **median** within each cell, and the report is the distribution of within-cell differences. The median is deliberate: the treatment's best in each cell is selection, reported beside the median only so the gap can be seen -- `docs/roadmap.md` § "The build spec's three loose ends, measured". **A cell needs both arms viable**: `load` drops rows under `MIN_TRADES`, so a rule that thins the sample loses cells rather than scoring badly in them, and the pair count is part of the reading.

- **What counts as the rule under test.** A column is under test only if one arm holds it constant while the other varies it, or if the two value sets are disjoint (a toggle). Set equality is *not* the test: `load` can drop a shared axis's value in one arm alone, and reading that as a difference would silently stop keying on the axis and collapse cells that are not the same cell.
- **Cells and rows.** A cell is root, resolution and stratum plus the shared parameters, within one window the caller names. A reported row pools over the stratum, because a variant set run unfiltered has only one. `cell_keys` widens the cell for a caller whose arms span several base variants (`campaign_hold.py`), since `variant` is a tag rather than a parameter.
- **The sign test** is an exact two-sided binomial against a fair coin, written out because it is four lines; a zero difference counts as not improved, the conservative direction. The division stays in integers until the last step, because `2.0 ** total` overflows above 1,023 pairs ([#292]).

### campaign_crossread.py

Reads every stored stratum against the same combination run unfiltered.

```bash
uv run tools/campaign_crossread.py
uv run tools/campaign_crossread.py --dimension phase --min-score 8
uv run tools/campaign_crossread.py --campaign-only --min-score 8
```

`campaign_holdout.py` asks whether a *shortlist* survives, which measures selection as much as the strategy. This asks **does pinning one context filter on beat leaving it off, for the same parameters?** Every filtered row has an unfiltered twin at identical parameters, root, resolution and variant, so the comparison is paired and free of the shortlist-size bias -- `docs/roadmap.md` § "The build spec's three loose ends, measured".

Each pair is scored in **both** windows independently and the cells are counted, never pooled -- `docs/roadmap.md` §M28.14. A cell is one root x resolution; the score is the cells the filter won in both windows minus the cells it lost in both, and a cell that wins one window and loses the other counts for neither. **A score is a consistency check and not a p-value**: the cells are two roots tracking one index at five overlapping bar sizes, nowhere near independent. `tools/campaign_null.py` is what carries evidence.

- **Parameter defaults are read off the archetype.** A sweep predating a parameter leaves its column null, and null is not the value it ran at, so every pair between a row stored before the column and one after would be dropped silently -- `docs/findings/m30-volume-regime-recut.md` is where this cost a campaign.
- **Only variants every plain filtered stratum holds are compared.** A stratum run by a later campaign carries that campaign's variants (OpeningRange's `regime=CONSOLIDATING` holds the fade and rejection arms), so reading it against a breakout-only stratum would report the entry mechanism under the regime's name. Re-cuts are left out of that intersection, not out of the pairing, because each was run over its own variants and would empty the set: a cell carrying its cut after an `@`, or one in a dimension no every-dimension group writes, such as `slot=0930`; a caller whose every filtered stratum is a re-cut states the variants outright.
- **`--campaign-only` pools each archetype's own campaign variants instead.** A later set run in every stratum, such as §M49's structure trail, passes the intersection above and would be scored under the campaign's stratum names. Pooling the campaign's variants is what the intersection gave before such sets were stored, so a family named on the re-swept rows means what it meant -- `docs/findings/m54-family-wise-null-preregistration.md`.

### campaign_crossroot.py

Runs one root's shortlist on another root, to see whether a configuration travels.

```bash
uv run tools/campaign_crossroot.py --top 200 --min-trades 500
```

Every other tool asks whether a configuration survives a different *window* of the same instrument; this asks whether it survives a different *instrument*, a stronger test of the same kind. **Roots are paired by size class** -- NQ to ES and GC, MNQ to MES and MGC -- so the round-turn commission is the same on both sides and only the market changes. The target root's commission is set explicitly rather than inherited from the stored row.

**The ranking floor is the point of the tool.** Ranked on profit factor at the campaign's `MIN_TRADES` of 30, the top of every archetype is small-sample noise -- the median top-200 row holds 43 trades and two thirds hold under 50, and the median profit factor falls from 3.77 to 1.44 as the floor rises to 500. `--min-trades` defaults high for that reason, and an infinite profit factor is dropped rather than ranked first. A variant swept into a stratum is excluded too, since it contaminates a later top-N -- `docs/roadmap.md` § "Standing traps".

**A shortlist also has to be readable.** A row whose fill assumption decided most of its legs is an artefact of `ambiguity_policy` and outranks everything real: OpeningRange's `entry=rejection` rows reach a stored profit factor of 3,955 on 613 trades with one loser, an `ambiguous_share` of 0.89 and trades held under one bar, and 0 of 20 keep a profit factor above 1.00 under the other policy. Rows above `disambiguate.MIN_AMBIGUOUS_SHARE` are dropped before ranking -- `docs/findings/m28-7-rejection-swept.md`. Nothing here is a gate, and no ranking of the output is printed.

### campaign_labels.py

Compares the raw context labels against the fitted ones over the same bars.

```bash
uv run tools/campaign_labels.py --dimension regime
uv run tools/campaign_labels.py --dimension volume --resolutions 5
uv run tools/campaign_labels.py --dimension windows --volume-rolling-bars 10 90
```

A stratum is named for a state and cut by a threshold pair, so a result quoted under a label is a result about a cut. This measures how much of a label survives being re-cut: the share of bars each raw state keeps, and where the rest go. **No sweep and no database**: both cuts are computed here over the spliced series, so this says what two stratifications label differently and nothing about what either earns -- `docs/findings/m30-volume-regime-recut.md` reads it against the paired scores. The fit is taken on the selection window alone, exactly as `campaign_sweep.py` takes it.

### campaign_hold.py

Reads the maximum-hold-time ladder: what each cap is worth against the uncapped arm.

```bash
uv run tools/campaign_hold.py --strategy InsideBar --window holdout
```

`campaign_sweep.py --variants hold` runs every archetype's stored grid once per rung, the uncapped `hold=0` arm included, so two rows differ by the cap alone. This pairs each capped arm against that control cell by cell, with `campaign_paired.py`'s machinery. **Never pooled across resolutions**: the cap is a bar count, so every row is one root x resolution with the minutes each rung means printed beside it. **A rung that cannot bind must read as its control**, which is what `bound` measures -- the share of paired cells whose average hold actually moved; a low `bound` with a p-value near 1 is an arm that never fired, not a cap that did nothing. The stratum stays in the pairing key once the ladder has been run inside one, since a pair only forms within a stratum -- `docs/roadmap.md` §M31.1.

### campaign_early_exit.py

Reads the conditional early exit: what each arm is worth against the control with every rule off.

```bash
uv run tools/campaign_early_exit.py --strategy InsideBar --window holdout
uv run tools/campaign_early_exit.py --strategy InsideBarTrailing --stratum phase=MIDDAY --picks
uv run tools/campaign_early_exit.py --strategy InsideBar --reproduce
uv run tools/campaign_early_exit.py --set early-exit-2 --strategy InsideBar --picks
uv run tools/campaign_early_exit.py --set early-exit-3 --strategy InsideBar --reproduce
uv run tools/campaign_early_exit.py --set squeeze-latch --strategy SqueezeBreakout --window selection
```

**`--set` picks the arms: `early-exit`, §M48's and the default, `early-exit-2`, §M50's, `early-exit-3`, §M52's, or `squeeze-latch`, §M58's latch lengths against the unlatched squeeze**, each read against its own control under its own name token, so no two sets pair across each other. `campaign_sweep.py --variants early-exit` runs every archetype's stored grid once per arm, `exit=off` included, so the pairing is `campaign_hold.py`'s: keyed on the base variant, with the same `bound`, and never pooled across resolutions, because the not-working exit is a bar count. **One stratum at a time, unfiltered by default**, since the midday cells were swept beside the unfiltered ones and a row pooling them would mix two strategies. **Beside each arm are the columns the pre-registration reads**, each paired configuration by configuration and then the median taken: trades and commission as the arm's ratio to the control, win rate, average bars held and `session_close_share` as its difference. A ratio of the two arms' medians was the first form, and it can read 1.0 while most pairs lost trades. **`--picks` is §M48's pre-registered verdict**: on each root and bar size the selection window picks the bound arm with the highest median delta, and the pick pays where its held-out delta is positive with the sign test at p < 0.05; a bar size clears where it pays on every root. A root and bar size with no bound arm stays in the table with no pick, so an untested cell is counted rather than dropped. **`--reproduce` is the check that comes first**: every control row joined to its stored campaign twin on the costs and on every parameter the stored rows carry, counting the rows and the statistics that differ. A parameter the stored rows only hold as null was added after they were swept and is left out of the join, as is every parameter in the families an arm sets, which a stored row may hold as null or at its default depending on when it was swept; a side holding two rows under one key is refused, because a control row would have two twins, and so is a stratum holding no control row, where every count would read zero. The two reads are exclusive, and neither takes `--window` -- `docs/findings/m48-early-exit-result.md`.

## Testing a shortlist

### campaign_null.py

Places a shortlist's configurations against a [matched random entry](../README.md#matched-null).

```bash
uv run tools/campaign_null.py --strategy ElasticBand --root MNQ
uv run tools/campaign_null.py --strategy InsideBar --variant narrow --top 12
uv run tools/campaign_null.py --strategy OpeningRange --root MNQ NQ --stratum volume=THIN regime=DIRECTIONAL --draw levels --out <table>
uv run tools/campaign_null.py --family-of <table> <table>
```

A sweep can say which configuration has the highest profit factor, not whether the **entry** earned it, because a bracket that suits the bars flatters a random entry just as much. The matched null holds the signal count and the time-of-session distribution fixed and randomises the day -- `docs/roadmap.md` §M7a and § "The method that does answer the question". The parameter set is rebuilt from the stored `combos` row, so what is tested is exactly what the sweep ranked. `--top` measures that many and reports **three rankings side by side** -- the observed statistic, the excess over each configuration's own null, and net-to-drawdown -- and where they part, the excess is the one to believe -- `docs/roadmap.md` §M27.3. `profit_factor` and `expectancy` are the verdict; `win_rate` is reported because a mean-reversion entry can beat the null on payoff while losing on frequency -- `docs/roadmap.md` §M26.

**Not every archetype has a matched null, and one that does not exits 2 rather than 0.** An entry whose trigger is a *level* fires on every bar the level exists, which leaves the draw nothing to randomise -- `docs/roadmap.md` §M28.1. That is a gate that could not run, not one that passed, so it gets its own status the way `formatting.cli`'s does. Over a shortlist the status is reached only when every row was refused; a row refused alongside rows that ran is reported as a refusal with no verdict.

**`--draw levels` is the second arm, and the one such an entry can use.** It permutes which session's range is traded instead of which day each signal lands on, so the signal itself is held fixed -- `docs/roadmap.md` §M28.2. **`--draw kinds` is the third**, and holds the signal fixed too: each session keeps its own range width and the price its window closed at, and the bracket is placed at random around that price, a whole number of ticks, so its levels are no longer where the market turned -- `docs/findings/m60-level-kind-null-preregistration.md` § "The draw". The arms ask different questions, so every measured row carries the `draw` it came from.

**FailedBreak takes all three draws.** `bars` is the entry, with each drawn bar carrying a real signal's stop and targets, and `levels` and `kinds` re-run the whole rule against a level moved at random, which is the test of what the setup actually claims -- `docs/findings/m66-failed-break-spec.md` § "Gate 3 needs more than the bar draw".

**Several roots and strata run as one stated family**, printed before the first cell. A p-value is only readable against how many tests it was one of, and a cell chosen after a consistency score has been looked at is the multiple-comparisons load -- `docs/roadmap.md` §M28.16. A family row is a range rather than a mean, because ten configurations of one cell are ten overlapping runs over the same bars.

**Every test also gets a family-wise p**, which is the one to read when the cell was chosen by looking. Each test's profit-factor excess over its null median is divided by the null's robust spread, and the family-wise p is how often the best test of a draw reached it, over every test the run measured; each draw lines up across tests because each test seeds draw *j* the same way. It needs no more draws than the per-test p, where a Bonferroni correction over §M28.16's family needed more than 400 could give. `--out` saves a run's table with its draws, and `--family-of` reads several saved tables as one family, which is how a family crossing archetypes is read; a test is its stored row, and one appearing twice, tables ranked or tested on different windows, one archetype measured under two draws, or rows drawn a different number of times, are refused; a test whose null has no spread is named and left out. `--campaign-only` ranks each cell from the archetype's own campaign variants, not from a later set stored under the same stratum name -- `docs/findings/m54-family-wise-null-preregistration.md`.

**A re-run that is not on the stored row's bars is refused**, before the simulations rather than after, since an extended archive moves the split under every row at once. Each configuration is checked against what the **test window** stored for it -- the bars its sweep ran on, then its trade count and net P&L -- using `campaign_shortlist.py`'s `verify`, so the two tools agree on what reproducing means. A configuration the test window never swept is said out loud rather than taken for agreement. Every measured column is the test window's, including net-to-drawdown. The stored rows are read with their own query rather than `campaign_report.load`, for two reasons: that loader drops rows below `MIN_TRADES`, which a held-out row routinely is -- `docs/findings/m36-ema-pullback-volume-recut.md` § "Gate 3 -- 1 of 120, and it is in the wrong direction" -- and the bar range is neither a parameter nor a statistic, so `campaign_holdout.py`'s `paired` would call it a disagreement. Duplicate keys are refused rather than picked between.

### campaign_contracts.py

Runs one configuration per contract, each against its own matched null.

```bash
uv run tools/campaign_contracts.py --strategy InsideBar
```

**Read the consistency across contracts, not the individual p-values**: with nineteen contracts and two roots, one cell clearing 0.05 is the expected output of that many comparisons, while every contract agreeing on the sign is not -- `docs/roadmap.md` §M26. Per contract rather than spliced, because ATR and the moving averages both step at a roll seam and a spliced series hides whether an edge is two good quarters wide. The tally is a sign count on `expectancy`, which is bounded where a profit factor is not -- `docs/findings/m27-registry-campaign.md` § "Reading the per-contract tally".

### campaign_montecarlo.py

Resamples a shortlist's trade sequences, to size the luck in their equity paths.

```bash
uv run tools/campaign_shortlist.py --strategy InsideBar
uv run tools/campaign_montecarlo.py --strategy InsideBar
```

`nqbt.montecarlo.permutation_test` reorders the same trades, which moves only the path statistics and answers *was this drawdown the ordering's doing*; `bootstrap` resamples with replacement, which moves the values too and answers *how wide is the uncertainty around this figure*. An 87% win rate against a 5:1 loss size is exactly the shape a bootstrap exists to size -- `docs/roadmap.md` §M27.6.

**This is not the matched null and does not replace it.** Both tests take the entries as given, so neither can tell "worse than random" from "no better than random"; that is `campaign_null.py`'s question, and a figure quoted from here without it is half an argument. `nqbt/randomentry.py` drawing 200 samples per comparison makes it look like the same machinery; it is not -- it replaces the entry and holds the ordering. `--held-out` sizes the figure a gate actually reads.

### campaign_walkforward.py

Walks a shortlist forward through several folds rather than one hand-cut split.

```bash
uv run tools/campaign_walkforward.py --strategy InsideBar
```

§M27's held-out gate is a single time cut at 60%, so it tests one regime transition. `nqbt.walkforward.walk_forward` re-selects on each training window and measures the winner on the window that follows, which asks whether **picking** survives rather than whether one choice did -- `docs/roadmap.md` §M27.6.

**The shortlist is the candidate pool, not the whole grid**: putting 760,960 combinations through several folds is unaffordable. The cost is that the pool was chosen on stored rows, so a fold result is only clean to the extent the pool did not see the folds -- rank on `--window selection`, or widen `--top` until the pool stops being a selection, before reading one as a verdict. **The shortlist is re-run on its swept bars first, and a row that misses what it stored stops the run before any fold** -- `campaign_swept.py`. **One walk-forward per resolution**, because candidates at different bar sizes are different frames and cannot be selected between. Every fold is prepared independently, so the warm-up prefix is the longest lookback the shortlist's context declares; **relative volume is the gap**, since its baseline is counted in sessions rather than bars, so raise `--warmup-bars` by hand for a volume-stratified shortlist. The noise area's width is counted in sessions too and is counted, as whole sessions of bars.

### campaign_exits.py

Re-summarises a shortlist with one exit reason's legs removed, and says what survives.

```bash
uv run tools/campaign_shortlist.py --strategy OpeningRange --held-out
uv run tools/campaign_exits.py --strategy OpeningRange
```

`campaign_report.py`'s ranked table says what each exit reason was worth, but not what is left without one: net P&L is additive and profit factor and drawdown are not, so "the flatten earned +57,256 against a bracket of −32,458" leaves unasked whether the rest of the book stands up. This drops one reason's legs and runs `nqbt.stats.summarise` over what remains -- `docs/roadmap.md` §M28.12 and §M28.15. Each half reports trades, profit factor, net P&L and drawdown; trades because a residual book below the trade floor is not a result at all. Both the residual profit factor and its net-to-drawdown have to clear 1.0, the thresholds `campaign_holdout.py` uses for the whole book.

**It is a decomposition and not a counterfactual.** A leg the clock closed is a leg the stop did not take, so nothing here supports "remove this half and keep the other"; what it supports is whether a configuration's result rests on one exit reason. **Every figure is `summarise`'s**, over subsets, so the whole-log column reproduces the stored row exactly and `verify` refuses a stored log where it does not. A re-run log (`--rerun`) is not held to that, because the archive can have moved under the row.

### campaign_ambiguity.py

Re-runs a shortlist under both ambiguity policies and reports the spread.

```bash
uv run tools/campaign_ambiguity.py --strategy OpeningRange --root MNQ
uv run tools/campaign_ambiguity.py --strategy OpeningRange --window holdout
uv run tools/campaign_ambiguity.py --strategy EmaPullback --window holdout --fill-bars
```

Nothing in a profit-factor ranking stops it picking a configuration whose profit factor is an artefact of `ambiguity_policy`: where an archetype resolves many bars by assumption, that is where the largest profit factors are -- `docs/roadmap.md` §M28.2. `ambiguous_share` counts how often the assumption was invoked, not how much the answer depends on it, so this re-runs each row under the second arm too and reports the **spread** between the two profit factors, the band the bar data cannot narrow -- `docs/roadmap.md` §M28.3.

**The ranking policy stays what every stored row was measured under, and nothing here re-orders a shortlist or drops a row.** The policy is forced rather than read from the row, so a configuration carrying anything else fails `verify` instead of reporting a spread between two arms neither of which is NT8's. The second arm is deliberately more pessimistic than NT8, so selecting on it would select against a fill rule the prime directive rejects -- `docs/roadmap.md` § "Eleven strata per root, one dimension at a time". It is attribution, not selection.

Where the spread is wide enough to matter, a **third step settles it**: `nqbt.disambiguate` reads the minute bars inside each ambiguous bar and says which level price reached first, and the shortlist is re-summarised with every settled bar corrected. It runs only above `disambiguate.MIN_AMBIGUOUS_SHARE`, since below it the assumption cannot have decided the verdict, and it never touches the simulation -- `docs/roadmap.md` §M28.4. A third arm, every ambiguous bar resolved for the trade, exists only so a bar settled as target-first has an outcome to be taken from; it is never reported on its own -- `nqbt.disambiguate.ARM_FOR`. Each row re-runs on the bars its own `window` names, so the first arm reproduces the stored figure exactly.

The check that a stop has not moved compares fills within `disambiguate.PRICE_TOLERANCE`, a fixed gap far below a tick, for the same reason as `reconcile_nt8.py` below: a tolerance that scaled with the price let a stop one tick from where it opened read as unmoved above 25,000. A stop the bar opened past fills at that open, so a fill there counts as the unmoved stop's too (`docs/nt8-fidelity.md`, "A stop fills at the open when the bar gaps through it"). A moved stop passes only where the bar opened at or past both levels, or exactly on the old one. The position was live at that open, so the walk reaches both levels in the bar's first minute and the verdict is the same. A market or limit entry whose own bar opened past its stop was live at that open too, so its walk takes the whole bar; a stop entry fills later, and its walk starts at the fill.

**`--fill-bars` reads a stop entry's own bar against the minute bars inside it.** The simulation walks that bar along NinjaTrader's path, open, nearer extreme, other extreme, close, so a stop entry filling on the way to one extreme does not see the other if the path puts it first -- `docs/nt8-fidelity.md`, "A stop on its entry bar is read along the bar's path". That is NinjaTrader's model of a bar rather than a record of one, and a result can rest on it: OpeningRange's fade at its tightest stop does. For every shortlisted row whose entries are stop orders (`nqbt.disambiguate.enters_on_stop`), each leg is walked through the minute bars from the minute its trigger traded and scored against how the path read it: stopped on that bar, at its target, or held through it. A level reached inside the fill minute cannot be ordered against the fill, so it is counted rather than scored, as on an ambiguous bar. Every leg is walked from the fill, as a market takes it, rather than by the path's rule for earlier legs, so on a multi-leg bracket an earlier leg can part from the path by construction.

**It reports a disagreement and what rests on it, not a corrected result.** `path_spared` counts legs the path kept open or took to their target that the minute bars stop on that bar, and `spared_share` is how much of the row's net those legs made; `path_stopped` counts the reverse. A leg the path stopped has no arm to take the other outcome from, unlike an ambiguous bar, so nothing is re-summarised. It runs on every stop-entry row whatever its `ambiguous_share`, because a leg the path spared reached only its stop's side and is never flagged ambiguous.

### campaign_review.py

Reads a shortlist's realised trades by the clock, and guards what that turns up.

```bash
uv run tools/campaign_shortlist.py --strategy InsideBar --window holdout
uv run tools/campaign_review.py --strategy InsideBar --window holdout
```

Filtering entries to a phase and re-running the grid answers *does this strategy work if it only trades then*. The other question -- *when did these trades actually happen, and what was true when they did* -- is `nqbt.review`'s, and needs the per-trade logs the sweep discards -- `docs/roadmap.md` §M27.7. Two things come out of one annotation:

- `nqbt.review.time_of_day` in session order, with **both forms of volume beside it**: relative volume says whether an hour was unusually busy and absolute volume whether there was anything there to trade -- `docs/roadmap.md` §M27.8. `session_close_share` is in the same table, because the forced flat makes a poor late-session result the clock's until that column says otherwise.
- `nqbt.guard.guard` over the clock and the three volume labels together. A stratum picked by reading a table is the multiple-comparisons machine one level up, and `nqbt.guard.FAMILY_COLUMN` answers it. The family is named rather than taken from `nqbt.review.stratifiable`, which would add every moving-average gate and dilute the null with conditions nobody asked about.

**A simulated log lands inside its bar plus the run's slippage**, and that is the tolerance every fill is checked at, with no flag to widen it. A configuration whose log does not is named and skipped. Either its bars are back-adjusted, or its log was stored before [#452] changed where a passed target fills or before [#455] moved a limit entry's stop its bar opened past to that open, and a re-run replaces it -- `docs/nt8-fidelity.md`, "A limit order the market has passed fills at the nearest price the bar traded", and "A stop fills at the open when the bar gaps through it".

### campaign_confluence.py

Counts each EmaCrossover trade's confluence from five conditions the archetype does not read, against a matched random entry.

```bash
uv run tools/campaign_confluence.py
uv run tools/campaign_confluence.py --roots MNQ --windows full --iterations 20 --out mnq.parquet
```

EmaCrossover runs at its defaults with each root's real costs, and every trade is counted over the VWAP side, the signal bar's body, a new high or low, the Bollinger midline side and a break of the cash opening range, each for the trade's own side. **Every condition is read at the signal bar, never the fill bar**, whose close is in the future when the order goes in -- `docs/findings/m59-confluence-not-read-preregistration.md` § "Read at the signal bar". Each window prints the share of trades each condition held on, then the trades, win rate and profit factor at each count from 0 to 5, for both sides together and each alone, beside the matched null's median and spread at the same count and the excess over its median. **The null is `randomentry`'s draw over bars at its seeds**, each draw's trades counted the same way, so `--seed` reproduces it. A count no trade reached has no rate rather than the zero summary's. **Every draw that traded at a count places it, one with no losing trade there included**, because dropping those would pull a sparse count's null down and its excess up; the percentiles are therefore draws rather than interpolations, each taken on the outside of its rank. `--out` writes the count tables, and the share tables beside them under the same name with `-shares` before the suffix. The band and the range are ElasticBand's and OpeningRange's defaults, so neither is a new setting; `--windows` takes the campaign's own 60/40 cut, each window warmed on its own bars as `campaign_sweep.py --split` warms them.

### campaign_flatten.py

Re-runs a candidate at several `ExitOnSessionCloseSeconds` and says what the timing is worth.

```bash
uv run tools/campaign_flatten.py --strategy InsideBarTrailing --root MNQ NQ --stratum phase=MIDDAY --variant trailing --resolution 1 2 5 10 15
```

In a backtest the property is inert -- NinjaTrader flattens on the session's last bar whatever the script sets, which is why `nqbt.sessions.EXIT_ON_CLOSE_SECONDS` is one default rather than a per-archetype field -- `docs/nt8-fidelity.md` §M22. **Live it is not inert**, so for a strategy whose P&L is carried by session-close legs the value the C# ships decides trades Strategy Analyzer can never show moving. The simulator takes the cutoff, so the same configurations run at the backtested value and the live one over the same bars.

The cutoffs are 30, 180, 300 and 900 seconds, control first. `30` is what every stored row was swept at and what both stop-market ports set; `180` is what `InsideBar.cs` and `InsideBarTrailing.cs` set, so it is what a live account does; `300` is a whole 5-minute bar, there because 180 cannot be expressed on a 5-minute series and the truth sits between those two rungs; `900` binds at every campaign resolution up to 15 minutes (at 30 it marks only the last bar, as the control does), which separates "the live cutoff is too small to see" from "this book does not care when it is flattened".

**The pairing is exact**: each rung re-runs the same configurations on the same bars, and `moved` says whether a rung fired at all (a cutoff shorter than the last bar reproduces the control, which above 2-minute bars is most of the ladder). **The control rung is reconciled against the stored row and the agreement is reported rather than required**: the ladder is a within-run comparison, but the levels are this run's rather than the registry's once that figure has moved, and `reconcile` says so. What it returned: `docs/findings/m41-flatten-timing.md`.

### campaign_sizing.py

Fits the cuts a confluence size runs at, on every archetype, and reads it against its own sizes shuffled.

```bash
uv run tools/campaign_sizing.py fit --strategy ElasticBand --resolutions 2 5 10 15
uv run tools/campaign_sweep.py --strategies ElasticBand --variants confluence-sizing --split --strata confluence-sizing --resolutions 2 5 10 15
uv run tools/campaign_sizing.py null --strategy ElasticBand --root MNQ --resolution 5 --variant "target=0.0s size=confluence"
```

**Everything `fit` measures comes from the selection window**, so the held-out window reads cuts it had no part in. Each cut is taken per root, resolution and stored variant, at the variant's base configuration over its unfiltered signal, pooled over the sides the variant sweeps (a variant sweeping `direction` trades both sides of one signal, and a share read on one side alone would be the other's complement), and written before any sizing arm runs: the file is the pre-registration of every threshold the arms read -- `docs/findings/m47-confluence-sizing-preregistration.md`. **A cut already in the file is kept**, so the arms stored against it keep the cut they ran at; one stored before the fit read its symmetric labels gains them at its own thresholds, and nothing else in it moves. InsideBarTrailing is the default strategy, and there the null reads §M45's confluence arm unless `--variant` names another -- `docs/findings/m45-ibt-sizing-preregistration.md`. The regime and volume labels are cut at the 20% and 80% quantiles, the campaign's own regime pair and one of its volume tails, so a sizing label and a stratum mean the same thing -- `docs/roadmap.md` §M27.5 and §M27.8. A label favouring more than 90% (or fewer than 10%) of the fitted signals is dropped from the add-only count: near-constant at the signal, it adds the same contract to almost every trade and sorts nothing, as `above_ema_21` did for EmaCrossover -- `docs/findings/confluence-count-per-trade.md`. The symmetric arm keeps a label unless one step it moves the count by covers more than 90% of the same signals: up where it favours, down where it opposes, none where it does neither. The share of trades whose signal bar was early is counted over trades taken rather than signals, because a setup arriving while a position is open is never traded.

**A row that misses what it stored on the bars it was swept on is refused before its bar size draws**, and on any other bars the null runs and `swept_bars` says so.

**The shuffled-size null is the control a confluence size needs**, and a matched random entry is not: the entries are the rule's own and only which size each signal took is permuted, so it measures whether the count put the larger sizes on the better trades. On InsideBarTrailing a size moves the trades, so each shuffle is re-simulated across the signals. Everywhere else it moves only the dollars -- `docs/findings/m46-registry-size-ladder.md` -- so each shuffle permutes the sizes across the trades actually taken and recomputes their money exactly, and both halves of that premise are checked on every configuration before a shuffle is drawn.

**The same shuffles go through the prop accounts** with `campaign_gates.py --reads prop-null`, which asks whether a size passes more accounts than its own sizes put on at random rather than whether it raises profit factor. Each configuration's shuffles are drawn at the seed the profit-factor null uses, so both reads see the same draws, and every draw is kept, the configuration's own as draw −1. On InsideBarTrailing what is matched is the sizes shuffled across the signals, not the contracts traded: a re-run takes slightly different trades, so a shuffle's contracts per trade differ a little from the configuration's, and both are kept. `prop_null_by_configuration` places each configuration's pass rate and net on each account against its own shuffles; `prop_null_pooled` pools a shortlist draw by draw as §M47.1's account table read one, passes and attempts summed and net the median -- `docs/findings/m47-1-confluence-sizing-5.md` § "InsideBarTrailing's midday cell through the accounts".

### geometry_contribution.py

Splits each bracket geometry's result into what the geometry does and what the entry adds.

```bash
uv run tools/geometry_contribution.py out.csv
```

A sweep says which stop/target combination has the highest profit factor, not whether it *earned* it: a bracket that suits the bars flatters a random entry just as much, and on the elastic band observed profit factor correlates +0.71 with the matched null's across geometries. Ranking geometries on profit factor therefore ranks mostly the bars. This holds the entry fixed, varies only the exit geometry, and reports both terms: `null_median`, what the geometry yields with no entry edge, and `observed - null`, what the entry adds. The two can rank geometries in **opposite** orders, and where they disagree the excess is the one to believe -- `docs/findings/m26-elastic-band.md` § "The method that does answer the question".

Three of the four schemes are §M26's; `D-band` is the stop on the channel the entry was measured against. Its depth past `entry_std` sets the reward-to-risk directly -- its R is `entry_std / (entry_std + depth)` wherever the target is the basis -- rather than through two different volatility measures -- `docs/roadmap.md` §M26.8. The tool is archetype-agnostic in shape: rewrite `geometries` for another archetype, and **choose the entry settings before looking at any result**, or it measures the selection effect it exists to expose.

### campaign_gates.py

Runs every per-cell read of a swept variant set over every cell, from one load per archetype.

```bash
uv run tools/campaign_gates.py --variants ibt-sizing --resolutions 5 --out <dir> --n-jobs 6
uv run tools/campaign_gates.py --variants ibt-sizing --resolutions 5 --out <dir> --reads gate4 --cells <csv of strategy, root, resolution, variant and stratum>
uv run tools/campaign_gates.py --variants ibt-sizing --resolutions 5 --out <dir> --reads prop-null --prop-strata phase=MIDDAY
```

It loads the variant set's rows once per archetype, re-runs each shortlisted configuration once on the bars it was swept on, and hands that one log to every read. **The reads are the per-cell tools' own functions**, given what their command lines give them for one arm, root, resolution and stratum, so a cell read here and read there agree wherever both run on the same bars:

- `gates`: gate 1, `campaign_report.profile` on the selection window, and gate 2, `campaign_holdout.verdict`;
- `paired`: `campaign_paired.paired` held out, stratum by stratum, over the pairs `controls` reads off the arms' names;
- `null`: `campaign_sizing.shuffled_null` on the held-out shortlist of every arm whose base sizes on a confluence count;
- `gate4`: `campaign_montecarlo.resample_row`, `campaign_exits.measure_row` and `campaign_walkforward.run_resolution`, on the cells `--gate4-strata` and `--cells` name;
- `prop`: `campaign_propaccount.replay_shortlist` over its four default linked pairs, on the cells `--prop-strata` names;
- `prop-null`: `campaign_sizing.prop_draws` on the arms `null` reads, on the cells `--prop-strata` names: each configuration's own log and every shuffle `null` draws for it, through the same four pairs, a row per draw. **It runs only when `--reads` names it**, because it replays every shuffle through every account: about a second a shuffle on InsideBarTrailing's midday cell, so 200 shuffles of a shortlist of twenty is over an hour per arm and root.

Every re-run also writes what it reproduced of its stored row, and on which bars, which is read before anything else -- `campaign_swept.reconciliation`. **A row that misses its figures on the bars it was swept on fails its task**: the other tasks carry on, the refused one saves nothing and the run exits 1, so it is not read as a pass. The walk-forward's selection-window rows are not re-run first, because a worker cannot open a database and so cannot read what they stored; the same arm's held-out rows are checked before it starts, where they are on their swept bars. The archive is cut back at the newest bar the task's rows were swept on, where the per-cell tools cut at the newest their root stored anywhere: the same bars unless one database holds campaigns swept on archives of different lengths.

The tables land under `--out`, one file per archetype, root, resolution and arm, and each task records the strata every read has written. A run reads only what is missing, so an interrupted run resumes where it stopped and a later one adds reads or `--cells` without repeating any; one `--out` holds one set of settings and refuses a run asking for others. **Only this process opens a database**, and only once the sweep has stopped writing it, because `nqbt.results.connect` opens a file read-write. A worker that dies breaks its pool for good, so each archetype gets a pool of its own.

## Prop-firm accounts

### campaign_propaccount.py

Replays a shortlist's trade logs through a prop firm's account rules.

```bash
uv run tools/campaign_shortlist.py --strategy OpeningRange --held-out
uv run tools/campaign_propaccount.py --strategy OpeningRange
uv run tools/campaign_propaccount.py --strategy OpeningRange --preset all --last-months 12
uv run tools/campaign_propaccount.py --strategy InsideBarTrailing --stratum phase=MIDDAY --resolution 5 --quantities 3 4 6 8
uv run tools/campaign_propaccount.py --strategy InsideBarTrailing --stratum phase=MIDDAY --resolution 5 --preset "MFF Pro 50K Evaluation+Funded" --flat-by 16:10
```

`nqbt.propaccount` answers what no gate in §M27 or §M28 can express -- **not "is the edge real" but "would the account have survived it, and made more than it cost"** -- so a cell can be put through an account the way it is put through a null -- `docs/roadmap.md` §M28.13. The shortlist is always chosen on the selection window and replayed over the held-out one, which is why there is no `--window`. By default it reports two linked pairs, Apex's intraday evaluation at 50K and 150K, each chained to the funded account its pass opens -- the sizes §M28.13 read the registry through -- and `campaign_gates.py`'s prop read uses the same two. **`--preset all` replays every linked pair**: Apex end-of-day and intraday, LucidPro, LucidFlex and LucidDaily at 50K and 150K, MyFundedFutures' Builder, Rapid EOD and Pro at 50K, and TakeProfitTrader at 25K, 50K and 150K -- `docs/roadmap.md` § "A firm that changes its rules at the pass ships as two presets". The presets they chain can still be named one at a time. `trades_rejected` counts the trades a firm's size limit refused.

**Every row also says when the money came back and how steady the months were.** Money in is what reached the trader after the firm's split, money out is every fee, and both are dated and totalled to the cent, so the figures below can be read off them and an exact tie never reads as ahead. Days are trading days on the held-out session calendar, counted the way `campaign_propobjectives.py` counts `days_to_payout`.

- `days_to_profit`: from the first account's opening to the first day total payouts exceed total fees. `inf` means never, and `broke_even` says the same as a yes or no.
- `profitable_months`: of the last `--last-months` whole calendar months of the holdout (12 by default), how many had payouts above fees in the one continuous run. A month at either end of the holdout counts as whole only when the holdout misses none of its weekdays, so a holiday at the edge can leave out a month it did cover.
- `fresh_ahead`: for each of those months, a fresh run opened on its first trading day -- the same log, no account history -- and whether it ends the window ahead.
- `out_of_pocket`, the most the fees stood above the payouts before they first passed them; `evaluations_before_payout` and `fees_before_payout`, blank where nothing was ever paid out since the row's totals already say what it cost; `payouts` and `payout_median`; `best_month`, `worst_month` and `losing_streak` over the same months.

The verdict adds the share of configurations that ever broke even and the medians of `days_to_profit`, `profitable_months` and `fresh_ahead`. A third table names each configuration's fastest preset to profit, with more profitable months breaking a tie, or `none` where no preset ever broke even. `--out DIR` writes the three as `replays.csv`, `verdict.csv` and `best.csv`. Each fresh start is one more replay per row, so the run takes roughly `--last-months` times longer than one without them.

**Three cautions travel with those figures.** Days to profit is a best case: every payout is taken at the close of the first day the firm's payout rules allow it, at the largest size they allow -- `docs/roadmap.md` § "Payout rules, size limits and the evaluation's deadline". The fastest preset is not the most profitable one, and `net` still rewards variance, so the held-out profit factor stays on every row. And everything covers the holdout only, so `--last-months` can be no more than the whole months it holds, and a later fresh start has less time to get ahead.

**The attempt cap must not bind, and by default it cannot.** §M28.13's population run capped attempts at five, which bound on 98% of configurations and truncated their net figures badly enough to be wrong in sign: a blown account costs its fees and not its trading losses, so stopping early hides the wins that come after. `capped` says on every row whether the cap was reached.

**Nothing here is a ranking.** `net` rewards variance and can put a configuration that loses money as a strategy above one that makes it, because each blown account caps the loss at the fee -- `docs/roadmap.md` §M28.13, "The reset economics subsidise a losing strategy". Read it beside the profit factor and the pass rate. The verdict gives medians of the attempt counts and net, and *shares* for `ever_passed` and `profitable`, since both are yes-or-no per configuration and a median of a boolean says nothing. `pass_rate` is not printed because `passes` and `attempts` both are.

**`--quantities` re-runs the shortlist once per contract count** and replays each, because position size decides an account and a stored log holds only the size it was swept at -- `docs/findings/m28-13-account-read.md` § "The binding constraint is position size, not the strategy". Every rung is a re-run, since on InsideBarTrailing the size moves the trades themselves -- `docs/nt8-fidelity.md` §M45. The contracts each trade actually put on are reported: the trailing threshold divided by the dollar value of a point is the whole account's room to move. A row whose rules refuse a size -- InsideBarTrailing's 0.6 split leaves no second lot below three contracts, and a bracket with several targets needs a contract for each -- is named rather than dropped.

**`--flat-by HH:MM` re-runs the shortlist flat by a firm's own closing time**, in Eastern time, because a stored log holds a position to the backtest's flatten near 17:00 while MyFundedFutures closes it at 16:10 and Lucid at 16:45 -- `docs/roadmap.md` § "What is deliberately not modelled". The position leaves at the last bar to end by that time and nothing enters after it; a session that stops earlier still flattens at its own last bar. The rows are first checked at the flatten they were stored at, `held_pf` is then read off the early-flat log, and the time applies to every preset in the run, so give each firm its own run. It takes no `--quantities` or `--book-quantities`, and a rule counted in minutes before the close still counts from the session's own close. **The shortlist was still chosen at the later flatten**, so this says what those configurations keep under the firm's time, not which are best under it.

**`--book-sizes` also replays a book of accounts on each configuration**, several accounts trading the same strategy, and reports each size beside a book of one. `--stagger` is the trading days between openings, where 0, the default, opens every account on the first day; `--stagger funded` opens each next account once the book's payouts less fees cover its opening fees. By default an account that ends is replaced the next trading day; `--no-replace` gives each one attempt, so the book shrinks. `--book-mix` replays one book whose accounts take the named presets in turn, in place of one book per `--preset`. `--book-quantities` re-runs the shortlist at each contract count named, which the accounts also take in turn, and leaves out a configuration refusing any of them; it replaces `--quantities`, which a book refuses, and reads `held_pf` off the first size's log, the one the book of one trades. Each row carries the book's money and timing figures as above, plus `most_breached_in_a_day`, `days_most_breached` and `open_at_end`, and `--out` adds `books.csv` and `book_verdict.csv`. A book is replayed once at its largest size and each distinct opening is one replay, so a book of 20 staggered accounts costs about 20 single replays per configuration and preset. The decisions behind it: `docs/roadmap.md` § "A book of accounts". **A book's net grows with its size and the strategy's edge does not**, so read it beside `held_pf` and the book of one; staggered accounts share almost every trade and are not independent samples; and no firm's limit on accounts per trader is checked.

### campaign_propobjectives.py

Ranks a campaign's configurations by what a prop account is scored on, then reads them held out.

```bash
uv run tools/campaign_propobjectives.py --strategy OpeningRange --root MNQ NQ
```

`campaign_propaccount.py` replays a shortlist chosen by profit factor. This chooses it by the account objective itself -- pass rate, fees per pass, time to the first payout and funded life -- and replays it on the held-out window beside the profit-factor shortlist it is measured against. **Every objective ranks on the selection window and is read on the holdout.** An objective whose event never happened takes the value that ranks it last (fees per pass and days to payout are infinite, funded life is zero); one the preset does not answer is `nan`. What each objective means: `docs/findings/m40-prop-objectives.md` § "What each objective measures". **Since [#440] every firm ships its evaluation and its funded account as separate presets**, so an evaluation preset answers the first three and only a funded preset answers funded life, where §M40 read Apex's single presets for all four. A funded account that moved live is still funded when the window ends, so reaching a firm's payout limit never ranks below never paying. The default replays every single preset, thirty-two of them.

The pool it ranks is the top `--pool` distinct configurations by stored selection-window profit factor, because every configuration has to be re-run to be replayed. The maximum-hold arms are left out, a configuration stored under two variant names at one bar size enters once at its higher rank, and a row the fill assumption could have decided is left out entirely -- `docs/findings/m40-prop-objectives.md` § "The pool, and the archive it was re-run on". It re-runs every log on the archive as it stands and stores none of them. A row that misses what it stored is refused where those bars are the ones it was swept on. Once the archive has grown they are not, because this tool does not cut it back, so a warning says those rows go unchecked -- `campaign_swept.py`.

## Reconciling against NinjaTrader

Reasoning, results and traps for every reconciliation are in `docs/nt8-fidelity.md`; these tools are the mechanism. Each takes an export from a NinjaTrader run and compares it against nqbt.

### reconcile_nt8.py

Compares a Strategy Analyzer Trades export against an nqbt run, leg for leg.

```bash
uv run tools/reconcile_nt8.py <export.csv> <config> <contract> [from] [--bars <minute export>]
```

`config` is a key of `CONFIGS`: usually an archetype's name, but one archetype can have several reconciled configurations at different parameters and bar sizes. `from` is an optional ISO date that trims the export. It is needed whenever NT8 was asked for more history than the contract has, because NT8 then serves its *merged* series, which a per-contract archive cannot reproduce -- `docs/nt8-fidelity.md`, "Reconciliation result -- InsideBar". Both ends of the export are excluded from the comparison: NT8 warms indicators from bars before the export starts, and the export can stop before the backtest did.

The export is stamped in NinjaTrader's display time zone -- the machine's, `Europe/London` -- not UTC. That is set explicitly rather than inferred, because a wrong zone shifts every trade by a whole hour and still parses -- `docs/nt8-fidelity.md` § "Sessions".

Two prices count as identical only within `PRICE_TOLERANCE`, a fixed gap far below a tick, here and in `reconcile_sim.py`, which shares the check. It can't scale with the price: numpy's default reaches a whole tick at 25,000, and one-tick gaps above that used to pass as identical. The stored exports, all from 2024 contracts, read the same either way.

`--bars` reads a contract's bars straight from a minute export instead of the cache, and stops if the file is named for another contract. It writes nothing, so bars newer than the archive can be compared without ingesting them, which would move the 60/40 split under every stored campaign.

### reconcile_sim.py

Compares a sim account's trade list, exported from Trade Performance, against an nqbt run or a Strategy Analyzer export, leg for leg.

```bash
uv run tools/reconcile_sim.py <trades.csv> <config> <contract> --from <time> --to <time> --bars <minute export>
uv run tools/reconcile_sim.py <trades.csv> <config> <contract> --from <time> --to <time> --analyzer <export>
```

`config` gives the bar size and, against nqbt, the parameters: `InsideBarTrailing-midday-2035`, `InsideBarTrailing-2035` and `InsideBar-sim` are the November 2026 sim's three accounts. Use `InsideBar-sim-analyzer` to reconcile InsideBar's Strategy Analyzer export with `reconcile_nt8.py`, because the C#'s one-hour no-entry window reads the wall clock: it fires on a sim account and not in a backtest started outside that hour. So InsideBar's sim and Strategy Analyzer trade lists are expected to differ in that last hour.

`--from` and `--to` are UK local times. Unlike `reconcile_nt8.py`, both ends count, because the pass bar in #350 is no trade extra and none missing. An entry counts by the bar boundary that signalled it, on both sides, so a time inside a bar cannot split a trade from its match. Set `--from` to when the strategy went live and `--to` before the bars export ends, because the last bar of an export may still be forming. A sim entry outside the window stops the run: it usually means the date order is wrong, since an en-US machine's `11/03` reads cleanly as 11 March. An analyzer export may run past the window, so it only draws a warning, and only if none of it falls inside. Pass `--month-first` for such a trade list and `--analyzer-month-first` for such an analyzer export.

A live fill's time is not a backtest's stamp, so the sim's times are moved onto the bars first:

- **An entry** goes to the nearest bar boundary plus one bar. A market order fills just after its signal bar closes, and a backtest stamps it with the bar it filled in, the one ending a bar later. Rounding keeps it on the right bar if the machine's clock is a little behind the data. This holds for market entries only, which is all three sim configurations; a resting stop entry would need its own rule. The tool logs the furthest entry from its boundary, and a large figure means an order rested or the rule does not hold.
- **An exit** goes up to the end of the bar it fell in. An exit on the first tick of a bar can display exactly on the boundary, because the export has no fractions of a second, and then lands one bar early. Read a lone one-bar exit-time disagreement with that in mind.

**A live order fills in parts, and Trade Performance writes a row per part**, so one leg can take several rows where a backtest's export has one. The tool merges a leg's rows, by bar and leg, on an analyzer export as well: entry and exit prices weighted by quantity, P&L summed, and the latest exit's bar. A leg whose rows closed for different reasons keeps them all, as `stop+target`, so it reads as a disagreement rather than as one exit. It stops if one bar and leg holds both sides, which is two trades, or if a leg both sides hold has a different quantity on each, which is usually a leg part open when the export ran.

The tool also logs the mean price gap in ticks, per exit reason and per leg rather than per contract, since sim fills are not bar-model fills. It also stops if either export mixes accounts or holds another contract.

**Checked against the November 2026 sim's real exports.** The columns, `--month-first` and both stamping rules held: every entry lay on its bar boundary and all 33 legs joined on their entry bar, against both nqbt and Strategy Analyzer. **A trail stop that fills before the target is filed against `entry1` in a sim's trade list and `entry2` in a backtest's**, so that trade's two legs read as an exit-reason disagreement at almost the same prices. Compare it across the whole position. [`docs/findings/nt8-sim-november-2026.md`](../docs/findings/nt8-sim-november-2026.md) has the result. The tests' fixtures reuse the export's shape.

### reconcile_higher_timeframe.py

Compares `NqbtHigherTimeframeProbe`'s export against nqbt's higher-timeframe projection.

```bash
uv run tools/reconcile_higher_timeframe.py <..._primary.csv> <contract> [from]
```

The companion `_coarse.csv` is found beside it, and `from` trims the export for the reason `reconcile_nt8.py` gives. Four questions, reported separately because they fail for different reasons -- `docs/roadmap.md` § "Multi-timeframe moving averages":

1. **Anchoring** -- does NinjaTrader cut the coarse series where `resample.py` cuts it?
2. **Seeding** -- does `EMA(Closes[1], n)` match `indicators.nt8_ema` on a *secondary* series? Computed over NT8's own coarse closes, so a failure is seeding and not anchoring leaking in.
3. **Projection** -- which coarse bar does a 1-minute bar read? A trade list cannot answer this one.
4. **Warm-up** -- how long before the secondary series is readable, against nqbt's `UNDEFINED`. Counted over **the probe's own bars**, never the archive's: the two rarely start at the same minute, and reading the archive once compared 59 leading bars against 5 and called it a disagreement.

Where the two series stop disagreeing is named rather than counted, because a long disagreeing prefix followed by exact agreement is NT8's merge boundary, the expected shape. The projection runs the coarse stamps through `nqbt.higher_timeframe.project` itself, so NinjaTrader is compared against the shipped code path rather than a second implementation; it works in seconds because float64 carries 1.8e9 exactly and 1.8e18 does not, and it passes `dtype=` on both conversions because `read_csv` hands back microsecond stamps and reading those as nanoseconds puts every bar in 1970. The archive is clipped to the probe's span, so an archive running past where the export stopped is not reported as a disagreement.

### reconcile_order_lifetime.py

Reads an `NqbtOrderLifetimeProbe` run and answers the order-lifetime questions from it.

```bash
uv run tools/reconcile_order_lifetime.py <..._events.csv>
```

The companion `_bars.csv` and `_config.csv` are found beside it. Each measurement is reported separately, and one the run carries no data for is reported as such rather than silently passing. **Nothing here assumes the callback lag; every run re-measures it.** A probe callback reports `CurrentBar`, which for an order resolved against the *next* bar's prices is one behind the bar it filled on, because Strategy Analyzer processes those fills before calling `OnBarUpdate`. The session-close exit does not lag. Reading one rule as the other moves every conclusion by a bar, so both are checked against price first. A one-bar lifetime is the whole finding for a three-argument entry, so offsets are printed exactly where the distribution is short and as a range where an until-cancelled order spreads over hundreds of values. A market entry, which only scenario 7 sends, is placed by price instead: it fills at an open, so the bar whose open equals the fill is the bar it filled on, and a fill both opens explain decides nothing. Scenario 7's exit-and-entry pairs are read per side: whether NinjaTrader acknowledged the entry, which orders filled at the next open, the position they left, and whether its own `Close position` order filled; every `Close position` row is also counted by state over the whole run, because a callback carries whichever trial the probe is on rather than the order's own. A pair whose fill bar the probe never recorded, or whose entry is missing or unrecognised, is counted apart. Findings: `docs/nt8-fidelity.md`, "Order lifetime and the session edge", and §M39 for scenario 7.

### reconcile_passed_target.py

Reads an `NqbtPassedTargetProbe` run and checks where NinjaTrader filled each limit order the market had already passed, and each stop its entry bar opened past.

```bash
uv run tools/reconcile_passed_target.py <..._events.csv>
```

The companion `_bars.csv` and `_config.csv` are found beside it, and the probe writes all three to a folder of its own under `verification/`. It reads every case on every run, and reports one the run holds no instance of as such:

1. **A target already behind the entry's fill** ([#452]). Probe scenario 1 sets the target a few ticks behind the signal bar's close and enters at market, so the entry opens past it. Reported: on which bar the target filled, the entry bar or a later one, and at what price.
2. **A resting target a bar opens beyond** ([#244]). Probe scenario 2 moves the target to a tick beyond each bar's close while the position is held, so any bar opening further out has gapped through it. A target already behind the previous close is left out, because it was passed rather than gapped through. Bars that open short of the target and trade through it are the control.
3. **A limit entry** ([#454]). Probe scenario 3 sends a buy limit a tick under the signal bar's close, or a sell limit a tick over it, live for the next bar only. It is read as gapped when that bar opens past the limit, and as resting otherwise, where a bar that only touches it says whether an entry limit has to trade through as a target does. Scenario 4 sends it a few ticks on the wrong side of the close, so it is marketable when sent. Each of the three reports how many NinjaTrader acknowledged, rejected and filled.
4. **A stop its entry bar opened past** ([#455]). Probe scenario 5 sets a stop a tick beyond scenario 3's limit entry, and scenario 6 sets one a tick beyond the close with a stop entry a tick beyond that. Scenarios 7 and 8 repeat 6 and 5 with an out-of-reach target beside the stop, as the archetypes' brackets have, and scenario 9 sends scenario 6 as four entries with a stop each, as DeadCatBounce and PullBackAndGo do; each leg is read on its own stop. Each stop is read by how its entry bar opened against it: past it with the entry filling beyond it as well, which is #455's case; past it with the entry filling short of it; or at or short of it, which is the control. Reported: how many NinjaTrader rejected or left unfilled, on which bar each filled, the entry bar or a later one, and at what price.

Each limit fill is checked against the rule the first two runs established: the limit's price clamped into its fill bar's range -- `docs/nt8-fidelity.md`, "A limit order the market has passed fills at the nearest price the bar traded". It is counted at the limit, at the bar's low or high, at the open, or elsewhere, and the last two break the rule; the open is counted apart because it is what a gapped stop fills at. On its entry bar, a stop is checked against the bar's path. The bar is walked from its open to the extreme nearer it, the high where the two are equally near, then to the other, then to the close -- `docs/nt8-fidelity.md`, "A stop on its entry bar is read along the bar's path". The stop on a trial's last leg sees the part after the entry fills. It fills at that part's first price if that is already past the stop, which is the open for a market entry or for a limit the bar opened past; at its own price if the path reaches it later; and not on that bar otherwise. The stop on an earlier leg sees the whole stretch of the path the entry filled in, and fills at the open only where that stretch starts at an open past it. A run of several legs reports the last legs and the earlier legs apart. A stop filling on a later bar is checked against the gapped-stop rule: at the open where its bar opened past the stop, otherwise at the stop's own price on a bar that reached it -- `docs/nt8-fidelity.md`, "A stop fills at the open when the bar gaps through it". A fill at the stop's price on a bar that opened past it is counted apart there, because it breaks the rule.

**The callback lag is re-measured and never assumed**, as `reconcile_order_lifetime.py` does. Here it is measured on the probe's market orders, entries and exits alike, which fill at an open, so each fill's own price says which bar it filled on. A run with no market fill, as in scenario 5, where every stop closes its position on the entry bar, is measured on its entries instead: every fill is at a price its bar traded, so whichever bar's range holds each fill says which bar it filled on. Every target and stop fill must also belong to the entry its trial number names. A trial with an order live on, or filled on, a bar after the last one the probe recorded is left out and counted, because there is no bar to check it against; only a run that trades to the end of its window has one. An entry NinjaTrader left working past the bar it lives for, which the probe records as stuck and cancels so the next trial can start, is counted and does not fail the run.

The tool exits 1 when any fill breaks its rule, when a limit entry fills off the bar it was live on or is acknowledged, not rejected and left unfilled by a bar that traded through it, when a stop fills before its entry, when the lag or the attribution fails, or when the run filled nothing. A fill on the wrong bar breaks the rule wherever the two bars' ranges clamp the limit differently, so the rule check also checks the lag on the limits themselves. A passed target or a stop NinjaTrader rejects is counted apart from one it left unfilled.

### compare_exports.py

Diffs two folders of NT8 minute exports, contract by contract.

```bash
uv run tools/compare_exports.py [baseline_dir] [candidate_dir]
```

Built to answer whether pulling bars through `BarsRequest` (the AddOn) returns anything the manual Tools -> Historical Data export does not. Manual exports gain and lose whole sessions between runs, so "different" is expected; what matters is which direction and where. Defaults to `data/minute` against `data/addon`, and is read-only. It tests for a whole-hour shift explicitly, because a time-zone mistake in an exporter moves every bar by whole hours and errors nowhere: undo the shift, and if the bars then agree the data is fine apart from one constant.

## The regression gate and CI

### capture_trade_logs.py

Captures every trade-log producer path to CSV, for comparison across a refactor. It is the regression gate for anything touching the simulation; the procedure is `CONTRIBUTING.md` § "The trade-log regression gate", and the traps are in `.claude/rules/regression-gate.md`.

```bash
uv run tools/capture_trade_logs.py before
# ...make the change...
uv run tools/capture_trade_logs.py after
uv run tools/compare_trade_logs.py before after
```

It was written for M9, which moved validated code and had to prove it had not moved a number, and kept as a tool because M15 needed the same gate and a stronger one -- `docs/roadmap.md` under M9 and M15. The five paths cover what a single run does not:

1. the pinned MNQ 03-24 reconciliation window, under the two settings that reproduce the stored MNQ 03-24 reconciliation capture (see `verification/README.md`, which also says what has moved it since) -- do not "modernise" them;
2. the same contract at current fidelity settings, with costs applied;
3. the same bars through the NQ spec, which proves instrument scaling is untouched;
4. a real sweep over spliced continuous bars, serial *and* parallel, since the parallel path memmaps the dataset and could diverge on its own;
5. every other registered archetype on the same contract, at its defaults and `costs.LIVE`, one log each, since the first four run DeadCatBounce's loop alone (#376).

The fifth reads the registry rather than a list of names, so registering an archetype is what gates it. It stops with `EmptyCaptureError` when an archetype trades nothing at its defaults, because an empty log compares identical whatever the change. It runs before anything is written, and a capture first deletes the files an earlier one left in its directory, so a refusal leaves nothing to compare and an unregistered archetype's old log cannot pass as present.

**It deletes numba's `.nbi`/`.nbc` cache files before each capture.** `cache=True` does not track cross-module dependencies, so a change to `bracket.py` leaves every archetype's compiled loop holding the old inlined fill rules, and a capture over them compares new source against old machine code and passes because the change never ran. Measured on the ambiguity policy: identical source, caches deleted, different trade log.

Every frame is written with `float_format="%.17g"`, which is explicit but is *not* what makes the gate exact: `compare_trade_logs.py` reading with an exact parser is, and either writer is exact against that reader. That is pandas' default parser since 3.1; before it the gate passed `float_precision="round_trip"`, because 17-digit text against the then-default parser is worse than the default writer -- measured in #113. An earlier claim here, "4 of 1,664 `r_multiple` values", was measuring the reader and attributing it to the writer.

### compare_trade_logs.py

Compares two captures from `capture_trade_logs.py`, and exits non-zero on any difference so it can gate a script.

```bash
uv run tools/compare_trade_logs.py before after [--added col ...]
```

With no `--added` it demands identity, the gate for a refactor meant to preserve behaviour exactly. A file missing from `after` fails; a file only in `after`, such as a newly registered archetype's log, is listed as new and not compared. `--added` names columns the change is expected to introduce; every other column must still match exactly, dtypes included (M9 used `--added source instrument direction`). It reads with pandas' default CSV parser, which is correctly rounded since pandas 3.1. Before that it passed `float_precision="round_trip"`, because the default parser folded adjacent float64 values together and a bare `read_csv` could not see a one-ULP difference however many digits were written.

### trade_log_gate_ci.py

Decides whether a pull request runs the trade-log gate, and whether its result passes. Its caller is `.github/workflows/trade-log-gate.yaml`.

```bash
git diff --name-only --no-renames BASE HEAD | python tools/trade_log_gate_ci.py applies
python tools/trade_log_gate_ci.py verdict --status N --output compare.txt --labels '[...]'
```

### lint_commit_messages.py

Checks commit messages against `CONTRIBUTING.md` § "Commits". It exits 1 when any error-level rule fails; warnings never fail the run, and `--github` emits workflow annotations alongside the text. Two callers check different text:

```bash
# what GitHub squashes onto main -- the PR title, plus the suffix it appends
python tools/lint_commit_messages.py --subject-suffix " (#165)" --message-file pr.txt
# every commit on the branch, NUL-separated on stdin
git log --format=%B -z origin/main..HEAD | python tools/lint_commit_messages.py --stdin
```

### submodule_tree_payload.py

Builds the `POST /git/trees` body that moves submodule pointers to new commits. A submodule is a tree entry of mode 160000 holding a commit id rather than a blob, which is why the blob-only endpoints cannot move one; `.github/workflows/bump-submodules.yaml` has the rest of the reasoning.

### numba_tuple_probe.py

Asks whether a `NamedTuple` can carry a jitted loop's parameters without cost or losing the disk cache -- the question #59 turned on. The answer is a property of the installed numba rather than a language guarantee, so re-run it before relying on it, and **run it twice**: only the second run can report a cache *hit*. It checks three claims, one per section of its output:

1. a `NamedTuple` argument gives a bit-identical result at the same speed as loose scalars;
2. a blob carrying **arrays** compiles and caches too, which is what `bracket.Bars` is;
3. `cache=True` only *reuses* its cache when the blob type is importable -- a `NamedTuple` defined in `__main__` writes a cache and then misses it on every run, silently, which is why the blobs live in `nqbt.sim.bracket` and not beside the loop that reads them.

## Documentation

### findings_index.py

Generates the findings register's three index views from each file's front matter.

```bash
uv run tools/findings_index.py
uv run tools/findings_index.py --check
```

It reads the YAML front matter of each file in `docs/findings/` and writes `register.md`, `by-archetype.md` and `by-gate.md` beside them; the hand-written `README.md` is not touched. `--check` exits 1 when a generated file is out of date, which `tests/test_findings_index.py` runs. The views are generated rather than hand-maintained -- `docs/roadmap.md` § "Documentation must not carry a figure that goes stale".
