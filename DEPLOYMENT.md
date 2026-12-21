# Deployment

Govi Bot runs on the Azure VM that also hosts Foody. The bot and the daily jobs run there 24/7.
Weekly training runs on the laptop, because it needs more memory than the VM has.

No secrets are in this file or in git. They are only in `~/govi-bot/.env` on the VM (mode 600) and
in `.env` on the laptop.

## Overview

| Where | What | When (Sri Lanka time) |
|---|---|---|
| VM, container `govi-bot-1` | Telegram bot (long polling, no open ports) | always |
| VM, container `govi-db-1` | Postgres 16, internal network only | always |
| VM, timer `govi-daily` | `update-daily` (CBSL, Dambulla, weather, HARTI), then `forecast-all` | 19:00 every day |
| VM, timer `govi-forecast` | `forecast-all` for the new day | 00:05 every day |
| VM, timer `govi-weekly-fetch` | `backfill-harti-daily` for the last 60 days | Sunday 18:00 |
| Laptop, task `govi train-weekly` | copy VM database → train → upload model → `forecast-all` on the VM | Sunday 20:00 |

How the pieces fit:
- `govi forecast-all` computes every forecast once and writes `data/bot/forecasts.json`.
- The bot only reads that file. It does not load pandas, LightGBM or the database, so it stays small.
- Forecasts use the last 800 days of prices. The features look back at most 365 days, and the
  results are identical to using all history (checked on all 227 series).

The VM's database is the source of truth. Every week the laptop replaces its own database with a
copy of the VM's before training.

## The VM

- **Host:** `azureuser@20.214.227.106` (foody-adithya.koreacentral.cloudapp.azure.com).
- **Size:** Standard_B2ts_v2: 2 vCPU, 1 GiB RAM (835 MiB usable), 2 GiB swap, 29 GB disk, Ubuntu 24.04.
- **Clock:** the VM clock is UTC. The timers name `Asia/Colombo` themselves, and the containers use
  `TZ=Asia/Colombo`.
- **Connecting:** SSH works only from the IP in the NSG inbound rule for port 22 (Azure Portal →
  VM → Networking).
  - If your home IP changes, or Cloudflare WARP is on, SSH times out.
  - Update the rule to "My IP address", or turn WARP off. The weekly training updates the rule by
    itself (see "The laptop"); to do only that, run
    `powershell -ExecutionPolicy Bypass -File deploy\weekly-train.ps1 -CheckOnly`.

  ```sh
  ssh -i ~/.ssh/foody-vm_key.pem azureuser@20.214.227.106
  ```

### Files on the VM (`~/govi-bot`)

| Path | What |
|---|---|
| `compose.yaml` | copy of [deploy/compose.yaml](deploy/compose.yaml); Compose project `govi` |
| `.env` | `TELEGRAM_BOT_TOKEN`, `POSTGRES_PASSWORD`, `DATABASE_URL`, `USER_AGENT` (mode 600) |
| `deploy/` | job scripts, `status.sh`, systemd units (copied to `/etc/systemd/system`) |
| `data/bot/` | `forecasts.json`, `usage.jsonl` (anonymous questions), `users.json` (languages, hashed ids), `salt` |
| `data/raw/` | PDFs downloaded by the daily job |
| `models/` | model folders uploaded by the laptop, and `LATEST` |
| `backups/` | `govibot.dump`: the weekly database dump the laptop downloads (also a backup) |

### Memory budget

Measured on the VM on 2026-12-18:

| | Limit | Measured |
|---|---|---|
| Foody (caddy, api, postgres) | none, untouched | about 72 MiB |
| `govi-db-1` | 256 MiB (+256 MiB swap) | 63 MiB |
| `govi-bot-1` | 128 MiB (+128 MiB swap) | see the end of this file |
| `job` (only while a job runs) | 600 MiB (+600 MiB swap) | `forecast-all`: peak 248 MiB, 40 s |
| Weekly training | not on the VM | 2.7 GB peak, 5 min on the laptop |

- All Govi containers have `oom_score_adj: 500`, so if the VM ever runs out of memory, the kernel
  stops a Govi container before Foody.
- Docker logs are capped at 3 × 10 MB per Govi container. The settings of the Docker daemon, which
  Foody shares, are unchanged.
- The timers' output goes to the systemd journal, which rotates by itself.

## Is it healthy?

```sh
ssh -i ~/.ssh/foody-vm_key.pem azureuser@20.214.227.106 '~/govi-bot/deploy/status.sh'
```

