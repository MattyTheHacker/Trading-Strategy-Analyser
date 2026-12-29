---
paths:
  - "nqbt/sim/**"
  - "tests/test_*_sim.py"
  - "tests/test_explain.py"
---

# The simulator

`docs/nt8-fidelity.md` § "Rules the simulation implements" is the evidence for every fill rule
below and is what you quote; this file is the index, not the record.

**Rules for one strategy are in that strategy's own file**: `elasticband.md`, `openingrange.md` (with
SqueezeBreakout), `insidebar.md`, `emacrossover.md` (with EmaPullback) and `failedbreak.md`, all in
`.claude/rules/`. They load with that strategy's loop and not with `types.py` or `bracket.py`, so
read the one you need before changing its parameters there.

## NT8 fill rules

- The DeadCatBounce trigger is **`min(Low[0], Close[0] - 2 ticks)`**, not the bar's low. It binds on ~1/3 of signals.
- `IsFillLimitOnTouch = false`: a limit must trade **through**, so targets need `low < target`,
  not `<=`.
- **A limit order the market has passed fills at the nearest price its bar traded**: its own
  price if the bar reached it, otherwise the bar's low for a sell limit or high for a buy limit.
  **Not the open** -- that is the gapped *stop*'s rule. It covers targets and limit entries
  alike, whether the entry bar opened past the limit, a later bar gapped through it or it was
  sent on the wrong side of the market, and `bracket.limit_fill_price` is the one place, so **do
  not fork it**. `docs/nt8-fidelity.md`, "A limit order the market has passed fills at the
  nearest price the bar traded".
- **Ambiguous bars** (stop and target both in range) resolve to whichever is **nearer the open**.
  A blanket worst case is *more* pessimistic than NT8, not equal to it, and a blanket best case
  is the other end; both exist only so `nqbt/disambiguate.py` has the two outcomes to choose
  between, and **neither is ever ranked on**. **The rule is unfitted where an entry fills inside
  the ambiguous bar** — the trade list that established it has no such bar, and the bar's open is
  then not the price the trade was live from. `docs/findings/m28-4-settling-ambiguous-bar.md`. A
  stop entry's own bar no longer uses it: the bar's path decides there, below.
- **The whole position closes on an ambiguous bar under either policy** — targets-first fills
  what it can and stops the remainder on the same bar. So the arms are the same trades leg for
  leg, which is what lets a diagnostic select rows between them rather than recompute a price.
  **Do not "optimise" the targets-first branch into leaving legs open.** A stop entry's own bar
  can leave a leg open, but which legs leave it does not depend on the policy, so the arms still
  match there.
- **Every stop level is snapped to the tick grid wherever targets are, trails included.** An
  exchange takes a stop at a half tick no more than a limit, so an initial stop is snapped before
  the risk is taken and a trail candidate before the ratchet compares it, by `bracket.round_to_tick`
  under `fills.round_targets`. A new stop computed from a distance, an average or a band has to do
  the same. `docs/nt8-fidelity.md`, "Targets snap to the tick grid — even when the C# does not ask
  for it".
- **A stop that gaps fills at the open, not at the stop price** — a stop is a market order once
  triggered. This holds for **exits as well as entries**; the exit path missed it until M15.5.
  On the entry bar it holds for a **market or limit** entry, which fills at the open in time.
  A **stop** entry fills after the open, and `OpenTrade.stop_entry` sends its entry bar down the
  rule below instead; OpeningRange's limit entries took the stop entry's exception until #455.
  `docs/nt8-fidelity.md`, "A stop fills at the open when the bar gaps through it".
- **A stop entry's own bar is read leg by leg along the bar's path**: open, nearer extreme
  (the high on a tie), farther extreme, close. The **last** leg sees the path from its entry on,
  and every **earlier** leg the whole stretch its entry filled in, which can start at an open past
  the stop. Whichever of a leg's stop and target its part of the path reaches first takes it, so
  the last leg can stay open where the others stop. Measured by the probe and matched on both
  strategies' trade lists, leg for leg; why the last entry differs is not known. **Do not collapse
  it back to one rule for the whole position.** `docs/nt8-fidelity.md`, "A stop on its entry bar
  is read along the bar's path".
- **A stop entry at or through the market is never submitted.** `EnterLongStopMarket(High[0])`
  on a bar that closed on its high is not a stop order and NT8 declines it. DeadCatBounce is
  immune by construction — the `min(...)` cap puts the trigger below the close on exactly those
  bars — which is why this only surfaced once a second archetype used a bare `High[0]`.
- **Entry orders are not GTC**: NT8's managed approach cancels them after one bar. That is an
  unset parameter, not a platform limit — `docs/roadmap.md` § "Order lifetime in NT8" has the
  three routes and their costs. The simulation keeps the one-bar lifetime because that is what
  the C# does. EmaPullback's confirmation entry is the one loop with `entry_order_lifetime_bars`,
  live on bars `i+1 … i+k` and cancelled on the force-flat bar after its fill test.
  `docs/nt8-fidelity.md` §M39.
