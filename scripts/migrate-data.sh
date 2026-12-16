#!/usr/bin/env bash
set -euo pipefail

# Export or import FeelIQ Timetable Analyzer application data (PostgreSQL + /data files)
# without copying Ollama model weights or container images.
#
# Usage:
#   ./scripts/migrate-data.sh export [out_dir]
#   ./scripts/migrate-data.sh import <backup_dir> [--force] [--skip-build]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$REPO_ROOT"

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 {export [out_dir] | import <backup_dir> [--force] [--skip-build]}" >&2
  exit 1
fi

ACTION="$1"
shift

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print tolower($1)}'
  else
    shasum -a 256 "$1" | awk '{print tolower($1)}'
  fi
}

read_env_value() {
  local key="$1"
  local default_val="$2"
  local val
  val="$(grep -E "^${key}=" .env | tail -n 1 | cut -d '=' -f 2- || true)"
  val="${val%$'\r'}"
  val="${val#\"}"
  val="${val%\"}"
  val="${val#\'}"
  val="${val%\'}"
  if [[ -n "$val" ]]; then
    printf '%s' "$val"
  else
    printf '%s' "$default_val"
  fi
}

wait_postgres() {
  local db_name="$1"
  for _ in $(seq 1 30); do
    if docker compose exec -T postgres pg_isready -U postgres -d "$db_name" -h 127.0.0.1 >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "PostgreSQL did not become ready within 60 seconds." >&2
  return 1
}

if [[ ! -f .env ]]; then
  echo "Missing ${REPO_ROOT}/.env. Copy your .env file before running this script." >&2
  exit 1
fi

DB_NAME="$(read_env_value POSTGRES_DB postgres)"
PEPPER_VAL="$(read_env_value MCP_KEY_PEPPER "")"
HAS_PEPPER="false"
if [[ -n "$PEPPER_VAL" ]]; then
  HAS_PEPPER="true"
fi

