with candidates as (
    select
        hours.region,
        hours.target_time_utc,
        hours.forecast_origin,
        forecast.raw_sha256,
        forecast.forecast_mw,
        evidence.available_by,
        evidence.basis,
        evidence.evidence_ref,
        count(*) over (partition by hours.region, hours.target_time_utc, forecast.raw_sha256) as version_row_count
    from {{ ref('operating_hours') }} as hours
    join {{ ref('stg_iso_ne_prior_day') }} as forecast
        on forecast.region = hours.region
        and forecast.operating_date = hours.operating_date
        and forecast.target_time_utc = hours.target_time_utc
    left join {{ source('phase3_raw', 'iso_forecast_availability') }} as evidence
        on evidence.operating_date = forecast.operating_date
        and evidence.target_time_utc = forecast.target_time_utc
        and evidence.raw_sha256 = forecast.raw_sha256
), value_evidence as (
    select
        region,
        target_time_utc,
        forecast_origin,
        forecast_mw,
        bool_or(version_row_count > 1) as has_duplicate_version,
        min(available_by) filter (where version_row_count = 1) as first_available_by
    from candidates
    group by region, target_time_utc, forecast_origin, forecast_mw
), candidate_status as (
    select
        region,
        target_time_utc,
        bool_or(has_duplicate_version) as has_duplicate_version,
        bool_or(forecast_mw is not null) as has_value,
        bool_or(forecast_mw is not null and first_available_by is null) as has_unverified_value,
        count(*) filter (where forecast_mw is not null and (first_available_by is null or first_available_by <= forecast_origin))
            as potentially_available_count
    from value_evidence
    group by region, target_time_utc
), eligible_events as (
    -- Keep independently proven publication events, including a later reissue of an old value.
    select distinct on (region, target_time_utc, forecast_mw, case when basis = 'published' then available_by end)
        candidates.*
    from candidates
    join candidate_status using (region, target_time_utc)
    where forecast_mw is not null and available_by <= forecast_origin and version_row_count = 1
        and (basis = 'published' or (basis = 'schedule_bound' and potentially_available_count = 1))
    order by region, target_time_utc, forecast_mw, case when basis = 'published' then available_by end, available_by, raw_sha256
), ranked as (
    select
        *,
        rank() over (
            partition by region, target_time_utc
            order by (basis = 'published') desc, available_by desc
        ) as preference
    from eligible_events
), best as (
    select region, target_time_utc, count(*) as best_count
    from ranked
    where preference = 1
    group by region, target_time_utc
)

select
    hours.region,
    hours.target_time_utc,
    ranked.forecast_mw as official_forecast_mw,
    ranked.raw_sha256 as official_raw_sha256,
    ranked.available_by as official_available_by,
    ranked.basis as official_availability_basis,
    ranked.evidence_ref as official_evidence_ref,
    case
        when ranked.raw_sha256 is not null then 'selected'
        when best.best_count > 1 or candidate_status.has_duplicate_version then 'ambiguous_forecast'
        when not coalesce(candidate_status.has_value, false) then 'missing_forecast'
        when candidate_status.has_unverified_value or candidate_status.potentially_available_count > 1
            then 'unverified_forecast_availability'
        else 'forecast_after_cutoff'
    end as forecast_status
from {{ ref('operating_hours') }} as hours
left join candidate_status using (region, target_time_utc)
left join best using (region, target_time_utc)
left join ranked on ranked.region = hours.region and ranked.target_time_utc = hours.target_time_utc
    and ranked.preference = 1 and best.best_count = 1
