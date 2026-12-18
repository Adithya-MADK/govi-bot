# Weekly, on the laptop (Task Scheduler "govi train-weekly", Sunday 20:00):
#   1. check SSH to the VM; stop without touching anything if it fails
#   2. dump the VM database (kept on the VM as backups/govibot.dump) and download it
#   3. restore it into the laptop Postgres (replaces the laptop data; one transaction)
#   4. train (about 5 minutes, 2.7 GB RAM: too much for the VM)
#   5. upload the model to the VM, switch to it and rebuild the bot's forecasts
# Everything is logged to ~\govi-train.log. See DEPLOYMENT.md.
param(
    [string]$Vm = 'azureuser@20.214.227.106',
    [string]$Key = "$env:USERPROFILE\.ssh\foody-vm_key.pem",
    [string]$Log = "$env:USERPROFILE\govi-train.log"
)
$ErrorActionPreference = 'Continue'
# Task Scheduler may not have Docker Desktop and uv on PATH
foreach ($dir in "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin",
                 "$env:LOCALAPPDATA\Programs\Python\Python313\Scripts",
                 "$env:USERPROFILE\.local\bin", "$env:SystemRoot\System32\OpenSSH") {
    if ((Test-Path $dir) -and ($env:Path -notlike "*$dir*")) { $env:Path = "$dir;$env:Path" }
}
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:PYTHONIOENCODING = 'utf-8'
$sshOpts = @('-i', $Key, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=20',
             '-o', 'ServerAliveInterval=30')

function Write-Log([string]$Message) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message" | Out-File -FilePath $Log -Append -Encoding utf8
}
function Stop-Run([string]$Message) {
    Write-Log "FAILED: $Message"
    exit 1
}

Write-Log '=== weekly training started'

# 1. SSH first, so nothing on the laptop changes when the VM cannot be reached
& ssh @sshOpts $Vm 'test -f ~/govi-bot/compose.yaml'
if ($LASTEXITCODE -ne 0) {
    Stop-Run 'SSH to VM failed: check NSG rule IP / WARP. Laptop database not changed.'
}

# 2. Dump on the VM, then download
& ssh @sshOpts $Vm 'cd ~/govi-bot && docker compose exec -T db pg_dump -U govi -Fc -f /backups/govibot.dump govibot'
if ($LASTEXITCODE -ne 0) { Stop-Run 'pg_dump on the VM failed. Laptop database not changed.' }
$dump = Join-Path $env:TEMP 'govibot-vm.dump'
& scp @sshOpts "${Vm}:govi-bot/backups/govibot.dump" $dump
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $dump) -or (Get-Item $dump).Length -lt 10MB) {
    Stop-Run 'Downloading the VM dump failed. Laptop database not changed.'
}
Write-Log "downloaded VM dump ($([math]::Round((Get-Item $dump).Length / 1MB)) MB)"

# 3. Restore into the laptop Postgres, in one transaction: on error nothing changes
& docker compose up -d db
$ready = $false
foreach ($i in 1..60) {
    & docker compose exec -T db pg_isready -U govi -d govibot | Out-Null
    if ($LASTEXITCODE -eq 0) { $ready = $true; break }
    Start-Sleep -Seconds 2
}
if (-not $ready) { Stop-Run 'Laptop Postgres did not start (is Docker Desktop running?). Laptop database not changed.' }
& docker compose cp $dump db:/tmp/govibot.dump
& docker compose exec -T db pg_restore --list /tmp/govibot.dump | Out-Null
if ($LASTEXITCODE -ne 0) { Stop-Run 'The VM dump is not readable. Laptop database not changed.' }
& docker compose exec -T db pg_restore -U govi -d govibot --clean --if-exists --no-owner --single-transaction /tmp/govibot.dump
if ($LASTEXITCODE -ne 0) { Stop-Run 'Restore failed and was rolled back. Laptop database not changed.' }
& docker compose exec -T db rm -f /tmp/govibot.dump
Write-Log 'laptop database now matches the VM'

# 4. Train
cmd /c "uv run govi train >> `"$Log`" 2>&1"
if ($LASTEXITCODE -ne 0) { Stop-Run 'govi train failed (see above). The VM keeps its current model.' }
$version = (Get-Content models\LATEST -Raw).Trim()

# 5. Upload, switch the VM to the new model, rebuild the bot's forecasts
& scp @sshOpts -r "models\$version" "${Vm}:govi-bot/models/"
if ($LASTEXITCODE -ne 0) { Stop-Run "Uploading model $version failed. The VM keeps its current model." }
& ssh @sshOpts $Vm "cd ~/govi-bot && echo $version > models/LATEST.tmp && mv models/LATEST.tmp models/LATEST && deploy/forecast.sh"
if ($LASTEXITCODE -ne 0) { Stop-Run "Model $version uploaded, but rebuilding the forecasts on the VM failed." }
Write-Log "=== done: model $version is live on the VM"
