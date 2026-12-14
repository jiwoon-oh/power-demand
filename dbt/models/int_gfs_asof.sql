with eligible_versions as (
    select
        hours.region,
        hours.target_time_utc,
        weather.run_initialized_at,
        weather.listing_sha256,
        weather.index_sha256,
        weather.grib_sha256,
        max(weather.archive_evidence_at) as weather_available_by,
        max(weather.temperature_c) filter (where weather.location = 'Boston') as boston_temperature_c,
        max(weather.temperature_c) filter (where weather.location = 'Hartford') as hartford_temperature_c,
        max(weather.temperature_c) filter (where weather.location = 'Burlington') as burlington_temperature_c
    from {{ ref('operating_hours') }} as hours
    join {{ ref('stg_gfs_temperature') }} as weather
        on weather.operating_date = hours.operating_date
        and weather.target_time_utc = hours.target_time_utc
        and weather.run_initialized_at = ((hours.operating_date - 1 + time '06:00') at time zone 'UTC')
    where weather.location in ('Boston', 'Hartford', 'Burlington')
    group by hours.region, hours.target_time_utc, hours.forecast_origin, weather.run_initialized_at,
        weather.listing_sha256, weather.index_sha256, weather.grib_sha256
    having count(*) = 3 and count(distinct weather.location) = 3
        and count(distinct weather.grib_modified_at) = 1 and count(distinct weather.index_modified_at) = 1
        and min(weather.grib_modified_at) >= weather.run_initialized_at
        and min(weather.index_modified_at) >= weather.run_initialized_at
        and max(weather.archive_evidence_at) <= hours.forecast_origin
), eligible_values as (
    select distinct on (region, target_time_utc, boston_temperature_c, hartford_temperature_c, burlington_temperature_c) *
    from eligible_versions
    order by region, target_time_utc, boston_temperature_c, hartford_temperature_c, burlington_temperature_c,
        weather_available_by, grib_sha256, index_sha256, listing_sha256
), ranked as (
    select
        *,
        rank() over (partition by region, target_time_utc order by weather_available_by desc) as preference
    from eligible_values
), best as (
    select region, target_time_utc, count(*) as best_count
    from ranked
    where preference = 1
    group by region, target_time_utc
)

select
    hours.region,
    hours.target_time_utc,
    ranked.run_initialized_at as gfs_run_initialized_at,
    ranked.weather_available_by,
    ranked.listing_sha256 as gfs_listing_sha256,
    ranked.index_sha256 as gfs_index_sha256,
    ranked.grib_sha256 as gfs_grib_sha256,
    ranked.boston_temperature_c,
    ranked.hartford_temperature_c,
    ranked.burlington_temperature_c,
    case
        when best.best_count = 1 then 'selected'
        when best.best_count > 1 then 'ambiguous_weather'
        else 'missing_or_ineligible_weather'
    end as weather_status
from {{ ref('operating_hours') }} as hours
left join best using (region, target_time_utc)
left join ranked on ranked.region = hours.region and ranked.target_time_utc = hours.target_time_utc
    and ranked.preference = 1 and best.best_count = 1
