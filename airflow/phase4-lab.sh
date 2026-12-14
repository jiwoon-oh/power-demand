#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
    echo 'Usage: bash phase4-lab.sh PHASE2_AIRFLOW_DIR VOLUME_UUID up|pilot-up|december-up|monthly-up|airflow|history|pilot-history|december-history|monthly-status|fail-archive|restore-archive|down [arguments]' >&2
    exit 2
fi

phase2=$(cd -- "$1" && pwd)
volume_uuid=$2
action=$3
shift 3
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
archive=$(cd -- "$project/../archive" && pwd)
if [[ -z "$volume_uuid" || "$(findmnt -n -o UUID --mountpoint /srv/grid-intelligence)" != "$volume_uuid" ]]; then
    echo 'Expected Phase 2 data volume is not mounted at /srv/grid-intelligence.' >&2
    exit 1
fi
if [[ ! -f "$phase2/compose.yaml" || ! -f "$phase2/.env" || ! -d "$archive/receipts" ]]; then
    echo 'The existing Phase 2 Compose files or Phase 1 archive are missing.' >&2
    exit 1
fi

docker_prefix=()
if ! docker info >/dev/null 2>&1; then
    docker_prefix=(sudo)
fi
december_archive=/srv/grid-intelligence/raw/phase4-pilot
december_compose="$project/airflow/compose.phase4-december.yaml"
compose_files=(-f "$phase2/compose.yaml" -f "$project/airflow/compose.phase4.yaml")
if [[ -d "$december_archive" && -f "$december_compose" ]]; then
    compose_files+=(-f "$december_compose")
fi
compose() {
    "${docker_prefix[@]}" env \
        "GRID_PHASE4_PROJECT=$project" "GRID_PHASE4_ARCHIVE=$archive" \
        "GRID_PHASE4_REPLAY_PATH=${replay_path:-/opt/grid-phase1}" \
        docker compose --env-file "$phase2/.env" "${compose_files[@]}" "$@"
}

case "$action" in
    up|pilot-up|december-up|monthly-up)
        base_image=$(compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["airflow-api"]["image"])')
        if [[ "$base_image" != apache/airflow:3.4.1 ]]; then
            echo "Update the Phase 2 compose.yaml to the patched Airflow version before starting." >&2
            exit 1
        fi
        ;;
esac

case "$action" in
    up|pilot-up|december-up)
        if [[ "$action" == december-up ]]; then
            if [[ ! -d "$december_archive" || ! -f "$december_compose" ]]; then
                echo 'The December archive directory or Compose configuration is missing.' >&2
                exit 1
            fi
            free_bytes=$(df -B1 --output=avail /srv/grid-intelligence | tail -n 1)
            if (( free_bytes < 24 * 29_000_000 + 2 * 1024 * 1024 * 1024 )); then
                echo 'Insufficient free space before starting the December backfill.' >&2
                exit 1
            fi
        fi
        compose config --quiet
        compose up -d --wait --wait-timeout 120 postgres
        compose exec -T postgres psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 <<'SQL'
SELECT 'CREATE DATABASE grid_phase4_replay OWNER grid_project'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'grid_phase4_replay') \gexec
REVOKE CONNECT ON DATABASE grid_phase4_replay FROM PUBLIC;
SQL
        if [[ "$action" != up ]]; then
            database=grid_phase4_airflow_pilot
            if [[ "$action" == december-up ]]; then database=grid_phase4_december; fi
            compose exec -T postgres psql -X -U postgres -d postgres -v ON_ERROR_STOP=1 -v db="$database" <<'SQL'