- **`IsFillLimitOnTouch = true` is InsideBar's, and its branch now has a trade list behind it.**
  InsideBarTrailing inherits it. Every other archetype sets `false`, so its targets need
  `low < target`; these two need `low <= target`. `docs/nt8-fidelity.md` §M22.
- **`OnExecutionUpdate` runs with the *signal* bar current, not the fill bar.** So `[0]` is the
  signal bar and `Low[1]` is the bar before it. Established at 100% of stop exits and 99.75% of
  target exits against an inference that had both one bar later — any archetype bracketing from
  `OnExecutionUpdate` inherits this. `docs/nt8-fidelity.md` §M22.
- **`ExitOnSessionCloseSeconds` does not move a backtest's flatten**, which lands on the
  session's last bar whatever the script sets. Carrying it per archetype was a regression;
  `sessions.EXIT_ON_CLOSE_SECONDS` is one default and is the value every archetype runs at.
  `docs/nt8-fidelity.md` §M22. **Live it is not inert** — both InsideBar scripts set 180, so a
  live account flattens three minutes before the bar a backtest flattens on. What that is worth
  is measured rather than argued, and the answer is that the simulation cannot express it at
  the candidate's bar size: `docs/findings/m41-flatten-timing.md`.
- **A position guard must read `Position`, not `PositionAccount`**, which never leaves Flat in a
  Strategy Analyzer backtest — InsideBar reversed on 2,581 of 21,884 trades until its C# was
  fixed. `docs/nt8-fidelity.md`, "The position guard has to read `Position`".
- **The bars a run indexes are in-session only**, on a per-contract frame as much as a spliced
  one — `ingest.load_contract` drops the strays. Leaving them in put a stray at `[1]` at a
  session open and cost InsideBar 25 legs of its reconciliation. `docs/nt8-fidelity.md`,
  "Reconciliation result — InsideBar".
- **The no-entry window before the close is not `block_entry_at_session_close`.** One is a
  parameterised window over `sessions.seconds_to_session_end`, the other guards a signal on the
  force-flat bar alone. The C#'s version reads the wall clock and so cannot be reconciled as
  written. `docs/nt8-fidelity.md`, "A no-entry window before the session close".
