---
id: M67
title: "M67 — the recommended cells on Lucid's corrected rules and MyFundedFutures, flat by each firm's closing time"
archetypes: [InsideBarTrailing, OpeningRange]
issues: [440]
gates: []
outcome: mixed
verdict: >-
  Flat by 16:45 ET for Lucid and 16:10 ET for MyFundedFutures, InsideBarTrailing's midday cell still leads and LucidFlex 50K is still its account: a median +$8,292 in 36 trading days, and the only one of nine accounts where all 20 configurations stay ahead. MFF Builder 50K is second at +$5,967, and ahead on the seven configurations that pair an `error_margin` of 0.1 with a trailing multiplier of 5. Closing early barely moves this cell's typical configuration and costs OpeningRange's about $530 on either account. Both cells' nets fall in two groups, so a small rule change can move a median by thousands of dollars.
---

# M67 — the recommended cells on Lucid's corrected rules and MyFundedFutures, flat by each firm's closing time

**What has changed, stated first.** No new sweep, condition or archetype. Lucid's presets were corrected and MyFundedFutures' three 50K accounts added on 2026-12-29, and `tools/campaign_propaccount.py --flat-by` now closes every trade by a firm's own closing time. This is the first read of either.

## In plain terms

Lucid closes positions at 16:45 New York time and MyFundedFutures at 16:10, while the backtest holds to about 17:00. So the two midday cells [`README.md`](README.md) recommends were run again, closing on time, through both firms' current rules. **InsideBarTrailing on LucidFlex 50K is still the best pairing, with MyFundedFutures' Builder 50K close behind.** OpeningRange is still the weaker cell.

## What was run

The same two cells as [§M51](m51-prop-payback-timing.md): the top 20 configurations by selection-window profit factor, on MNQ at 5 minutes under `phase=MIDDAY`, InsideBarTrailing `--variant trailing` at 6 contracts and OpeningRange `--variant "window=30m stop=opposite target=R"` at 4. The holdout is 13 May 2024 to 18 September 2026, 613 trading days. Each cell ran flat by 16:10 through the three MyFundedFutures 50K accounts, flat by 16:45 through the six Lucid accounts, and at the backtest's own flatten through all nine.

```bash
uv run tools/campaign_propaccount.py --strategy InsideBarTrailing --variant trailing --stratum phase=MIDDAY --resolution 5 --flat-by 16:45 --preset "LucidFlex 50K Evaluation+Funded"
```

Every row reproduced its stored trades before anything was flattened early, no trade was over a size limit, and no exit falls after the firm's time.

## InsideBarTrailing: LucidFlex 50K, then Builder 50K

Medians over the cell's 20 configurations, flat by the firm's time. "Net > 0" is the share still ahead at the end of the holdout, and the last column is the median net at the 17:00 flatten.

| account           | net         | net > 0 | days to pay back | attempts | passes | net at 17:00 |
| ----------------- | ----------- | ------: | ---------------: | -------: | -----: | ------------ |
| LucidFlex 50K     | **+$8,292** |    100% |               36 |       33 |    6.5 | +$7,935      |
| MFF Builder 50K   | +$5,967     |     90% |             38.5 |       31 |      8 | +$4,514      |
| MFF Pro 50K       | +$3,847     |     90% |               42 |     34.5 |     10 | +$3,530      |
| LucidPro 50K      | +$3,687     |     85% |               41 |       31 |      8 | +$3,821      |
| LucidPro 150K     | +$2,307     |     75% |            531.5 |        8 |      3 | +$2,875      |
| LucidDaily 50K    | +$1,558     |     85% |               38 |       39 |      8 | +$902        |
| LucidFlex 150K    | −$775       |     30% |            never |        6 |      2 | −$285        |
| LucidDaily 150K   | −$1,691     |     20% |            never |      6.5 |      3 | −$1,691      |
| MFF Rapid EOD 50K | −$1,703     |     30% |               39 |     17.5 |      4 | −$1,628      |

