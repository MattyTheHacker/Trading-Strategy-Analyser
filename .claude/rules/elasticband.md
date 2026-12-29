---
paths:
  - "nqbt/sim/elasticband.py"
  - "tests/test_elasticband_sim.py"
---

# ElasticBand

The rules every strategy shares are in `.claude/rules/simulator.md`.

- **ElasticBand's signal-bar requirements are strict on both sides, and that deliberately does
  not inherit the ported archetypes' boundaries.** `PullBackAndGo.cs` and `DeadCatBounce.cs`
  disagree about equality — `Close[1] >= Open[1]` for green against `Close[1] < Open[1]` for red —
  because each mirrors its own C#. This archetype has none, so a doji passes no shape on either
  side and a zero-range bar passes no rejection depth: one sign multiplier means the long and short
  arms have to be the same rule. `docs/nt8-fidelity.md` §M26.5.
- **ElasticBand's two entry triggers are the same rules read one bar apart, and three reads have
  to move together.** Under `TRIGGER_RECOVERY` the signal bar is *inside* the band, so
  `min_bars_outside` counts the run ending at `i-1`, the `STOP_EXCURSION` level and
  `exit_on_invalidation`'s reference both read `lagged(extremes, 1)`, and `max_entry_std` gates
  the bar the run ended on. **Two of those fail silently if missed**: `run_extreme` is `nan`
  inside the band, a `nan` stop makes the risk check false and *declines the entry*, and a `nan`
  comparison never fires the invalidation exit — so a forgotten lag deletes every excursion-stop
  trade and one whole exit reason without an error. `docs/nt8-fidelity.md` §M26.6.
- **A recovery close exactly on the basis passes on neither side**, which is why
  `returned_inside` carries `stretch != 0.0` rather than leaning on `fade_direction` — that
  assigns a stretch of exactly zero to the **short** side, so without the clause a recovery all
  the way to the mean would be a short entry and never a long one. Same rule as the doji's under
  `signal_shape`: one sign multiplier means the two arms have to be the same rule.
  `docs/nt8-fidelity.md` §M26.6.
- **ElasticBand's band stop is measured *past* `entry_std`, never at an absolute number of
  standard deviations.** `entry_std` is a swept axis, so a fixed 3σ level sits inside the entry
  threshold wherever that axis reaches 3.0 and the minimum-risk check then declines the whole
  cell; `band_stop_std` is the distance beyond wherever the entry was taken, which is what makes
  cells cut by it comparable. It takes **no dollar floor**, because only a distance is floored,
  and **no tick offset**, because `stop_offset_ticks` exists for levels the market traded at and
  a band level is a statistic about the bars. It is also the one stop here that needs no lag
  under `TRIGGER_RECOVERY`: the basis and the dispersion are defined on every bar, where
  `run_extreme` is `nan` inside the band. `docs/nt8-fidelity.md` §M26.8.
- **ElasticBand's inverted signal flips the side and never the bars.** Every signal rule reads
  `fade_direction`, so an `invert_signal` arm signals on its fade's bars and `trade_long` names
  the side traded; the legs read `trade_direction`. **Four exit reads follow the side, and two
  fail silently if they do not**: `run_extreme` read off the fade's side puts the excursion stop
  beyond the fill and *declines every entry*, and an R target capped at the basis sits behind it.
  The band stop moves back inside the threshold, and a stretch target is measured past the
  signal bar's own close rather than past `entry_std`, which a close is often already beyond.
  Under the recovery trigger the inverted excursion stop and invalidation exit read a base the
  close has often already passed. `docs/nt8-fidelity.md` §M26.7.
- **ElasticBand's band lag moves the band and never the close**: `against_lagged_band`
  measures each bar's own close against the lagged band, so do not lag the stretch series
  itself. `docs/nt8-fidelity.md` §M26.
