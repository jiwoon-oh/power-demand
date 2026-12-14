select
    split_name,
    (first_prediction_day - 1 + time '12:00') at time zone 'America/New_York' as training_cutoff_utc
from (values
    ('validation_1', date '2025-06-01'),
    ('validation_2', date '2025-09-01'),
    ('final_model', date '2025-12-01')
) as splits(split_name, first_prediction_day)
