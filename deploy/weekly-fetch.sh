#!/usr/bin/env bash
# Weekly (Sunday 18:00 Sri Lanka time): retry HARTI daily bulletins of the last 60 days that are
# still missing. Older gaps are left alone, so the VM never re-downloads years of PDFs.
set -uo pipefail
cd "$(dirname "$0")/.."
exec docker compose run --rm -T job govi backfill-harti-daily --from "$(date -d '60 days ago' +%F)"
