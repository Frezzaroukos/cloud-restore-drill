#!/usr/bin/env bash
# Usage: demo/run.sh good|damaged
# Backs up fake data to a local S3 server, runs the drill on it and checks its answer.
set -euo pipefail
cd "$(dirname "$0")"

mode="${1:-}"
case "$mode" in
  good) expected=0 ;;
  damaged) expected=1 ;;
  *) echo "usage: $0 good|damaged" >&2; exit 2 ;;
esac

trap 'docker compose down --volumes' EXIT
docker compose run --rm backup "$mode"

code=0
report=$(docker compose run --rm -T drill) || code=$?
echo "$report"
echo "The drill exited with $code, expected $expected."
[ "$code" -eq "$expected" ]

# Docker can exit with 1 too, so look for the broken file in the report as well.
if [ "$mode" = damaged ]; then
  grep --quiet '"shop.db: ' <<< "$report"
fi