SELECT format('CREATE DATABASE %I OWNER grid_project', :'db')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = :'db') \gexec
REVOKE CONNECT ON DATABASE :"db" FROM PUBLIC;
SQL
        fi
        compose up -d --build --wait --wait-timeout 240
        compose exec -T airflow-scheduler airflow pools set phase4_replay 1 'Archived replay lab'
        compose exec -T airflow-scheduler /opt/grid-venv/bin/python -c 'import eccodes, psycopg2; print("Replay Python dependencies available")'
        if [[ "$action" == december-up ]]; then
            compose exec -T airflow-scheduler bash -ec '
                command -v curl
                test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/objects"
                test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/receipts"
                test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/runs"
                while IFS= read -r day || [[ -n "$day" ]]; do
                    test -r "$GRID_PHASE4_DECEMBER_ARCHIVE/receipts/iso-ne-$day-chart.json" || {
                        echo "Missing ISO-NE receipt for $day" >&2
                        exit 1
                    }
                done < /opt/grid-project/airflow/phase4-december-days.txt
            '
            printf 'DECEMBER_READY\n'
        fi
        ;;
    airflow)
        compose exec -T airflow-scheduler airflow "$@"
        ;;
    monthly-up)
        if [[ ! -d "$december_archive" || ! -f "$december_compose" || ! -r "$project/airflow/phase4-monthly-manifest.json" ]]; then
            echo 'The monthly package or its writable archive mount is missing.' >&2
            exit 1
        fi
        compose up -d --no-build --wait --wait-timeout 180
        compose exec -T airflow-scheduler bash -ec '
            command -v curl
            test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/objects"
            test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/receipts"
            test -w "$GRID_PHASE4_DECEMBER_ARCHIVE/runs"
        '
        compose exec -T postgres psql -X -U postgres -d grid_phase4_december -v ON_ERROR_STOP=1 \
            -c 'SELECT count(*) AS saved_operating_days FROM phase4.latest_success;'
        printf 'MONTHLY_READY\n'
        ;;
    monthly-status)
        compose exec -T postgres psql -X -U postgres -d grid_phase4_december -v ON_ERROR_STOP=1 <<'SQL'
WITH calendar AS (
    SELECT day::date AS operating_date
    FROM generate_series(timestamp '2024-12-01', timestamp '2026-11-30', interval '1 day') AS days(day)
), latest_attempt AS (
    SELECT DISTINCT ON (operating_date) operating_date, status
    FROM phase4.replay_attempt ORDER BY operating_date, attempt_id DESC
)
SELECT to_char(c.operating_date, 'YYYY-MM') AS month, count(*) AS expected_days,
       count(s.operating_date) AS successful_days,
       coalesce(sum(jsonb_array_length(s.result->'forecast_inputs')), 0) AS hours,
       count(*) FILTER (WHERE s.operating_date IS NULL AND a.status = 'failed') AS failed_days,
       count(*) FILTER (WHERE s.operating_date IS NULL AND a.status IS DISTINCT FROM 'failed') AS pending_days
FROM calendar AS c LEFT JOIN phase4.latest_success AS s USING (operating_date)
LEFT JOIN latest_attempt AS a USING (operating_date)
GROUP BY 1 ORDER BY 1;

SELECT forecast_status, weather_status, count(*) AS hours
FROM phase3_sample.forecast_inputs AS f JOIN phase4.latest_success AS s USING (operating_date)
WHERE f.operating_date BETWEEN date '2024-12-01' AND date '2026-11-30'
GROUP BY 1, 2 ORDER BY 1, 2;

SELECT DISTINCT ON (a.operating_date) a.operating_date, a.status, a.failed_step
FROM phase4.replay_attempt AS a LEFT JOIN phase4.latest_success AS s USING (operating_date)
WHERE s.operating_date IS NULL ORDER BY a.operating_date, a.attempt_id DESC;
SQL
        df -h /srv/grid-intelligence
        ;;
    history|pilot-history|december-history)
        database=grid_phase4_replay
        if [[ "$action" == pilot-history ]]; then database=grid_phase4_airflow_pilot; fi
        if [[ "$action" == december-history ]]; then database=grid_phase4_december; fi
        compose exec -T postgres psql -X -U postgres -d "$database" -v ON_ERROR_STOP=1 <<'SQL'
SELECT attempt_id, dag_run_id, operating_date, status, failed_step, result_sha256
FROM phase4.replay_attempt ORDER BY attempt_id;
SELECT operating_date, jsonb_array_length(result->'forecast_inputs') AS hours, result_sha256
FROM phase4.latest_success ORDER BY operating_date;
SQL
        ;;
    fail-archive|restore-archive)
        if [[ "$action" == fail-archive ]]; then
            replay_path=/opt/intentionally-missing-grid-phase1
        fi
        compose up -d --no-deps --wait --wait-timeout 120 airflow-scheduler
        ;;
    down)
        compose down
        ;;
    *)
        echo "Unknown operation: $action" >&2
        exit 2
        ;;
esac
