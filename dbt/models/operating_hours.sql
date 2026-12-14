with operating_days as (
    select operating_date
    from {{ source('phase3_raw', 'operating_day') }}
)

select
    'ISO-NE'::text as region,
    operating_date,
    (operating_date - 1 + time '12:00') at time zone 'America/New_York' as forecast_origin,
    hours.target_time_utc,
    hours.target_time_utc + interval '1 hour' as interval_end_utc,
    hours.target_time_utc at time zone 'America/New_York' as target_time_local
from operating_days
cross join lateral generate_series(
    operating_date::timestamp at time zone 'America/New_York',
    ((operating_date + 1)::timestamp at time zone 'America/New_York') - interval '1 hour',
    interval '1 hour'
) as hours(target_time_utc)
