#!/usr/bin/env bash
set -euo pipefail

if (( $# < 3 )); then
    echo "Usage: bash phase8-demo.sh PHASE2_DIR VOLUME_UUID up|run|status|results|stop" >&2
    exit 2
fi
phase2=$(realpath "$1")
expected_uuid=$2
action=$3
project=$(cd "$(dirname "$0")/.." && pwd)
mounted_uuid=$(findmnt -n -o UUID --mountpoint /srv/grid-intelligence || true)
if [[ -z "$expected_uuid" || "$mounted_uuid" != "$expected_uuid" ]] ||
   [[ ! -f /srv/grid-intelligence/postgres/PG_VERSION ]]; then
    echo "Verify the existing Phase 2 data volume is mounted at /srv/grid-intelligence." >&2
    exit 1
fi

export GRID_PHASE8_PROJECT="$project"
secret_file="$HOME/.grid-phase8-db-password"
if [[ ! -f "$secret_file" ]]; then
    if [[ "$action" != up ]]; then
        echo "Start with the up action." >&2
        exit 1
    fi
    (umask 077; set -o noclobber; openssl rand -hex 24 > "$secret_file")
fi
read -r GRID_PHASE8_PASSWORD < "$secret_file"
[[ "$GRID_PHASE8_PASSWORD" =~ ^[a-f0-9]{48}$ ]]
export GRID_PHASE8_PASSWORD

compose() {
    local options=(
        -p grid-phase2
        --env-file "$phase2/.env"
        -f "$phase2/compose.yaml"
        -f "$project/airflow/compose.phase8.yaml"
    )
    docker compose "${options[@]}" "$@"
}

case "$action" in
    up)
        base_image=$(compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["services"]["airflow-api"]["image"])')
        if [[ "$base_image" != apache/airflow:3.4.1 ]]; then
            echo "Update the Phase 2 compose.yaml to the patched Airflow version before starting." >&2
            exit 1
        fi
        test -r /srv/grid-intelligence/raw/phase4-pilot/receipts/iso-ne-2026-01-15-chart.json
        docker image inspect grid-phase4-airflow:3.4.1 >/dev/null
        compose config --quiet
        compose up -d --wait --wait-timeout 120 postgres
        compose exec -T -e GRID_PHASE8_PASSWORD postgres psql -X -q -v ON_ERROR_STOP=1 -U postgres -d postgres <<'SQL'
\getenv phase8_password GRID_PHASE8_PASSWORD
SELECT format('CREATE ROLE grid_phase8_runner LOGIN PASSWORD %L', :'phase8_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'grid_phase8_runner') \gexec
DO $guard$
BEGIN
    IF EXISTS (
        SELECT FROM pg_roles WHERE rolname = 'grid_phase8_runner'
          AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin)
    ) OR EXISTS (
        SELECT FROM pg_database WHERE datname = 'grid_phase8_demo'
          AND pg_get_userbyid(datdba) <> 'grid_phase8_runner'
    ) THEN
        RAISE EXCEPTION 'Unexpected Phase 8 role or database ownership';
    END IF;
END
$guard$;
SELECT 'CREATE DATABASE grid_phase8_demo OWNER grid_phase8_runner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'grid_phase8_demo') \gexec
REVOKE CONNECT ON DATABASE grid_phase8_demo FROM PUBLIC;
SQL
        compose up -d --no-build --wait --wait-timeout 240
        ready_check='import eccodes, psycopg2; c = psycopg2.connect(connect_timeout=5); c.close(); print("PHASE8_READY")'
        compose exec -T airflow-scheduler /opt/grid-venv/bin/python -c "$ready_check"
        ;;
    run)
        [[ $# == 4 && "$4" =~ ^[a-zA-Z0-9_-]+$ ]]
        compose exec -T airflow-scheduler airflow dags unpause phase8_integrated_demo
        trigger_args=(--run-id "$4" --conf '{"operating_date":"2026-01-15"}')
        compose exec -T airflow-scheduler airflow dags trigger phase8_integrated_demo "${trigger_args[@]}"
        ;;
    status)
        compose exec -T airflow-scheduler airflow dags list-runs phase8_integrated_demo
        ;;
    results)
        compose exec -T postgres psql -X -U postgres -d grid_phase8_demo -v ON_ERROR_STOP=1 <<'SQL'
SET TIME ZONE 'UTC';
SELECT r.operating_date, count(DISTINCT p.target_time_utc) AS prediction_hours,
       count(e.target_time_utc) AS evaluated_hours, round(avg(e.absolute_error_mw), 2) AS mae_mw,
       count(DISTINCT p.run_id) AS prediction_runs, count(DISTINCT e.evaluation_id) AS evaluation_runs
FROM phase6.forecast_run r
JOIN phase6.hourly_prediction p ON p.run_id = r.run_id
LEFT JOIN phase6.hourly_evaluation e ON (e.forecast_run_id, e.target_time_utc) = (p.run_id, p.target_time_utc)
GROUP BY r.operating_date;
SELECT p.target_time_utc, p.prediction_mw, e.actual_mw, e.absolute_error_mw
FROM phase6.hourly_prediction p
JOIN phase6.hourly_evaluation e ON (e.forecast_run_id, e.target_time_utc) = (p.run_id, p.target_time_utc)
ORDER BY p.target_time_utc LIMIT 1;
SQL
        ;;
    stop)
        compose stop airflow-scheduler airflow-dag-processor airflow-api postgres
        ;;
    *) echo "Unknown Phase 8 action: $action" >&2; exit 2 ;;
esac
