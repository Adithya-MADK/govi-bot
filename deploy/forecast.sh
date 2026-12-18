#!/usr/bin/env bash
# Rebuild the bot's forecasts (after midnight, and after the laptop uploads a new model).
set -uo pipefail
cd "$(dirname "$0")/.."
exec docker compose run --rm -T job govi forecast-all
