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

create temporary table december_audit (
    operating_date date primary key,
    raw_sha256 text not null check (raw_sha256 ~ '^[0-9a-f]{64}$'),
    forecast_hours integer not null check (forecast_hours = 24),
    created_at timestamptz not null,
    available_by timestamptz not null,
    market_notice_id integer not null,
    evidence_status text not null
);

-- The transfer package replaces this line with the reviewed audit CSV via COPY.
-- EMBED DECEMBER AUDIT CSV

create temporary table december_evidence as
select
    a.operating_date, h.target_time_utc, a.raw_sha256, a.available_by,
    'docs/phase-4/iso-ne-december-availability-audit.csv#' || a.operating_date ||
    ' (ISO-NE market results notice ' || a.market_notice_id || ')' as evidence_ref
from december_audit as a
join phase3_raw.iso_chart as c using (operating_date, raw_sha256)
cross join lateral jsonb_array_elements(c.payload -> 0 -> 'data' -> 'priorDay') as f(row)
join phase3_sample.operating_hours as h
  on h.operating_date = a.operating_date
 and h.target_time_utc = (f.row ->> 'BeginDate')::timestamptz
where a.evidence_status = 'schedule_bound_candidate'
  and a.operating_date between date '2024-12-02' and date '2024-12-31'
  and a.available_by = ((a.operating_date - 1 + time '10:30') at time zone 'America/New_York')
  and a.available_by <= h.forecast_origin
  and a.created_at >= ((a.operating_date - 1)::timestamp at time zone 'America/New_York')
  and a.created_at <= a.available_by
  and (f.row ->> 'CreationDate')::timestamptz = a.created_at
  and f.row ->> 'Mw' is not null;

do $check$
begin
    if (select count(*) from december_audit) <> 31 or
       (select count(*) from december_evidence) <> 720 or
       (select count(distinct (operating_date, target_time_utc)) from december_evidence) <> 720 or
       (select count(distinct operating_date) from december_evidence) <> 30 then
        raise exception 'Expected all 31 audited dates and exactly 720 eligible hours across 30 matching raw hashes';
    end if;
end
$check$;

select 'before' as stage, forecast_status, count(*) as hours
from phase3_sample.forecast_inputs where operating_date between date '2024-12-01' and date '2024-12-31'
group by forecast_status order by forecast_status;

insert into phase3_raw.iso_forecast_availability
    (operating_date, target_time_utc, raw_sha256, available_by, basis, evidence_ref)
select operating_date, target_time_utc, raw_sha256, available_by, 'schedule_bound', evidence_ref
from december_evidence
on conflict do nothing;

select 'after' as stage, forecast_status, count(*) as hours
from phase3_sample.forecast_inputs where operating_date between date '2024-12-01' and date '2024-12-31'
group by forecast_status order by forecast_status;

select split_name, count(*) filter (where is_common_training_row) as training_candidate_hours
from phase3_sample.training_labels where operating_date between date '2024-12-01' and date '2024-12-31'
group by split_name order by split_name;

\if :apply_changes
  commit;
\else
  rollback;
\endif
