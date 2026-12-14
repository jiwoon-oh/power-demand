select split_name, training_cutoff_utc, region, operating_date, target_time_utc,
       forecast_origin, official_forecast_mw, local_hour, local_iso_weekday, local_month,
       boston_temperature_c, hartford_temperature_c, burlington_temperature_c,
       official_raw_sha256, official_available_by, official_availability_basis,
       gfs_grib_sha256, weather_available_by, actual_raw_sha256,
       actual_available_by, actual_availability_basis, actual_mw, residual_mw
from phase4_model_input.training_rows
where split_name = 'final_model'
order by region, target_time_utc;

select 'final_model' as split_name, region, operating_date, target_time_utc,
       forecast_origin, official_forecast_mw, local_hour, local_iso_weekday, local_month,
       boston_temperature_c, hartford_temperature_c, burlington_temperature_c,
       official_raw_sha256, official_available_by, official_availability_basis,
       gfs_grib_sha256, weather_available_by, evaluation_actual_sha256 as actual_raw_sha256,
       evaluation_actual_available_by as actual_available_by,
       evaluation_actual_basis as actual_availability_basis, evaluation_actual_mw as actual_mw
from phase4_model_input.final_test_rows
order by region, target_time_utc;
