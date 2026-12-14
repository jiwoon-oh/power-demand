create schema if not exists phase4;

create table if not exists phase4.replay_attempt (
    attempt_id bigint generated always as identity primary key,
    dag_run_id text not null,
    operating_date date not null references phase3_raw.operating_day,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    status text not null default 'running' check (status in ('running', 'failed', 'success')),
    failed_step text,
    input_files jsonb,
    result_sha256 text,
    result jsonb
);

create or replace view phase4.latest_success as
select distinct on (operating_date) *
from phase4.replay_attempt
where status = 'success'
order by operating_date, attempt_id desc;
