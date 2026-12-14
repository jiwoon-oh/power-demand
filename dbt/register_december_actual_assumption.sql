\set ON_ERROR_STOP on
\if :{?apply_changes}
\else
  \set apply_changes false
\endif
begin;

do $guard$
begin
    if current_database() <> 'grid_phase4_december' then
        raise exception 'Run this only in grid_phase4_december';
    end if;
    if not pg_try_advisory_xact_lock(hashtext('grid-phase4-replay')) then
        raise exception 'A replay is running in this database';
    end if;
end
$guard$;

-- Use the forecast evidence only to identify the previously audited raw snapshot.
-- Actual publication time remains unknown.
create temporary table december_actual_candidates as
with versions as (
    select operating_date, target_time_utc, raw_sha256, actual_status,
           count(*) over (partition by operating_date, target_time_utc) as version_count
    from phase3_sample.int_iso_ne_actual_hourly
    where operating_date between date '2024-12-02' and date '2024-12-31'
)
select a.operating_date, a.target_time_utc, a.raw_sha256
from versions as a
join phase3_raw.iso_forecast_availability as f using (operating_date, target_time_utc, raw_sha256)
where a.version_count = 1 and a.actual_status = 'complete'
  and f.basis = 'schedule_bound'
  and starts_with(f.evidence_ref, 'docs/phase-4/iso-ne-december-availability-audit.csv#');

do $guard$
begin
    if (select count(*) from december_actual_candidates) <> 720 or
       (select count(distinct operating_date) from december_actual_candidates) <> 30 or
       exists (select operating_date from december_actual_candidates
               group by operating_date having count(*) <> 24) then
        raise exception 'Expected 30 audited days with exactly one complete actual version for every hour';
    end if;
end
$guard$;

select 'before' as stage, split_name, actual_status, count(*) as hours,
       count(*) filter (where is_common_training_row) as training_candidates
from phase3_sample.training_labels
where operating_date between date '2024-12-01' and date '2024-12-31'
group by split_name, actual_status order by split_name, actual_status;

insert into phase3_raw.iso_actual_availability
    (operating_date, target_time_utc, raw_sha256, basis, evidence_ref)
select operating_date, target_time_utc, raw_sha256, 'assumed_48h',
       'docs/phase-4/linux-replay-lab.md#12월-실측-48시간-가정-미리보기'
from december_actual_candidates
on conflict do nothing;

select 'after' as stage, split_name, actual_status, count(*) as hours,
       count(*) filter (where is_common_training_row) as training_candidates
from phase3_sample.training_labels
where operating_date between date '2024-12-01' and date '2024-12-31'
group by split_name, actual_status order by split_name, actual_status;

\if :apply_changes
  commit;
\else
  rollback;
\endif
