with expected(split_name, cutoff_utc, hours, residuals) as (
    values
        ('validation_1', timestamptz '2025-05-31 16:00+00', 24, 24),
        ('validation_2', timestamptz '2025-08-31 16:00+00', 24, 24),
        ('final_model', timestamptz '2025-11-30 17:00+00', 49, 48)
), observed as (
    select
        split_name,
        min(training_cutoff_utc) as first_cutoff,
        max(training_cutoff_utc) as last_cutoff,
        count(*) as hours,
        count(distinct target_time_utc) as distinct_hours,
        count(residual_mw) as residuals,
        count(*) filter (where is_common_training_row) as common_rows,
        bool_and(
            actual_status = 'selected'
            and actual_mw is not null
            and actual_availability_basis = 'assumed_48h'
            and actual_published_at is null
            and actual_available_by = minimum_available_by
            and actual_available_by <= training_cutoff_utc
            and residual_mw is not distinct from actual_mw - official_forecast_mw
            and is_common_training_row = (official_forecast_mw is not null and weather_status = 'selected')
        ) as labels_valid
    from {{ ref('training_labels') }}
    group by split_name
)

select coalesce(expected.split_name, observed.split_name) as split_name
from expected
full outer join observed using (split_name)
where observed.first_cutoff is distinct from expected.cutoff_utc
    or observed.last_cutoff is distinct from expected.cutoff_utc
    or observed.hours is distinct from expected.hours
    or observed.distinct_hours is distinct from expected.hours
    or observed.residuals is distinct from expected.residuals
    or observed.common_rows is distinct from expected.residuals
    or observed.labels_valid is distinct from true
