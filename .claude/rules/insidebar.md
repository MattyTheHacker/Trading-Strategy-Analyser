---
paths:
  - "nqbt/sim/insidebar.py"
  - "nqbt/sim/insidebartrailing.py"
  - "tests/test_insidebar_sim.py"
  - "tests/test_insidebartrailing_sim.py"
---

# InsideBar and InsideBarTrailing

The rules every strategy shares are in `.claude/rules/simulator.md`.

- **The shared boolean MA grid is the wrong boundary for InsideBar**, whose C# tests positively
  so equality *fails*. It reads the raw values instead, which is what `needs_ma_values` buys.
- **The split-lot model sits beside `bracket.py`, not inside it.** `InsideBarTrailing`'s two
  lots resolve through `resolve_brackets` one at a time with the other legs masked out, so the
  engine takes one stop for the whole position exactly as it always has. Deliberate: the
  abstraction gets extracted when a second archetype needs it. `docs/roadmap.md` §M23.
- **A trailing stop is not the ratchet.** It follows the high-water mark by a fixed distance;
  the ratchet moves to a lagged bar's extreme. **It advances within its entry bar and at the
  close of every bar after**, which is two cadences and not one — a uniform within-bar rule
  costs 5.8 points of agreement. `docs/nt8-fidelity.md` §M23.
- **InsideBarTrailing's structure trail replaces that trail on the runner; it does not sit
  beside it.** With `structure_trail_bars` on, the runner starts at the same distance from the
  fill and then moves only at a close strictly beyond the last N bars, to their midpoint less a
  cushion in the signal bar's ATR. It has **no entry-bar advance** — that belongs to
  `SetTrailStop`, which a port of this mode never calls. `structure_level` is the one decision
  and `tightened_stop` the ratchet. Off by default, and `TIER1_ONLY` when on.
  `docs/nt8-fidelity.md`, "Trailing to structure".
- **A C# guard clause belongs to its method, not to the branch below it.** `if (pnl > -200)
  return;` at the top of `OnPositionUpdate` gates InsideBarTrailing's *trend violation* as well
  as the dead max-loss check under it; reading it as the max-loss branch's own fired the exit
  340 times against NT8's 12. It is a **currency** amount, so it goes through `instruments.py`.
  `docs/nt8-fidelity.md` §M23.
- **An exit submitted from `OnPositionUpdate` is part of the triggering fill**, taking its bar
  and its price — not a market order at the next bar's open, which is §M18's rule for an exit
  decided in `OnBarUpdate`. Two different `EXIT_SIGNAL` semantics, and the archetype says which.
  `docs/nt8-fidelity.md` §M23.
