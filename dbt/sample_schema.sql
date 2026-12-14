create schema if not exists phase3_raw;

create table if not exists phase3_raw.operating_day (operating_date date primary key);

create table if not exists phase3_raw.iso_chart (
    operating_date date not null,
    raw_sha256 text not null check (raw_sha256 ~ '^[0-9a-f]{64}$'),
    ingested_at timestamptz not null,
    payload jsonb not null,
    primary key (operating_date, raw_sha256)
);

create table if not exists phase3_raw.iso_forecast_availability (
    operating_date date not null,
    target_time_utc timestamptz not null,
    raw_sha256 text not null,
    available_by timestamptz not null,
    basis text not null check (basis in ('published', 'schedule_bound')),
    evidence_ref text not null check (btrim(evidence_ref) <> ''),
    primary key (operating_date, target_time_utc, raw_sha256),
    foreign key (operating_date, raw_sha256) references phase3_raw.iso_chart (operating_date, raw_sha256)
);

create table if not exists phase3_raw.iso_actual_availability (
    operating_date date not null,
    target_time_utc timestamptz not null,
    raw_sha256 text not null,
    published_at timestamptz,
    basis text not null,
    evidence_ref text not null check (btrim(evidence_ref) <> ''),
    primary key (operating_date, target_time_utc, raw_sha256),
    foreign key (operating_date, raw_sha256) references phase3_raw.iso_chart (operating_date, raw_sha256),
    check (
        (basis = 'published' and published_at is not null and published_at >= target_time_utc + interval '1 hour')
        or (basis = 'assumed_48h' and published_at is null)
    )
);

create table if not exists phase3_raw.gfs_temperature (
    operating_date date not null,
    target_time_utc timestamptz not null,
    run_initialized_at timestamptz not null,
    location text not null,
    temperature_c numeric not null,
    grib_modified_at timestamptz not null,
    index_modified_at timestamptz not null,
    listing_sha256 text not null check (listing_sha256 ~ '^[0-9a-f]{64}$'),
    index_sha256 text not null check (index_sha256 ~ '^[0-9a-f]{64}$'),
    grib_sha256 text not null check (grib_sha256 ~ '^[0-9a-f]{64}$'),
    primary key (operating_date, target_time_utc, run_initialized_at, location, listing_sha256, index_sha256, grib_sha256)
);
