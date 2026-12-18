#!/bin/sh
# Migrate, optionally seed the demo tenants (only if DEMO_PASSWORD is provided at runtime), then run CMD.
set -e
python -c "from app.migrate import upgrade_db; upgrade_db()"
if [ "${SEED_DEMO:-false}" = "true" ]; then
  if [ -n "${DEMO_PASSWORD:-}" ]; then
    # --no-process: the worker (separate service or in-process) picks the jobs up from the durable queue.
    python -m scripts.seed_demo --fixtures /app/fixtures --no-process || echo "demo seed failed (continuing)"
  else
    echo "SEED_DEMO=true but DEMO_PASSWORD is empty: skipping demo seed"
  fi
fi
exec "$@"
