#!/usr/bin/env bash
# Is Govi Bot healthy? Run on the VM: ~/govi-bot/deploy/status.sh
cd "$(dirname "$0")/.."
echo "== Govi containers"
docker compose ps --format "table {{.Service}}\t{{.Status}}"
echo; echo "== Memory (all containers)"
docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}"
echo; echo "== Foody"
curl -s -o /dev/null -w "https://foody-adithya.koreacentral.cloudapp.azure.com -> HTTP %{http_code}\n" \
  --max-time 10 https://foody-adithya.koreacentral.cloudapp.azure.com
echo; echo "== Scheduled jobs (times in UTC; Sri Lanka = UTC+5:30)"
systemctl list-timers 'govi-*' --no-pager | head -n -3
for u in govi-daily govi-forecast govi-weekly-fetch; do
  systemctl show "$u.service" -p Result -p ExecMainStatus -p ExecMainExitTimestamp \
    | paste -sd' ' | sed "s/^/$u: /"
done
echo "  (details: journalctl -u govi-daily -n 50)"
echo; echo "== Forecasts and model"
python3 - <<'PY'
import datetime as dt, json, pathlib, collections
f = pathlib.Path("data/bot/forecasts.json")
if not f.exists():
    print("no forecasts file yet")
else:
    d = json.loads(f.read_text(encoding="utf-8"))
    fresh = sum(bool(a["outlooks"]) for a in d["answers"])
    model_day = dt.date.fromisoformat(d["model_version"][:10])
    print(f"forecasts for {d['issue_date']} (made {d['made_at']} UTC), {fresh} of "
          f"{len(d['answers'])} series with a recent price")
    print(f"model {d['model_version']}: trained on data to {model_day}, "
          f"{(dt.date.today() - model_day).days} days ago (the bot warns after 14)")
u = pathlib.Path("data/bot/usage.jsonl")
if u.exists():
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
    rows = [json.loads(x) for x in u.read_text(encoding="utf-8").splitlines() if x]
    recent = [r for r in rows if dt.datetime.fromisoformat(r["time"]) >= since]
    print(f"questions in the last 24 h: {len(recent)} "
          f"{dict(collections.Counter(r['outcome'] for r in recent))}; all time: {len(rows)}")
PY
echo; echo "== VM"
free -m
df -h / | tail -1 | awk '{print "disk: " $3 " used, " $4 " free (" $5 ")"}'
