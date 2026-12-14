with expected(target_time_utc, forecast_present) as (
    values (timestamptz '2025-11-02 05:00:00+00', false),
           (timestamptz '2025-11-02 06:00:00+00', true)
),
observed as (
    select hours.target_time_utc, count(forecasts.forecast_mw) > 0 as forecast_present
    from {{ ref('operating_hours') }} as hours
    left join {{ ref('stg_iso_ne_prior_day') }} as forecasts
        on hours.region = forecasts.region and hours.target_time_utc = forecasts.target_time_utc
    where hours.operating_date = date '2025-11-02'
      and hours.target_time_local = timestamp '2025-11-02 01:00:00'
    group by hours.target_time_utc
)

select coalesce(expected.target_time_utc, observed.target_time_utc) as target_time_utc
from expected
full outer join observed using (target_time_utc)
where expected.forecast_present is distinct from observed.forecast_present