- `MaxRiskPerTrade` is in **ticks**, not dollars.
- **`min_reward_risk` filters rule sets, not trades.** Every target is an R multiple, so the
  gate passes every signal or none, and it reads the multiples after `tp_multiplier` scales
  them, as the targets do (#373), but before the targets are rounded to the tick.
  DeadCatBounce only, off at `0`. `docs/nt8-fidelity.md`, "The reward-to-risk gate has no
  NinjaScript behind it".
- **A resting entry order is tested for a fill on a `force_flat` bar like any other**, and the
  position it opens is flattened at that bar's close. `block_entry_at_session_close` guards only
  a *new* signal on that bar, and is a separate rule: NT8 fills the first and refuses the
  second. Refusing both cost the InsideBar reconciliation a leg. `docs/nt8-fidelity.md`, "A
  resting entry fills on the force-flat bar, and is flattened at its close".
- **The session end is the observed last bar, not the template's 17:00.** A CME half-day
  otherwise never reaches the cutoff and is never flattened at all, and the order resting from
  its last bar fills in the *next* session. `docs/nt8-fidelity.md`, "The session end is the
  observed last bar, not the template's".
- **The maximum hold time is every archetype's, and it is `EXIT_TIME_LIMIT` rather than
  `EXIT_SIGNAL`.** `max_hold_bars` is off at `0` everywhere; `bracket.hold_expired` is the one
  comparison and `bracket.flatten_position` the one writer, so **do not fork either**. It is a
  market exit decided in `OnBarUpdate`, so it fills at the **next bar's open** and `bars_held`
  reaches `max_hold_bars + 1`, not `max_hold_bars`. Where a bar is both this and an
  archetype's own signal exit, the archetype's rule takes it. `docs/nt8-fidelity.md`, "The
  maximum hold time, and why it is its own exit code".
- **The conditional early exit is every archetype's too, and it is `EXIT_EARLY`.** Fifteen
  rules -- not working by bar N (shorter for a counter-trend entry) or by minute N, losing
  before the close, a regime change, a trend or higher-timeframe side turning against, a close
  beyond the signal bar's adverse extreme, a stall, leaving the entry's session phase, a thin
  bar or a heavy bar against, an expanding ATR, adverse closes or one adverse move in ATRs,
  and a give-back -- all off by default, and the parameter class refuses two at once, so one
  code says which fired.
  The minutes form reads `Dataset.bar_seconds`, UTC epoch seconds converted by unit, never
  `asi8`, whose unit pandas 3 infers. `bracket.early_exit_due` is the one decision,
  `bracket.market_exit_reason` the one order between it and the hold cap, and
  `bracket.flatten_position` the one writer, so **do not fork any of them**. Each is decided at
  a bar close and fills at the next bar's open; on a bar that is two exits, the archetype's own
  rule takes it, then the hold cap, then this. The label rules compare against the bar
  **before** the entry bar, every threshold is in R or ATRs, and the stall counts from the bar
  `bracket.Excursion` last raised its mark on, not from the entry. A setting nothing reads,
  or a count the hold cap always beats, is refused rather than run.
  `docs/nt8-fidelity.md`, "The conditional early exit".
- **The breakeven stop is every archetype's too, and it moves the stop rather than exiting.**
  `bracket.breakeven_level` is the one decision and `tightened_stop` the one ratchet, so **do not
  fork either**. It is decided at a bar close and live from the next bar, measured in R or in ATRs
  read on the bar before the entry bar, on the close or the bar's favourable extreme. The stop
  goes to the entry plus `breakeven_offset_ticks` and never loosens, and a level at or through
  the close is not submitted. InsideBarTrailing moves both lots on the bracketed lot's R. A hit is
  still `EXIT_STOP`, it may run beside an early exit, and an unread setting is refused.
  `docs/nt8-fidelity.md`, "The breakeven stop".
- **The stop tightening with time is every archetype's too, and it moves the stop as the
  breakeven does.** The age stop moves it part of the way from the initial stop to the entry, at
  once at an age in bars or minutes or along a line until then, optionally only while losing;
  the late stop moves it inside the window before the close to the entry, the just-closed bar's
  adverse extreme or ATRs from the close. `bracket.tightening_level` is the one decision and
  `tightened_stop` the one ratchet, so **do not fork either**. The fraction is of the distance
  from the initial stop, not of R, and InsideBarTrailing moves each lot from its own initial stop.
  A hit is still `EXIT_STOP`. `docs/nt8-fidelity.md`, "Tightening the stop with time".

## Structure

- **One sign multiplier `d = ±1`, never two code paths.** Every stop/target/fill/P&L/MAE/MFE
  comparison in `simulate_deadcat`, `resolve_brackets`, `entry_bracket`, `limit_filled` and
  `write_leg` runs through it. `sided()` is the one place that picks which raw OHLC value is
  adverse or favourable, because that is a data selection a sign multiplication cannot express.
  **Do not fork it for a new direction or archetype.** `docs/roadmap.md` §M15.
- **`bracket.py` is the shared bracket engine and `resolve_brackets` its one implementation**,
  called by both the in-position and entry-bar paths. **Do not fork either.** `entry_bracket`
  is likewise the single trigger/stop/risk computation, shared by the `@njit` loop and
  `explain.py`, so the audit trail is by construction the arithmetic under audit.
  `docs/roadmap.md` §M20a.
- **A new archetype writes the entry half only.** `CONTRIBUTING.md` § "Adding an archetype".
- **The loops' parameters travel as `NamedTuple` blobs declared in `bracket.py`** — `Bars`,
  `Costs`, `FillRules`, `OpenTrade`, `Legs`, `Excursion`, `LegExit`, plus one `*Rules` per
  archetype, each carrying an `EarlyExit`, a `Breakeven` and a `StopTightening`. **Do not add a
  loose scalar back to a signature**: ruff's `max-args = 10` is what every loop now sits under,
  and #59 is why. They must also stay in an **importable module** — a blob declared beside its
  loop writes a
  `cache=True` disk cache and then misses it on every run, silently, which costs the parallel
  workers their compile. `docs/roadmap.md` §M20c.
- **`atr_bracket_distance` is the one ATR sizing**, shared by EmaCrossover's stop and both
  InsideBar ports'. Its dollar floor is per contract and converted through `instruments.py`,
  because NQ and MNQ differ 10x in tick value; the ports pass `NO_BRACKET_FLOOR` because their
  C# has none. It sizes the ATR stop only, never the swing stop, and it breaks R comparability
  wherever it binds. `docs/roadmap.md` § "ATR-multiple brackets and the dollar floor".
- **The seven market-context filters live in `sim/filters.py`, not in each signal.** Session
  phase, half-hour slot, regime, volume, compression, trend and higher timeframe are properties
  of the bars rather than of a strategy, so every archetype's signal ends with the one shared
  conjunction and a new one gets them by declaring the fields. **Do not inline the chain back
  into a signal.**
- **One archetype cannot exercise the fill model, and two are not enough either.** Each new
  entry mechanism reaches rules the others made unreachable *by construction*, and `bracket.py`
  inherits whatever is wrong — which is why each archetype earns its own reconciliation.
  `docs/roadmap.md` § "What M15.5 changed".
- **Stop-and-reverse is not supported.** The loop's `in_position` boolean assumes flat-to-flat
  and reversal collides with the one-bar entry lifetime. A deliberate limitation.
- **`EXIT_SIGNAL` is spent by EmaCrossover, EmaPullback, ElasticBand, FailedBreak and
  InsideBarTrailing** — a rule-driven exit with no bracket level, and InsideBarTrailing's is the
  first with C# behind it. A test guards structurally that DeadCatBounce, PullBackAndGo,
  InsideBar and `bracket.py` never produce it, *and* that the others still do, except
  EmaPullback, which it does not check.
- **`ratchet_offset_ticks` is separate from `stop_offset_ticks`**, and `above_series` is not
  `~below_series` — each C# treats its own equality boundary as a pass, so the two overlap at
  `close == ma` rather than partition it. `docs/nt8-fidelity.md`.
- **Every loop sizes its entry per signal, and reads the size at the signal bar.**
  `bracket.Sizing` is every per-leg split a combination can take plus the row each bar takes;
  `bracket.size_legs` copies the signal bar's row into the legs at the fill. **Never read a sizing
  input at the fill bar** -- its close is in the future when the order goes in, and the trade log
  carries only the fill bar, so `annotate` read there is lookahead. EmaPullback's confirmation
  entry reads the bar that submitted its resting order, which is not always the bar before the
  fill. With the confluence size off, and InsideBarTrailing's earliness off, the table is the one
  fixed split. **The trade-log gate runs every loop at its defaults, where both are off**, so it
  checks the fixed split and never a per-signal one. Outside InsideBarTrailing a size
  moves only the dollars; its `-200` gate reads each trade's own quantity, so there it moves
  trades too. `docs/nt8-fidelity.md` §M45 and §M47.
- **A label adds a step on every leg, and a symmetric count stops at one contract per leg.**
  `leg_size_table` moves the total by `legs x step x count` and applies the fixed split, so the
  position keeps its shape; InsideBarTrailing adds to the whole position before its split. The
  floor is a clip, and a symmetric size whose base is already there is **refused** rather than
  run as add-only -- by the parameter class, and by `Grid` before anything runs.
  `docs/nt8-fidelity.md` §M47.
- **The sizing count is not the gating count.** `size_on_*` labels add contracts and narrow no
  entry; `confluence_required` narrows the entry and sizes nothing. The sizing labels read each
  side's own favourable state -- `filters.label_sides` -- where the context filters are
  side-blind masks, so an `UP` trend filter admits shorts in an uptrend. **Regime and volume read
  the archetype's `sizing_thesis`**, so a fade favours a consolidating regime where a breakout
  favours a directional one.
- **`tightened_stop` is the one ratchet, and a trail is a ratchet over a different level.**
  DeadCatBounce's candidate is a lagged bar's adverse extreme, EmaCrossover's is a moving
  average plus a cushion, the breakeven's is the entry, the stop tightening's is a point on the
  way to it or a late level, and InsideBarTrailing's structure trail's is a broken box's
  midpoint; all any of them does with a candidate is refuse to loosen, and a `nan` candidate
  leaves the stop alone. **Do not write a second comparison.**
  EmaCrossover's trail sits *on top of* whichever mode placed the initial stop
  rather than replacing it, so `(use_atr_stop, trail_ma_stop)` is a legal 2x2 instead of a mode
  with a cell where one toggle masks the other. `docs/roadmap.md` § "The build spec's three
  loose ends". EmaPullback's `trail_on_slow` points the same ratchet at the slow average and the
  stop's own offset; `emapullback.trailed_level` picks the series and offset, and the loop is
  unchanged. `docs/nt8-fidelity.md` §M34.
- **Round-number stop avoidance moves only a stop that lands *exactly* on a multiple**, and it
  is refused outright on bars that have not been declared `PriceBasis.RAW` — back-adjustment
  shifts every level, so the rule measures nothing on a merged series while looking fine. The
  default basis is `UNKNOWN` and the refusal is what a caller who never said gets.
- **The confluence count is over the *active* context filters only.** A gate at its everything
  value is absent from `filters.context_gates`, not present as an all-true row: these gates pass
  no mask on a bar they cannot label, so counting an inactive one changes the answer on exactly
  the bars the skip exists for. `REQUIRE_ALL` is the plain conjunction and every other archetype
  stays on it; a count that equals or exceeds the active total raises out of
  `validate_confluence` rather than running a combination the sweep already has.
- **`PullBackAndGoParams`'s defaults reproduce the reconciled configuration, not the
  NinjaScript's** — `PullBackAndGo.cs` leaves seven properties uninitialised in `SetDefaults`.
  `use_vwap` stays off: nothing has checked nqbt's VWAP against `OrderFlowVWAP`.
