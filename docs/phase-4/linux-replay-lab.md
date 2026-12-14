# Airflow backfill · public execution log

English · [한국어](linux-replay-lab.ko.md)

<a name="부분-복구-실제-결과"></a>

### Partial recovery results

The EC2 output showed six successes in the first seven attempts. December 4 failed at the `archive` step (`attempt_id=4`). Rerunning only the failed day added successful attempt 8 for December 4 and retained its failure record. The other six dates had no new attempts, and all six result checksums matched before and after recovery. The latest successful results covered all seven dates at 24 hours each, for **168 hours** in total.

<a name="24개월-실행-결과와-11월-복구"></a>

## Twenty-four-month run and November recovery

The backfill processed **730 local operating days and 17,520 hours** from December 2024 through November 2026. A database count showed that the first run for the final month had loaded no November rows. Rerunning November alone completed the month. The final counts showed zero failed and zero pending dates.

<a name="ec2-최종-저장-확인"></a>

## Final EC2 dataset freeze

The freeze saved 17,470 common eligible hours, 8,675 final-training hours and 8,735 final-test hours. The preview and committed run matched on row counts and file verification values. [Phase 4 report](phase-4-report.md)