- **LucidFlex 50K is the only account where every configuration stays ahead**, the least of them by $1,054.
- **It beats Builder 50K on 13 of the 20.** The seven it loses are exactly the ones pairing an `error_margin` of 0.1 with a trailing multiplier of 5, which make $1,054 to $4,067 on LucidFlex and $1,826 to $6,469 on Builder.
- **The port's configuration makes +$8,048 on LucidFlex 50K**, paid back in 38 trading days. On Builder 50K it makes the most of the twenty, +$7,499, but takes 386 days.
- **The best row on LucidFlex 50K is that configuration at an `ema_period` of 22 and a 0.5 split**, +$11,065 in 33 days at a held-out profit factor of 1.359. It was picked after reading the holdout, so it is a candidate and not a reason to change the port.
- **Rapid EOD pays back and then loses it**: 85% of configurations are ahead at some point and 30% at the end.

## Closing early barely moves InsideBarTrailing and costs OpeningRange

Compared one configuration at a time, rather than median against median, closing on time changes InsideBarTrailing's net by a median −$155 on LucidFlex 50K, with 8 of 20 better, and −$80 on Builder 50K, with 10 of 20 better. A single configuration can still move by $2,000 to $5,000 either way. Its median held-out profit factor goes from 1.358 at 17:00 to 1.345 at 16:45 and 1.374 at 16:10.

OpeningRange loses more, because about 60% of its legs are closed by the clock against about 26% of InsideBarTrailing's. Its median profit factor goes from 1.181 to 1.165 and 1.154. Closing early costs 17 of its 20 configurations on LucidFlex 50K, a median −$528, and all 20 on Builder 50K, a median −$546.

| account           | OpeningRange net | net > 0 | days to pay back | net at 17:00 |
| ----------------- | ---------------- | ------: | ---------------: | ------------ |
| LucidFlex 50K     | **+$3,791**      |     75% |            229.5 | +$6,326      |
| LucidFlex 150K    | +$2,173          |     85% |              248 | +$1,035      |
| MFF Builder 50K   | +$2,100          |     85% |               70 | +$2,866      |
| LucidPro 50K      | +$1,715          |     85% |            478.5 | +$2,029      |
| LucidPro 150K     | −$369            |     45% |              538 | +$1,463      |
| LucidDaily 150K   | −$616            |     30% |              534 | −$1,533      |
| MFF Rapid EOD 50K | −$2,271          |      0% |              234 | −$1,958      |
| LucidDaily 50K    | −$2,711          |      5% |            never | −$3,254      |
| MFF Pro 50K       | −$2,995          |      0% |              234 | −$1,847      |

## The medians are less steady than they look

**On LucidFlex 50K the configurations fall in two groups with a gap between them, and the median sits near its edge.** Flat by 16:45, eight of InsideBarTrailing's make $1,054 to $4,067 and twelve make $7,733 to $11,065. OpeningRange's split ten and ten, either side of a gap from $1,878 to $5,703, so its +$3,791 median is a figure no configuration came near. Which group a configuration lands in depends on the day its funded accounts open, so a rule that delays one pass can move it thousands of dollars.

The same trades at the 17:00 flatten, through LucidFlex 50K as it was and as it is:

| rules                                 | InsideBarTrailing | OpeningRange |
| ------------------------------------- | ----------------: | -----------: |
| before the correction                 |           +$8,956 |      +$2,472 |
| new fees, consistency still at 50%    |           +$8,247 |      +$1,920 |
| new fees and the 40% consistency rule |           +$7,935 |      +$6,326 |

The first row is what [§M61](m61-registry-resweep-fill-fixes.md) measured. **A stricter rule tripling OpeningRange's median is timing and not an improvement**: more of its configurations moved into the upper group, while its worst three fell from about −$1,800 to about −$4,100. So read the share still ahead and the worst configuration beside any median here.

## What this settles

- **InsideBarTrailing's midday cell on LucidFlex 50K stays the recommendation**, on the rules Lucid sells today and flat by its closing time.
- **MyFundedFutures' Builder 50K is the second account.** Its Pro 50K also pays, and its Rapid EOD 50K should be left alone.
- **No 150K account is worth buying for this cell.** LucidPro's is the only one ahead at the median, after about 530 trading days.

## What this cannot say

- **The shortlists were chosen at the 17:00 flatten.** This says what those configurations keep under an earlier close, not which are best under one.
- **The port does not close early yet.** `InsideBarTrailing.cs` flattens at the session close, so it has to be set to the firm's time before it trades either firm's account.
- **The two cells were picked after their holdout had been read**, and the 20 configurations share most of their trades, so they are not 20 separate confirmations.
- **Days to pay back is a best case**, with every payout taken in full on the first day it is allowed. Lucid's fees come from a third-party tracker (`docs/roadmap.md`).