It shows:
- the Govi containers;
- memory per container (Foody's too);
- whether Foody answers;
- the timers and their last result;
- the forecasts' date and the model's age;
- questions in the last 24 hours;
- free RAM, swap and disk.

More detail:

```sh
journalctl -u govi-daily -n 50          # last daily job
journalctl -u govi-forecast -n 20
docker logs --tail 50 govi-bot-1        # the bot
tail -5 ~/govi-bot/data/bot/usage.jsonl # latest questions
```

On the laptop, `~\govi-train.log` shows the weekly training. A failed SSH check is logged as
`FAILED: SSH to VM failed: check NSG rule IP / WARP. Laptop database not changed.`

Before that check, the log says what happened to the firewall rule:
- `NSG rule SSH-MyIP already allows the current IP` or `NSG rule SSH-MyIP source changed: <old> -> <new>/32`;
- `FAILED: Azure CLI is not installed` or `FAILED: Azure CLI is not logged in`: see "The laptop";
- `FAILED: Cloudflare WARP seems to be on`: turn WARP off, then run the task again.

## Updating the code

Build on the laptop and send the image to the VM. The VM never builds, so it has no build-time
memory spike next to Foody.

```sh
# laptop, in the repo
docker build -f deploy/Dockerfile -t govi-bot:$(git rev-parse --short HEAD) -t govi-bot:latest .
docker save govi-bot:latest | gzip -1 | ssh -i ~/.ssh/foody-vm_key.pem azureuser@20.214.227.106 'gunzip | docker load'
git archive HEAD deploy | ssh -i ~/.ssh/foody-vm_key.pem azureuser@20.214.227.106 'cd ~/govi-bot && tar -xf - && cp deploy/compose.yaml compose.yaml'

# VM
cd ~/govi-bot && docker compose up -d bot
# only if deploy/systemd changed:
sudo cp deploy/systemd/govi-* /etc/systemd/system/ && sudo systemctl daemon-reload
```

- The upload is about 700 MB compressed and took 16 minutes from home. Only the changed layers are
  sent if you push the image to a registry, but plain `docker save` always sends everything.
- `config/bot_text.yaml` and `config/crop_aliases.yaml` are inside the image, so a wording change
  also needs a rebuild and upload.

**Rollback.** Each build is also tagged with its commit. On the VM:

```sh
docker tag govi-bot:<old-commit> govi-bot:latest && docker compose up -d bot
```

To go back to an older model, write its folder name into `models/LATEST`, then run
`deploy/forecast.sh`.

## First install (done on 2026-12-18; repeat only for a new VM)

1. Copy the files and create the folders:

   ```sh
   git archive HEAD deploy | ssh ... 'mkdir -p ~/govi-bot && cd ~/govi-bot && tar -xf - && cp deploy/compose.yaml compose.yaml && mkdir -p data/bot models backups'
   ```

2. Write `~/govi-bot/.env` (chmod 600):
   - the bot token;
   - a new random `POSTGRES_PASSWORD`;
   - `DATABASE_URL=postgresql+psycopg://govi:<password>@db:5432/govibot`;
   - `USER_AGENT`.
3. Send the image (see "Updating the code").
4. Database:
   1. On the laptop: `docker compose exec -T db pg_dump -U govi -Fc -f /tmp/govibot.dump govibot`, then copy
      the dump out of the container. In Git Bash, set `MSYS_NO_PATHCONV=1` first.
   2. `scp` it to `~/govi-bot/backups/initial.dump`.
   3. On the VM: `docker compose up -d db`, then
      `docker compose exec -T db pg_restore -U govi -d govibot --no-owner --single-transaction /backups/initial.dump`.
   4. Check that the row counts match the laptop's.
5. Copy `models/<version>` with `scp -r`, write `models/LATEST`, and run `deploy/forecast.sh`.
6. Install the timers:

   ```sh
   sudo cp deploy/systemd/govi-* /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now govi-daily.timer govi-forecast.timer govi-weekly-fetch.timer
   ```

7. Stop any other copy of the bot (two copies with the same token conflict), then run
   `docker compose up -d bot`.

## The laptop

- **Weekly training:** [deploy/weekly-train.ps1](deploy/weekly-train.ps1), run by Task Scheduler
  (`govi train-weekly`, Sunday 20:00, "run as soon as possible after a missed start"). The script:
  1. sets the source of the NSG rule `SSH-MyIP` (on `foody-vm-nsg`) to the laptop's public IP, if it
     changed. It changes nothing else in Azure, and always sets a single `/32` address;
  2. tests SSH and stops if it fails;
  3. downloads the VM's dump;
  4. restores it into the laptop Postgres in one transaction;
  5. trains;
  6. uploads the model and rebuilds the forecasts on the VM.

  It needs Docker Desktop running and the Azure CLI logged in. With `-CheckOnly` it stops after step 2.
- **Azure CLI, once:** in a normal PowerShell window (not as administrator):

  ```powershell
  winget install --exact --id Microsoft.AzureCLI
  # close and reopen PowerShell, then:
  az login    # pick the subscription that contains foody-vm
  az network nsg list --query "[?name=='foody-vm-nsg'].resourceGroup" --output tsv   # prints one group
  ```

  If the last command prints nothing, choose the right subscription with
  `az account set --subscription "<name>"`. If the log says "not logged in", run `az login` again.
- **If training is missed for a while:** the bot keeps answering with the older model. After 14 days
  it adds a "may be less reliable" line.
- **Not on the laptop any more:** the `govi update-daily` task is disabled, and the laptop must not
  run `govi bot` while the VM bot runs.
- **Running the bot on the laptop for testing:** stop the VM bot first
  (`docker compose stop bot` on the VM), then run `uv run govi forecast-all` and `uv run govi bot`.
  Start the VM bot again afterwards.

## Known issues

- **CBSL refuses requests (HTTP 403).** This happens from both the laptop and the VM, and no CBSL
  report has been stored since 2025-08-26. The forecasts do not use CBSL, and the other sources work.
- **Firewall:** SSH must stay limited to your IP in the NSG. No other inbound port is needed for Govi.
