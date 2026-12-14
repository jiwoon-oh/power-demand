select
    hours.region,
    hours.operating_date,
    hours.forecast_origin,
    hours.target_time_utc,
    hours.interval_end_utc,
    hours.target_time_local,
    forecast.official_forecast_mw,
    forecast.official_raw_sha256,
    forecast.official_available_by,
    forecast.official_availability_basis,
    forecast.official_evidence_ref,
    forecast.forecast_status,
    weather.gfs_run_initialized_at,
    weather.weather_available_by,
    weather.gfs_listing_sha256,
    weather.gfs_index_sha256,
    weather.gfs_grib_sha256,
    weather.boston_temperature_c,
    weather.hartford_temperature_c,
    weather.burlington_temperature_c,
    weather.weather_status
from {{ ref('operating_hours') }} as hours
join {{ ref('int_iso_ne_forecast_asof') }} as forecast using (region, target_time_utc)
join {{ ref('int_gfs_asof') }} as weather using (region, target_time_utc)
