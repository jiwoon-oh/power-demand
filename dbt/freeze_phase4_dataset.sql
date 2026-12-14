\set ON_ERROR_STOP on
\if :{?apply_changes}
\else
  \set apply_changes false
\endif
begin isolation level repeatable read;
set local time zone 'UTC';

do $guard$
begin
    if current_database() <> 'grid_phase4_december' then
        raise exception 'Run this only in the 24-month backfill database grid_phase4_december';
    end if;
    if not pg_try_advisory_xact_lock(hashtext('grid-phase4-replay')) then
        raise exception 'Wait for the backfill to finish';
    end if;
end
$guard$;

create temp table availability_audit (
    operating_date date primary key, raw_sha256 text not null check (raw_sha256 ~ '^[0-9a-f]{64}$'),
    expected_hours integer not null, forecast_hours integer not null, proposed_available_by timestamptz,
    notice_ids text not null, exception_notice_id text, decision_basis text not null,
    manual_revision integer not null, notice_feed_sha256 text not null
);

-- EMBED 24 MONTH AUDIT CSV

do $guard$
begin
    if (select count(*) from availability_audit) <> 730 or
       (select sum(expected_hours) from availability_audit) <> 17520 or
       exists (select 1 from availability_audit a left join phase4.latest_success s using (operating_date)
               where a.operating_date not between date '2024-12-01' and date '2026-11-30'
                  or (s.input_files ->> ('iso-ne-' || to_char(a.operating_date, 'YYYY-MM-DD') || '-chart'))
                      is distinct from a.raw_sha256
                  or jsonb_array_length(s.result->'forecast_inputs') is distinct from a.expected_hours) then
        raise exception 'The successful backfill does not match the approved dates, raw hashes and hour counts';
    end if;
end
$guard$;

create temp table approved_actual as
select a.operating_date, a.target_time_utc, a.raw_sha256, a.actual_mw
from phase3_sample.int_iso_ne_actual_hourly a join availability_audit m using (operating_date, raw_sha256)
where a.actual_status = 'complete';

create temp table approved_forecast as
select m.operating_date, m.raw_sha256, h.target_time_utc, m.proposed_available_by,
       'docs/phase-4/iso-ne-availability-audit.csv#' || m.operating_date || ' ' || m.decision_basis as evidence_ref
from availability_audit m join phase3_raw.iso_chart c using (operating_date, raw_sha256)
cross join lateral jsonb_array_elements(c.payload -> 0 -> 'data' -> 'priorDay') as f(reading)
join phase3_sample.operating_hours h on h.operating_date = m.operating_date
    and h.target_time_utc = (f.reading->>'BeginDate')::timestamptz
where m.proposed_available_by <= h.forecast_origin
  and (f.reading->>'CreationDate')::timestamptz between
      ((m.operating_date - 1)::timestamp at time zone 'America/New_York') and m.proposed_available_by
  and f.reading->>'Mw' is not null;

do $guard$
begin
    if (select count(*) from approved_actual) <> 17520 or
       (select count(distinct (operating_date, target_time_utc)) from approved_actual) <> 17520 or
       (select count(*) from phase3_sample.int_iso_ne_actual_hourly a
        join availability_audit m using (operating_date)) <> 17520 then
        raise exception 'An incomplete or additional stored actual version requires review before freeze';
    end if;
    if (select count(*) from approved_forecast) <>
       (select sum(forecast_hours) from availability_audit where proposed_available_by is not null) or
       exists (select 1 from approved_forecast group by operating_date, target_time_utc having count(*) > 1) then
        raise exception 'Forecast evidence does not match the audited raw data';
    end if;
end
$guard$;

insert into phase3_raw.iso_forecast_availability
    (operating_date, target_time_utc, raw_sha256, available_by, basis, evidence_ref)
select operating_date, target_time_utc, raw_sha256, proposed_available_by, 'schedule_bound', evidence_ref
from approved_forecast on conflict do nothing;

insert into phase3_raw.iso_actual_availability
    (operating_date, target_time_utc, raw_sha256, basis, evidence_ref)
select operating_date, target_time_utc, raw_sha256, 'assumed_48h',
       'docs/phase-4/execution-plan.md#phase-5-데이터-고정'
from approved_actual on conflict do nothing;

create schema phase4_model_input;

create table phase4_model_input.audit as select * from availability_audit;

create table phase4_model_input.calendar as
select f.*,
       extract(hour from f.target_time_local)::int as local_hour,
       extract(isodow from f.target_time_local)::int as local_iso_weekday,
       extract(month from f.target_time_local)::int as local_month,
       case when f.operating_date < date '2025-06-01' then 'initial_training'
            when f.operating_date < date '2025-09-01' then 'validation_1'
            when f.operating_date < date '2025-12-01' then 'validation_2'
            else 'final_test' end as data_partition,
       a.raw_sha256 as evaluation_actual_sha256, a.actual_mw as evaluation_actual_mw,
       e.basis as evaluation_actual_basis, e.published_at as evaluation_actual_published_at,
       greatest(f.interval_end_utc + interval '48 hours', e.published_at) as evaluation_actual_available_by,
       case when f.forecast_status = 'missing_forecast' then 'missing_forecast'
            when m.proposed_available_by is null and f.official_availability_basis is distinct from 'published'
                then m.decision_basis
            when f.forecast_status <> 'selected' or f.official_available_by is null
                or f.official_available_by > f.forecast_origin
                then 'ineligible_forecast'
            when f.weather_status <> 'selected' or f.weather_available_by is null
                or f.weather_available_by > f.forecast_origin
                then 'ineligible_weather'
            when e.basis is null or greatest(f.interval_end_utc + interval '48 hours', e.published_at) > transaction_timestamp()
                then 'ineligible_evaluation_actual'
            else 'included' end as evaluation_status
