select
    'ISO-NE'::text as region,
    chart.operating_date,
    (record.value ->> 'BeginDate')::timestamptz as target_time_utc,
    record.value ->> 'BeginDate' as source_timestamp,
    (record.value ->> 'Mw')::numeric as forecast_mw,
    record.value ->> 'CreationDate' as source_creation_timestamp,
    chart.raw_sha256,
    chart.ingested_at
from {{ source('phase3_raw', 'iso_chart') }} as chart
cross join lateral jsonb_array_elements(chart.payload -> 0 -> 'data' -> 'priorDay') as record(value)
