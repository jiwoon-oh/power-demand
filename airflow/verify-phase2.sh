#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

data=/srv/grid-intelligence
if [[ $# -lt 2 ]]; then
    echo "Usage: bash verify-phase2.sh VOLUME_UUID up|down|seed|check|memory [seed_source|seconds]" >&2
    exit 2
fi
if [[ "$(findmnt -n -o UUID --mountpoint "$data")" != "$1" || -z "$1" ]]; then
    echo "Expected data volume is not mounted at $data" >&2
    exit 1
fi

compose=(docker compose --env-file .env -f compose.yaml)
project_sql() {
    "${compose[@]}" exec -T postgres sh -c '
        export PGPASSWORD="$PROJECT_DB_PASSWORD"
        exec psql -XqAt -h 127.0.0.1 -U grid_project -d grid_project -v ON_ERROR_STOP=1 "$@"
    ' sh "$@"
}

case "$2" in
    up)
        "${compose[@]}" up --detach --wait --wait-timeout 240
        "${compose[@]}" ps --all
        ;;
    down)
        "${compose[@]}" down
        ;;
    seed)
        source_file="${3:?Provide an absolute path to one archived Phase 1 response}"
        digest=$(sha256sum -- "$source_file")
        digest=${digest%% *}
        if [[ -f "$data/raw/phase2-sample.sha256" && "$(cat "$data/raw/phase2-sample.sha256")" != "$digest" ]]; then
            echo "A different Phase 2 sample is already recorded" >&2
            exit 1
        fi
        install -m 0644 -- "$source_file" "$data/raw/phase2-sample.raw"
        printf '%s\n' "$digest" | install -m 0644 /dev/stdin "$data/raw/phase2-sample.sha256"
        project_sql -v digest="$digest" <<'SQL'
CREATE TABLE IF NOT EXISTS phase2_probe (
    request_key text PRIMARY KEY,
    sha256 text NOT NULL
);
INSERT INTO phase2_probe VALUES ('phase2-sample', :'digest')
ON CONFLICT (request_key) DO NOTHING;
SQL
        "$BASH" "$0" "$1" check
        ;;
    check)
        expected=$(cat "$data/raw/phase2-sample.sha256")
        actual=$(sha256sum -- "$data/raw/phase2-sample.raw")
        stored=$(project_sql -c "SELECT sha256 FROM phase2_probe WHERE request_key = 'phase2-sample'")
        [[ "$expected" =~ ^[a-f0-9]{64}$ && "${actual%% *}" == "$expected" && "$stored" == "$expected" ]]
        printf 'One matching database row and raw sample: %s\n' "$expected"
        ;;
    memory)
        seconds=${3:-60}
        [[ "$seconds" =~ ^[1-9][0-9]*$ ]] || exit 2
        end=$((SECONDS + seconds))
        while (( SECONDS < end )); do
            date --utc --iso-8601=seconds
            awk '/^MemAvailable:/ {print}' /proc/meminfo
            ids=$("${compose[@]}" ps --status running --quiet)
            [[ -n "$ids" ]] || exit 1
            readarray -t containers <<< "$ids"
            docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' "${containers[@]}"
            sleep 5
        done
        ids=$("${compose[@]}" ps --all --quiet)
        [[ -n "$ids" ]] || exit 1
        readarray -t containers <<< "$ids"
        docker inspect --format '{{.Name}} status={{.State.Status}} oom={{.State.OOMKilled}} restarts={{.RestartCount}}' "${containers[@]}"
        ;;
    *)
        echo "Unknown operation: $2" >&2
        exit 2
        ;;
esac
