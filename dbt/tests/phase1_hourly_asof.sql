with actual_counts as (
    select operating_date, count(*) as complete_hours
    from {{ ref('int_iso_ne_actual_hourly') }}
    where actual_status = 'complete' and slot_count = 12 and actual_mw is not null
    group by operating_date
), input_counts as (
    select
        operating_date,
        count(*) as hours,
        count(*) filter (where weather_status = 'selected') as weather_hours,
        count(*) filter (
            where forecast_status = 'selected' and official_availability_basis = 'schedule_bound'
                and official_available_by = ((operating_date - 1 + time '10:30') at time zone 'America/New_York')
        ) as scheduled_hours,
        count(*) filter (where forecast_status = 'missing_forecast') as missing_hours,
        count(official_forecast_mw) as selected_forecasts
    from {{ ref('forecast_inputs') }}
    group by operating_date
), expected(operating_date, hours, scheduled_hours, missing_hours) as (
    values (date '2024-12-01', 24, 24, 0), (date '2025-11-02', 25, 24, 1)
)

select expected.operating_date
from expected
left join actual_counts using (operating_date)
left join input_counts using (operating_date)
where actual_counts.complete_hours is distinct from expected.hours
    or input_counts.hours is distinct from expected.hours
    or input_counts.weather_hours is distinct from expected.hours
    or input_counts.scheduled_hours is distinct from expected.scheduled_hours
    or input_counts.missing_hours is distinct from expected.missing_hours
    or input_counts.selected_forecasts is distinct from expected.scheduled_hours
