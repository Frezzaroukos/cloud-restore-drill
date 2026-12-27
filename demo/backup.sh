#!/bin/sh
# Runs inside the container. Usage: backup.sh good|damaged
# INIT=true creates the restic repository first.
set -eu

python -m restore_drill sample --out /tmp/shop
if [ "$1" = damaged ]; then
  # Keep only the start of the database, like a copy that stopped half way.
  # restic stores the broken file without any error.
  truncate -s 8192 /tmp/shop/shop.db
fi

cd /tmp/shop
if [ "${INIT:-}" = true ]; then
  restic --no-cache init
fi
# A fixed host name. Otherwise every container counts as a new host, and "restic forget"
# keeps the newest snapshots of each host.
restic --no-cache backup --host shop .
