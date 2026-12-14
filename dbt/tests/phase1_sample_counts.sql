with expected(operating_date, hours, actual_slots, forecasts, weather_points) as (
    values (date '2024-12-01', 24, 288, 24, 72),
           (date '2025-11-02', 25, 300, 24, 75)
),
hours as (
    select operating_date, count(*) as n
    from {{ ref('operating_hours') }}
    group by operating_date
),
actuals as (
    select operating_date, count(actual_mw) as n
    from {{ ref('stg_iso_ne_actual') }}
    group by operating_date
),
forecasts as (
    select operating_date, count(forecast_mw) as n
    from {{ ref('stg_iso_ne_prior_day') }}
    group by operating_date
),
weather as (
    select operating_date, count(temperature_c) as n
    from {{ ref('stg_gfs_temperature') }}
    group by operating_date
)

select expected.*
from expected
left join hours using (operating_date)
left join actuals using (operating_date)
left join forecasts using (operating_date)
left join weather using (operating_date)
where hours.n is distinct from expected.hours
   or actuals.n is distinct from expected.actual_slots
   or forecasts.n is distinct from expected.forecasts
   or weather.n is distinct from expected.weather_points