from phase3_sample.forecast_inputs f join availability_audit m using (operating_date)
join approved_actual a using (operating_date, target_time_utc)
left join phase3_raw.iso_actual_availability e
    on e.operating_date = a.operating_date and e.target_time_utc = a.target_time_utc and e.raw_sha256 = a.raw_sha256;

alter table phase4_model_input.calendar add primary key (region, target_time_utc);

create table phase4_model_input.training_rows as
select l.split_name, l.training_cutoff_utc, f.region, f.operating_date, f.target_time_utc,
       f.forecast_origin, f.local_hour, f.local_iso_weekday, f.local_month,
       f.official_forecast_mw, f.official_raw_sha256, f.official_available_by, f.official_availability_basis,
       f.boston_temperature_c, f.hartford_temperature_c, f.burlington_temperature_c,
       f.gfs_grib_sha256, f.weather_available_by,
       l.actual_raw_sha256, l.actual_available_by, l.actual_availability_basis, l.actual_mw, l.residual_mw
from phase3_sample.training_labels l join phase4_model_input.calendar f using (region, target_time_utc)
where l.is_common_training_row and f.evaluation_status = 'included';

alter table phase4_model_input.training_rows add primary key (split_name, region, target_time_utc);

create view phase4_model_input.model_selection_rows as
select f.*
from phase4_model_input.calendar f join phase4_model_input.training_rows t using (region, target_time_utc)
where f.data_partition in ('validation_1','validation_2') and f.evaluation_status = 'included'
  and t.split_name = 'final_model' and t.actual_raw_sha256 = f.evaluation_actual_sha256;

create view phase4_model_input.final_test_rows as
select * from phase4_model_input.calendar where data_partition = 'final_test' and evaluation_status = 'included';

do $guard$
begin
    if (select count(*) from phase4_model_input.calendar) <> 17520 or
       exists (select 1 from phase4_model_input.training_rows
               where actual_available_by is null or actual_available_by > training_cutoff_utc
                  or official_available_by > forecast_origin or weather_available_by > forecast_origin
                  or operating_date >= date '2025-12-01') or
       exists (select 1 from phase4_model_input.model_selection_rows
               where operating_date >= date '2025-12-01') then
        raise exception 'Unexpected time coverage or temporal leakage in the frozen inputs';
    end if;
end
$guard$;

create table phase4_model_input.freeze_metadata as
select transaction_timestamp() as frozen_at_utc,
       (select encode(sha256(convert_to(string_agg(to_jsonb(a)::text, E'\n' order by operating_date),'UTF8')),'hex')
        from phase4_model_input.audit a) as audit_sha256,
       (select encode(sha256(convert_to(string_agg(to_jsonb(c)::text, E'\n' order by region, target_time_utc),'UTF8')),'hex')
        from phase4_model_input.calendar c) as calendar_sha256,
       (select encode(sha256(convert_to(string_agg(to_jsonb(t)::text, E'\n' order by split_name, region, target_time_utc),'UTF8')),'hex')
        from phase4_model_input.training_rows t) as training_sha256;

select data_partition, evaluation_status, count(*) as hours
from phase4_model_input.calendar group by 1, 2 order by 1, 2;
select split_name, count(*) as training_hours from phase4_model_input.training_rows group by 1 order by 1;
select data_partition, count(*) as model_selection_hours from phase4_model_input.model_selection_rows group by 1 order by 1;
select count(*) as held_out_test_hours from phase4_model_input.final_test_rows;
select * from phase4_model_input.freeze_metadata;

create temp table reviewed_counts as
select (
    select jsonb_object_agg(data_partition, hours) from (
        select data_partition, count(*) as hours from phase4_model_input.calendar
        where evaluation_status = 'included' group by data_partition
    ) as partitions
) is not distinct from '{"initial_training":4343,"validation_1":2208,"validation_2":2184,"final_test":8735}'::jsonb
and (
    select jsonb_object_agg(split_name, hours) from (
        select split_name, count(*) as hours from phase4_model_input.training_rows group by split_name
    ) as training
) is not distinct from '{"validation_1":4283,"validation_2":6491,"final_model":8675}'::jsonb
and (
    select jsonb_object_agg(data_partition, hours) from (
        select data_partition, count(*) as hours from phase4_model_input.model_selection_rows group by data_partition
    ) as selection
) is not distinct from '{"validation_1":2208,"validation_2":2124}'::jsonb as counts_match;

select counts_match from reviewed_counts;

\if :apply_changes
    do $guard$
    begin
        if (select counts_match from reviewed_counts) is not true then
            raise exception 'Observed partition counts differ from the reviewed counts; investigate before committing';
        end if;
    end
    $guard$;
    commit;
\else
    rollback;
\endif
