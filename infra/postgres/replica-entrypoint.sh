#!/bin/bash
# Read replica (hot standby). On first start, clones the primary with pg_basebackup and then streams changes.
set -euo pipefail
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  echo "Waiting for primary ${PRIMARY_HOST}..."
  until pg_isready -h "$PRIMARY_HOST" -p 5432 -U "$POSTGRES_USER" >/dev/null 2>&1; do sleep 2; done
  export PGPASSWORD="$REPLICATION_PASSWORD"
  until pg_basebackup -h "$PRIMARY_HOST" -U replicator -D "$PGDATA" -R -X stream -P; do
    echo "Base backup failed (replication user may not exist yet), retrying..."; rm -rf "${PGDATA:?}"/*; sleep 3
  done
  chmod 700 "$PGDATA"
fi
exec postgres -c hot_standby=on