case "$ACTION" in
  export)
    STAMP="$(date +%Y%m%d-%H%M%S)"
    TARGET_DIR="${1:-${REPO_ROOT}/backups/migration-${STAMP}}"
    mkdir -p "$TARGET_DIR"
    ABS_TARGET="$(cd "$TARGET_DIR" && pwd)"

    echo "[1/4] Ensuring PostgreSQL container is running..."
    docker compose up -d postgres >/dev/null
    wait_postgres "$DB_NAME"

    MIG_COUNT="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "SELECT CASE WHEN to_regclass('public.schema_migrations') IS NOT NULL THEN (SELECT count(*) FROM public.schema_migrations) ELSE 0 END;" | tr -d '[:space:]')"
    if [[ "${MIG_COUNT:-0}" -eq 0 ]]; then
      echo "No applied migrations found in public.schema_migrations. Refusing to export." >&2
      exit 1
    fi

    echo "[2/4] Dumping PostgreSQL database '${DB_NAME}'..."
    docker compose exec -T postgres pg_dump -U postgres -d "$DB_NAME" -Fc -f /tmp/feeliq_backup.dump
    docker compose cp postgres:/tmp/feeliq_backup.dump "${ABS_TARGET}/postgres.dump"
    docker compose exec -T postgres rm -f /tmp/feeliq_backup.dump || true

    echo "[3/4] Archiving uploaded files from timetable-data (/data)..."
    docker compose run --rm --no-deps --entrypoint sh \
      -v "${ABS_TARGET}:/backup" \
      mcp-api \
      -c "tar czf /backup/timetable-data.tar.gz --exclude=timetable_analyzer.sqlite3 -C /data ."

    echo "[4/4] Writing manifest.json..."
    DUMP_SHA="$(sha256_of "${ABS_TARGET}/postgres.dump")"
    FILES_SHA="$(sha256_of "${ABS_TARGET}/timetable-data.tar.gz")"
    DUMP_BYTES="$(wc -c < "${ABS_TARGET}/postgres.dump" | tr -d '[:space:]')"
    FILES_BYTES="$(wc -c < "${ABS_TARGET}/timetable-data.tar.gz" | tr -d '[:space:]')"
    CREATED_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    ROW_COUNTS_JSON="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "
      SELECT json_build_object(
        'access.api_users', (SELECT count(*) FROM access.api_users),
        'access.api_keys', (SELECT count(*) FROM access.api_keys),
        'access.admin_users', (SELECT count(*) FROM access.admin_users),
        'core.documents', (SELECT count(*) FROM core.documents),
        'core.pages', (SELECT count(*) FROM core.pages),
        'core.timetables', (SELECT count(*) FROM core.timetables),
        'core.timetable_versions', (SELECT count(*) FROM core.timetable_versions),
        'schedule.schedule_slots', (SELECT count(*) FROM schedule.schedule_slots),
        'telemetry.api_activity', (SELECT count(*) FROM telemetry.api_activity)
      );
    " | tr -d '[:space:]')"
    MIGS_JSON="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "SELECT COALESCE(json_agg(version ORDER BY version), '[]'::json) FROM public.schema_migrations;" | tr -d '[:space:]')"

    cat > "${ABS_TARGET}/manifest.json" <<EOF
{
  "format_version": 1,
  "created_at_utc": "${CREATED_UTC}",
  "postgres_db": "${DB_NAME}",
  "mcp_key_pepper_configured": ${HAS_PEPPER},
  "postgres_dump_sha256": "${DUMP_SHA}",
  "postgres_dump_bytes": ${DUMP_BYTES},
  "timetable_data_sha256": "${FILES_SHA}",
  "timetable_data_bytes": ${FILES_BYTES},
  "schema_migrations": ${MIGS_JSON},
  "row_counts": ${ROW_COUNTS_JSON}
}
EOF

    echo "Export complete: ${ABS_TARGET}"
    echo "Copy this folder and .env securely to the destination machine (never commit them to GitHub)."
    ;;

  import)
    if [[ $# -lt 1 ]]; then
      echo "Usage: $0 import <backup_dir> [--force] [--skip-build]" >&2
      exit 1
    fi
    SOURCE_DIR="$1"
    shift
    FORCE="false"
    SKIP_BUILD="false"
    for arg in "$@"; do
      case "$arg" in
        --force) FORCE="true" ;;
        --skip-build) SKIP_BUILD="true" ;;
        *) echo "Unknown flag: $arg" >&2; exit 1 ;;
      esac
    done

    if [[ ! -d "$SOURCE_DIR" ]]; then
      echo "Backup directory not found: $SOURCE_DIR" >&2
      exit 1
    fi
    ABS_SOURCE="$(cd "$SOURCE_DIR" && pwd)"
    for req in postgres.dump timetable-data.tar.gz manifest.json; do
      if [[ ! -f "${ABS_SOURCE}/${req}" ]]; then
        echo "Required backup file missing: ${ABS_SOURCE}/${req}" >&2
        exit 1
      fi
    done

    echo "[1/6] Verifying backup SHA-256 checksums..."
    EXPECTED_DUMP_SHA="$(grep -o '"postgres_dump_sha256":[[:space:]]*"[^"]*"' "${ABS_SOURCE}/manifest.json" | cut -d '"' -f 4)"
    EXPECTED_FILES_SHA="$(grep -o '"timetable_data_sha256":[[:space:]]*"[^"]*"' "${ABS_SOURCE}/manifest.json" | cut -d '"' -f 4)"
    EXPECTED_PEPPER="$(grep -o '"mcp_key_pepper_configured":[[:space:]]*[a-z]*' "${ABS_SOURCE}/manifest.json" | awk '{print $2}')"
    ACTUAL_DUMP_SHA="$(sha256_of "${ABS_SOURCE}/postgres.dump")"
    ACTUAL_FILES_SHA="$(sha256_of "${ABS_SOURCE}/timetable-data.tar.gz")"
    if [[ "$ACTUAL_DUMP_SHA" != "$EXPECTED_DUMP_SHA" ]]; then
      echo "Checksum mismatch on postgres.dump" >&2
      exit 1
    fi
    if [[ "$ACTUAL_FILES_SHA" != "$EXPECTED_FILES_SHA" ]]; then
      echo "Checksum mismatch on timetable-data.tar.gz" >&2
      exit 1
    fi
    if [[ "$EXPECTED_PEPPER" == "true" && "$HAS_PEPPER" != "true" ]]; then
      echo "Source .env had MCP_KEY_PEPPER set, but target .env does not. Copy MCP_KEY_PEPPER first." >&2
      exit 1
    fi

    echo "[2/6] Preparing PostgreSQL before restore..."
    docker compose up --no-start
    docker compose up -d postgres
    wait_postgres "$DB_NAME"

    EXISTING_MIG="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "SELECT to_regclass('public.schema_migrations') IS NOT NULL;" | tr -d '[:space:]')"
    if [[ "$EXISTING_MIG" == "t" && "$FORCE" != "true" ]]; then
      USERS_CNT="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "SELECT CASE WHEN to_regclass('access.api_users') IS NOT NULL THEN (SELECT count(*) FROM access.api_users) ELSE 0 END;" | tr -d '[:space:]')"
      DOCS_CNT="$(docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -tAc "SELECT CASE WHEN to_regclass('core.documents') IS NOT NULL THEN (SELECT count(*) FROM core.documents) ELSE 0 END;" | tr -d '[:space:]')"
      if [[ "${USERS_CNT:-0}" -gt 0 || "${DOCS_CNT:-0}" -gt 0 ]]; then
        echo "Target DB already has data (${USERS_CNT} api_users, ${DOCS_CNT} documents). Re-run with --force to replace." >&2
        exit 1
      fi
    fi

    echo "[3/6] Stopping API/web services and restoring PostgreSQL..."
    docker compose stop mcp-api admin-api web admin-web || true
    if [[ "$EXISTING_MIG" == "t" || "$FORCE" == "true" ]]; then
      docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -v ON_ERROR_STOP=1 -c \
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '${DB_NAME}' AND pid <> pg_backend_pid(); DROP SCHEMA IF EXISTS access, core, schedule, telemetry, platform, extensions CASCADE; DROP TABLE IF EXISTS public.schema_migrations CASCADE;"
    fi
    docker compose cp "${ABS_SOURCE}/postgres.dump" postgres:/tmp/feeliq_backup.dump
    docker compose exec -T postgres pg_restore -U postgres -d "$DB_NAME" --no-owner --no-privileges --exit-on-error /tmp/feeliq_backup.dump
    docker compose exec -T postgres rm -f /tmp/feeliq_backup.dump || true

    echo "[4/6] Restoring uploaded files into timetable-data (/data)..."
    docker compose run --rm --no-deps --entrypoint sh \
      -v "${ABS_SOURCE}:/backup:ro" \
      mcp-api \
      -c "find /data -mindepth 1 -delete && tar xzf /backup/timetable-data.tar.gz -C /data"

    echo "[5/6] Starting remaining Docker services..."
    if [[ "$SKIP_BUILD" == "true" ]]; then
      docker compose up -d
    else
      docker compose up --build -d
    fi

    echo "[6/6] Import complete. Verified restored tables:"
    docker compose exec -T postgres psql -U postgres -d "$DB_NAME" -c "SELECT version FROM public.schema_migrations ORDER BY version;"
    ;;

  *)
    echo "Unknown action '$ACTION'. Use 'export' or 'import'." >&2
    exit 1
    ;;
esac
