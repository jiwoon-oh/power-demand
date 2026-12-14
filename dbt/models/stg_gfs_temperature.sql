select
    operating_date,
    target_time_utc,
    run_initialized_at,
    location,
    temperature_c,
    grib_modified_at,
    index_modified_at,
    greatest(grib_modified_at, index_modified_at) as archive_evidence_at,
    listing_sha256,
    index_sha256,
    grib_sha256
from {{ source('phase3_raw', 'gfs_temperature') }}
