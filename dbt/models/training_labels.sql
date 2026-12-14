with label_windows as (
    select
        cutoffs.split_name,
        cutoffs.training_cutoff_utc,
        inputs.*,
        inputs.interval_end_utc + interval '48 hours' as minimum_available_by
    from {{ ref('forecast_inputs') }} as inputs
    join {{ ref('training_cutoffs') }} as cutoffs
        on inputs.interval_end_utc <= cutoffs.training_cutoff_utc
), actual_versions as (
    select
        windows.split_name,
        windows.region,
        windows.target_time_utc,
        windows.training_cutoff_utc,
        windows.minimum_available_by,
        actual.raw_sha256,
        actual.actual_mw,
        actual.actual_status = 'complete' as is_complete,
        actual.slot_mw,
        case when actual.actual_status <> 'complete' then actual.raw_sha256 end as incomplete_raw_sha256,
        evidence.published_at,
        evidence.basis,
        evidence.evidence_ref
    from label_windows as windows
    join {{ ref('int_iso_ne_actual_hourly') }} as actual
        on actual.region = windows.region
        and actual.operating_date = windows.operating_date
        and actual.target_time_utc = windows.target_time_utc
        and actual.slot_count > 0
    left join {{ source('phase3_raw', 'iso_actual_availability') }} as evidence
        on evidence.operating_date = actual.operating_date
        and evidence.target_time_utc = actual.target_time_utc
        and evidence.raw_sha256 = actual.raw_sha256
), value_evidence as (
    select
        split_name,
        region,
        target_time_utc,
        training_cutoff_utc,
        is_complete,
        min(published_at) as first_published_at,
        coalesce(bool_or(basis = 'assumed_48h'), false) as has_assumption
    from actual_versions
    group by split_name, region, target_time_utc, training_cutoff_utc, is_complete, slot_mw, incomplete_raw_sha256
), version_status as (
    select
        split_name,
        region,
        target_time_utc,
        bool_or(is_complete) as has_complete,
        bool_or(has_assumption) as has_assumption,
        bool_or(is_complete and first_published_at is null and not has_assumption) as has_unverified_value,
        count(*) filter (where has_assumption or first_published_at is null or first_published_at <= training_cutoff_utc)
            as potentially_available_count
    from value_evidence
    group by split_name, region, target_time_utc
), eligible_events as (
    select distinct on (split_name, region, target_time_utc, slot_mw, incomplete_raw_sha256, published_at)
        actual_versions.*
    from actual_versions
    join version_status using (split_name, region, target_time_utc)
    where minimum_available_by <= training_cutoff_utc
        and (published_at <= training_cutoff_utc or (basis = 'assumed_48h' and potentially_available_count = 1))
    order by split_name, region, target_time_utc, slot_mw, incomplete_raw_sha256, published_at, raw_sha256
), ranked as (
    select
        *,
        greatest(minimum_available_by, published_at) as actual_available_by,
        rank() over (
            partition by split_name, region, target_time_utc
            order by published_at desc nulls last
        ) as preference
    from eligible_events
), best as (
    select split_name, region, target_time_utc, count(*) as best_count
    from ranked
    where preference = 1
    group by split_name, region, target_time_utc
)

select
    windows.split_name,
    windows.training_cutoff_utc,
    windows.region,
    windows.operating_date,
    windows.forecast_origin,
    windows.target_time_utc,
    windows.official_raw_sha256,
    windows.official_forecast_mw,
    windows.forecast_status,
    windows.weather_status,
    windows.minimum_available_by,
    ranked.raw_sha256 as actual_raw_sha256,
    ranked.actual_mw,
    ranked.published_at as actual_published_at,
    ranked.actual_available_by,
    ranked.basis as actual_availability_basis,
    ranked.evidence_ref as actual_evidence_ref,
    case
        when ranked.is_complete then 'selected'
        when ranked.is_complete = false or not coalesce(version_status.has_complete, false) then 'missing_or_incomplete_actual'
        when windows.minimum_available_by > windows.training_cutoff_utc then 'before_minimum_wait'
        when best.best_count > 1 or (version_status.has_assumption and version_status.potentially_available_count > 1)
            then 'ambiguous_actual'
        when version_status.has_unverified_value then 'unverified_actual_availability'
        else 'actual_after_cutoff'
    end as actual_status,
    ranked.actual_mw - windows.official_forecast_mw as residual_mw,
    ranked.actual_mw is not null and windows.official_forecast_mw is not null and windows.weather_status = 'selected'
        as is_common_training_row
from label_windows as windows
left join version_status using (split_name, region, target_time_utc)
left join best using (split_name, region, target_time_utc)
left join ranked on ranked.split_name = windows.split_name and ranked.region = windows.region
    and ranked.target_time_utc = windows.target_time_utc and ranked.preference = 1 and best.best_count = 1
