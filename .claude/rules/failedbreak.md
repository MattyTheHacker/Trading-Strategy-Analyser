---
paths:
  - "nqbt/sim/failedbreak.py"
  - "tests/test_failedbreak_sim.py"
---

# FailedBreak

The rules every strategy shares are in `.claude/rules/simulator.md`.

- **FailedBreak's prices are all fixed at its signal bar, and a drawn bar carries them.** A bar
  that is not a sweep has no extreme to stop behind, so `geometry_of` moves a real signal's
  extreme, level and targets to each drawn bar by the two closes' distance, paired by minute of
  session in time order. **`legs(signal=...)` therefore refuses a mask that is neither inside the
  real signal nor matched to it minute by minute**, where every other archetype takes any mask.
  Its signal cap counts signals rather than fills, or the draw trades far more often than the
  rule. `docs/nt8-fidelity.md` §M66.
