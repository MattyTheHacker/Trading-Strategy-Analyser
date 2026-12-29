---
paths:
  - "nqbt/sim/openingrange.py"
  - "nqbt/sim/squeeze.py"
  - "tests/test_openingrange_sim.py"
  - "tests/test_squeeze_sim.py"
---

# OpeningRange and SqueezeBreakout

The two share one loop. The rules every strategy shares are in `.claude/rules/simulator.md`.

- **For a trigger that is a *level*, NT8's refusal of a stop entry at or through the market binds
  constantly rather than rarely.** After a break most bars close past the range extreme, so
  OpeningRange's order is refused on them; `entry_offset_ticks` defaults to **1**, because at 0 a
  bar closing exactly on the extreme can never submit at all. `docs/nt8-fidelity.md` §M28.
- **A trigger that is a *level* rests for the whole session; one computed from the signal bar
  does not.** Resubmitting an unchanged trigger at every bar close is route 3 of
  `docs/roadmap.md` § "Order lifetime in NT8", and in Tier 1 that is identical to a GTC order
  rather than an approximation of one — the fill test is the same per-bar OHLC comparison.
  OpeningRange is the only archetype with one. Three things follow, and none of them is optional:
  its signal is **dense** (about a third of all bars), so `allocate_output`'s signal-count bound
  over-allocates by three orders of magnitude and `entry_bound` sizes the output from the
  per-session cap instead; the **matched random-entry null cannot be drawn on the unfiltered
  signal**, so `randomentry` refuses it below `MIN_DRAW_FREEDOM` rather than returning the
  observation (a context filter that thins the signal restores it); and the loop re-checks
  `armed` itself rather than trusting the signal, because the null arm substitutes it.
  `docs/findings/m28-1-openingrange-swept.md`.
- **OpeningRange computes its whole bracket from the trigger, never from the fill**, because the
  trigger is the only price known when the order is submitted. A gapped fill is worse than
  planned and its R is measured against the plan — DeadCatBounce's rule, shared deliberately.
- **OpeningRange's four entry modes are three properties combined, and only the limit entries are
  new fill code.** Breakout, fade, retest and rejection differ in which extreme they rest at,
  whether they wait for a break — one per-session `bool`, reset at the session boundary — and
  whether the order is a stop or a limit. So `ORB_OPPOSITE_EXTREME_ENTRIES`, `ORB_BREAK_ENTRIES`
  and `ORB_LIMIT_ENTRIES` are membership tests rather than a comparison per mode, and
  `entry_level` and `break_confirmed` are both sided through `bracket.sided`. **Do not fork the
  loop for a mode.** The registry's **only limit entries** are both here: they fill at their
  price or the nearest one the bar traded, do not fill on a touch, and **take no slippage** —
  three rules that already existed for exits, measured on entries by #454. They read
  `bracket.limit_filled` and `bracket.limit_fill_price` at `-direction`, because the limit is
  favourable from the other side. `docs/nt8-fidelity.md` §M28.2 and §M28.6.
- **A narrow bracket on a limit entry measures `ambiguity_policy`, not the strategy.** The
  nearest-to-open rule is unfitted where an entry fills inside the ambiguous bar, and the sign of
  its error follows the order type: a stop entry fills with the open on the stop's side and a
  limit entry with the open on the target's side, so on the same bars the fade lands at the
  worst-case end of the band and the rejection at the best-case end. Every profitable cell of the
  rejection's 245,760-combination campaign is one where the assumption decides the trade. **Read
  `ambiguous_share` before believing any OpeningRange number**, and treat a bracket narrower than
  a one-minute bar as unmeasurable rather than as a result — §M28.4's minute-bar pass cannot
  settle it. `docs/findings/m28-7-rejection-swept.md`.
- **A marketable limit entry is not sent, and that is the archetype's rule, not NT8's.** NT8
  refuses a stop entry at or through the market (§M18) but takes a buy limit at or above the
  close and fills it by the shared limit rule (#454). `submittable` holds it back so a limit
  entry never enters at a price the market has already left, and a port has to guard
  `EnterLongLimit` on `Close[0]` to match. **Do not drop the guard as an NT8 refusal** -- it is a
  choice, and dropping it changes which trades exist. `docs/nt8-fidelity.md` §M28.2.
- **A fade and a rejection cannot take `ORB_STOP_OPPOSITE`, and the params class raises rather
  than sweep it.** Their entry level *is* that extreme, so the stop would be the fraction stop
  at a fraction of zero — a silent duplicate of the kind `dead_axes` cannot see.
  `ORB_STOP_FRACTION` at `1.0` reproduces `ORB_STOP_OPPOSITE` **exactly**, offset included,
  which is what makes the axis contain the only stop that passed §M28.1's gate 1 rather than
  run beside it.
- **OpeningRange caps entries per session, counted on fills.** FailedBreak caps signals instead,
  SqueezeBreakout caps a latch at one fill, and every other loop re-enters as soon as it is flat;
  `max_entries_per_session` defaults to 1, which is the one-shot form every published
  opening-range result measures. `docs/findings/m28-opening-range-spec.md`, item 4.
- **SqueezeBreakout runs OpeningRange's loop with one level row per bar, not a loop of its own.**
  Its level is a rolling window's extreme, so it moves as the window rolls and is re-read at every
  close rather than resting; `squeeze_levels` passes `session_id = arange(n)`, the breakout mode,
  the per-session cap off and no follow-through, and the per-session reset firing on every bar is
  inert under those. **Do not fork the loop for it, and do not read `session_id` as a session
  anywhere new** -- for this caller it is a bar. Its signal leaves the null over bars room to draw,
  and `entry_bound` sizes the output from bars that could fill. `docs/nt8-fidelity.md` §M19.2.
  **Under `latch_bars` a latch's bars share its release bar's row instead**, which holds the window
  frozen at the bar before, and the cap is 1, so a fill ends the latch; every other bar keeps its
  own row. `entry_bound` reads levels through `session_id` for that reason.
  `docs/nt8-fidelity.md`, "The latched squeeze".
