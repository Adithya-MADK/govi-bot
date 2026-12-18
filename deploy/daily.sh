#!/usr/bin/env bash
# Daily job (19:00 Sri Lanka time): new prices and weather, then the bot's forecasts.
set -uo pipefail
cd "$(dirname "$0")/.."
docker compose run --rm -T job govi update-daily
s1=$?
docker compose run --rm -T job govi forecast-all
s2=$?
echo "update-daily exit $s1, forecast-all exit $s2"
exit $(( s1 || s2 ))
