# Phase 6 · Versioned forecasts and evaluations

English · [한국어](phase-6-report.ko.md)

**Phase 6 is complete.** The replay traces an ISO-NE day-ahead forecast to its source and preserves both the original prediction and its initial evaluation when actuals change. The implementation ran on Windows, Claude Code reproduced it independently, and the operator confirmed the same result on EC2.

<a name="예측값과-점수를-따로-기록한-이유"></a>

## Why store predictions and evaluations separately?

A forecast available at noon records the decision made at that time. Revised actuals can rescore the same prediction. PostgreSQL links the forecast to its source and code version, and each evaluation to an actual-data version and evaluation cutoff. These links explain why a score changed and allow future candidates to use the same actuals. [Data model](../phase-9/implemented-system.md#physical-erd-for-forecasts-and-evaluations)

<a name="실제-실습-결과"></a>

## Controlled revision results

For January 15, 2026, the first run stored 24 hourly official forecasts. An identical rerun inserted zero rows. The experiment added 100 MW to the first actual as a **synthetic revision**. Local and EC2 results agreed.

| Measure | Initial evaluation | After synthetic revision |
| --- | ---: | ---: |
| Evaluated hours | 24 | 24 |
| First-hour prediction (MW) | 11,610 | 11,610 |
| First-hour actual (MW) | 11,443.96 | 11,543.96 |
| First-hour absolute error (MW) | 166.04 | 66.04 |
| Daily MAE (MW) | 650.65 | 646.49 |

The 4.17 MW difference in daily MAE came from changing one actual. Repeating the revised evaluation inserted zero rows. The original forecast and evaluation remained queryable.

<a name="독립-검토에서-반영한-사항"></a>

## Changes after independent review

Each cutoff has an evaluation record. For score comparisons, the query selects the latest cutoff for the same forecast run, actual snapshot, evaluation code and kind. When several forecast runs cover a date, the run ID selects the intended one. A Windows PostgreSQL test grouped three cutoff records into two actual snapshots and linked 24 evaluation rows only to the specified forecast run. All 21 unit tests passed. Both changes were verified on Windows.

<a name="범위와-다음-단계"></a>

## Scope and next steps

The EC2 demonstration covered one archived ordinary day. The current full-day replay rejects a real autumn transition day with one missing official forecast. A synthetic case verified that both local 01:00 hours map to different UTC keys. Phase 5 retained the official forecast. Phase 7 tested detection, targeted recovery and duplicate-free retries. [Recovery tests](../phase-7/phase-7-report.md)
