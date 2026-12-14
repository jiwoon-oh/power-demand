select
    'ISO-NE'::text as region,
    chart.operating_date,
    (record.value ->> 'BeginDate')::timestamptz as interval_start_utc,
    record.value ->> 'BeginDate' as source_timestamp,
    (record.value ->> 'Mw')::numeric as actual_mw,
    chart.raw_sha256,
    chart.ingested_at
from {{ source('phase3_raw', 'iso_chart') }} as chart
cross join lateral jsonb_array_elements(chart.payload -> 0 -> 'data' -> 'actual') as record(value)
