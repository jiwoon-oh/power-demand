# Data contract draft

English · [한국어](DATA_CONTRACT.ko.md)

<a name="원천-후보"></a>

## Candidate sources

| Source | Use | Sample checks |
| --- | --- | --- |
| ISO New England | Official hourly forecast and actual system demand | `BeginDate`, `CreationDate`, forecast version, publication evidence, definitions and units |
| EIA-930 | Actual demand, comparison forecasts and auxiliary data | Balancing-authority code, hour-ending convention, reporting and publication delays, revisions |
| CAISO Today’s Outlook | Net load and components | Five-minute cadence, local date and DST, metered definitions, coverage and publication delays |
| Open-Meteo Single Runs | Weather forecasts by run | Model, initialization time, publication delay evidence, target time and units |
| NOAA operational GFS public archive | Weather forecasts by run | Run, lead time, GRIB and index modification times, extraction sites and units |

<a name="시간과-버전"></a>

## Time and version fields

| Field | Meaning |
| --- | --- |
| `interval_start_utc`, `interval_end_utc` | UTC interval derived from the source's start/end convention |
| `issued_at` | Verified forecast creation or issue time. Weather initialization is preserved in `run_initialized_at`. |
| `source_available_at` | Time when the source version became available. Store NULL and the availability evidence when the exact time is unknown. |
| `ingested_at` | Time when the project acquired the response |
| `forecast_origin`, `target_time` | Forecast decision time and target time |

Preserve source labels, offsets, zones and units. Use UTC interval keys and derive operating dates from the local calendar. Use the actual number of intervals on DST days when calculating expected rows. Historical replay accepts only versions with availability evidence at or before the cutoff. Bulk retrieval time does not establish historical availability.

An ISO-NE chart sample omitted the first forecast for 01:00 on an autumn transition day. The repeated local clock labels identify separate UTC hours because their offsets differ. Keep the missing forecast as missing and count its hour in the expected denominator.

<a name="데이터-단위와-키"></a>

## Row grain and keys

- Collection records capture source, range, retrieval time, outcome, object or file, and checksum. Remove secrets from request records.
- Identify observations by source, region, metric, UTC interval and version. Official forecasts retain the target interval and issue version. Weather forecasts add location and model run. Changed values create a new version.
- Identify predictions by region, decision time, target interval and model version. Evaluation also records the actual version and evaluation time.
- Quality checks cover required fields, expected cadence and counts, duplicate keys, missing or delayed data, units and geographic definitions. Aggregate CAISO five-minute MW readings by hourly mean, recording the number of readings. Check each source's MW and MWh conventions before converting.

[Implemented data flow and keys](phase-9/implemented-system.md) · [EIA-930 definitions](https://www.eia.gov/electricity/930-content/about.html) · [ISO-NE forecast schema](https://webservices.iso-ne.com/docs/v1.1/data_ns0.html) · [CAISO Today’s Outlook](https://www.caiso.com/todays-outlook) · [Open-Meteo Single Runs](https://open-meteo.com/en/docs/single-runs-api)
