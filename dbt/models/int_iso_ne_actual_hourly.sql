with hourly_slots as (
    select
        hours.region,
        hours.operating_date,
        hours.target_time_utc,
        chart.raw_sha256,
        count(actual.interval_start_utc) as slot_count,
        count(distinct actual.interval_start_utc) as distinct_slot_count,
        count(*) filter (
            where actual.actual_mw is not null
                and actual.actual_mw::text not in ('NaN', 'Infinity', '-Infinity')
                and mod(extract(epoch from actual.interval_start_utc - hours.target_time_utc), 300) = 0
        ) as valid_slot_count,
        avg(actual.actual_mw) as candidate_mw,
        array_agg(actual.actual_mw order by actual.interval_start_utc) as candidate_slot_mw
    from {{ ref('operating_hours') }} as hours
    join {{ source('phase3_raw', 'iso_chart') }} as chart using (operating_date)
    left join {{ ref('stg_iso_ne_actual') }} as actual
        on actual.region = hours.region
        and actual.operating_date = hours.operating_date
        and actual.raw_sha256 = chart.raw_sha256
        and actual.interval_start_utc >= hours.target_time_utc
        and actual.interval_start_utc < hours.interval_end_utc
    group by hours.region, hours.operating_date, hours.target_time_utc, chart.raw_sha256
), checked as (
    select *, slot_count = 12 and distinct_slot_count = 12 and valid_slot_count = 12 as is_complete
    from hourly_slots
)

select
    region,
    operating_date,
    target_time_utc,
    raw_sha256,
    slot_count,
    distinct_slot_count,
    valid_slot_count,
    case when is_complete then candidate_mw end as actual_mw,
    case when is_complete then 'complete' else 'incomplete_actual' end as actual_status,
    case when is_complete then candidate_slot_mw end as slot_mw
from checked
