---
paths:
  - "nqbt/sim/crossover.py"
  - "nqbt/sim/emapullback.py"
  - "tests/test_crossover_sim.py"
  - "tests/test_emapullback_sim.py"
---

# EmaCrossover and EmaPullback

The rules every strategy shares are in `.claude/rules/simulator.md`.

- **EmaPullback's confirmation entry is its own entry loop, not a mode of `simulate_crossover`.**
  That loop has no trigger price and is EmaCrossover's control too; OpeningRange's takes one side
  per combination, and EmaPullback reads its side per bar. `simulate_confirmation` holds the
  pending order only; the fill test is `bracket.stop_entry_fill`, which OpeningRange's stop
  entries share, and **the bracket is computed from the trigger**, so its R is not the market
  entry's. It submits only when flat at the close and refuses an entry on the other side of an
  order still working. `docs/nt8-fidelity.md` §M39.
- **A pending market exit admits an entry on the other side only.** `simulate_crossover` lets a
  signal on the bar an exit is decided reopen at the open that exit fills at, which is
  EmaCrossover's flip, and refuses one on the same side, because the position is still open when
  it is submitted and `EntriesPerDirection = 1` ignores it (#393). It binds under the hold cap and
  the early exit, never the flip. `docs/nt8-fidelity.md` §M39.
