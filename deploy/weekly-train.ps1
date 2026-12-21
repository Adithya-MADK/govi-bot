# Weekly, on the laptop (Task Scheduler "govi train-weekly", Sunday 20:00):
#   0. set the source of the Azure NSG rule "SSH-MyIP" to this laptop's public IP (one /32), if it changed
#   1. check SSH to the VM; stop without touching anything if it fails
#   2. dump the VM database (kept on the VM as backups/govibot.dump) and download it
#   3. restore it into the laptop Postgres (replaces the laptop data; one transaction)
#   4. train (about 5 minutes, 2.7 GB RAM: too much for the VM)
#   5. upload the model to the VM, switch to it and rebuild the bot's forecasts
# Everything is logged to ~\govi-train.log. See DEPLOYMENT.md.
# -CheckOnly stops after step 1 (it still corrects the NSG rule if the IP changed).
param(
    [string]$Vm = 'azureuser@20.214.227.106',
    [string]$Key = "$env:USERPROFILE\.ssh\foody-vm_key.pem",
    [string]$Log = "$env:USERPROFILE\govi-train.log",
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Continue'
# Task Scheduler may not have Docker Desktop and uv on PATH
foreach ($dir in "$env:LOCALAPPDATA\Programs\DockerDesktop\resources\bin",
                 "$env:LOCALAPPDATA\Programs\Python\Python313\Scripts",
                 "$env:USERPROFILE\.local\bin", "$env:SystemRoot\System32\OpenSSH",
                 "$env:ProgramFiles\Microsoft SDKs\Azure\CLI2\wbin") {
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

$nsgName = 'foody-vm-nsg'
$ruleName = 'SSH-MyIP'

# Runs az and returns its output as text. Errors go to the log; the caller checks $LASTEXITCODE.
function Invoke-Az([string[]]$AzArgs) {
    $out = & az @AzArgs 2>&1
    foreach ($e in @($out | Where-Object { $_ -is [Management.Automation.ErrorRecord] })) {
        if ("$e".Trim()) { Write-Log "az: $("$e".Trim())" }
    }
    (@($out | Where-Object { $_ -isnot [Management.Automation.ErrorRecord] }) -join "`n").Trim()
}

# This laptop's public IPv4 address. Stops unless two services agree on one public address.
function Get-PublicIp {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    try {
        $web = @{ UseBasicParsing = $true; TimeoutSec = 20; ErrorAction = 'Stop' }
        $trace = "$((Invoke-WebRequest 'https://1.1.1.1/cdn-cgi/trace' @web).Content)"
        $second = "$((Invoke-WebRequest 'https://checkip.amazonaws.com' @web).Content)".Trim()
    } catch {
        Stop-Run "Could not find the public IP ($($_.Exception.Message)). NSG rule and laptop database not changed."
    }
    # With WARP on, the address is Cloudflare's and shared with strangers: never allow it
    if ($trace -notmatch '(?m)^warp=off\s*$') {
        Stop-Run 'Cloudflare WARP seems to be on: turn it off. NSG rule and laptop database not changed.'
    }
    $first = if ($trace -match '(?m)^ip=(\S+)\s*$') { $Matches[1] } else { '' }
    if ($first -ne $second) {
        Stop-Run "Two services report different public IPs ('$first', '$second'). NSG rule and laptop database not changed."
    }
    $octet = '(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
    $private = '^(0|10|127)\.|^169\.254\.|^192\.168\.|^172\.(1[6-9]|2[0-9]|3[01])\.|^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.|^(22[4-9]|2[3-5][0-9])\.'
    if ($first -notmatch "\A$octet(\.$octet){3}\z" -or $first -match $private) {
        Stop-Run "'$first' is not a public IPv4 address. NSG rule and laptop database not changed."
    }
    $first
}

function Get-SshRule([string]$ResourceGroup) {
    $json = Invoke-Az @('network', 'nsg', 'rule', 'show', '--resource-group', $ResourceGroup,
                        '--nsg-name', $nsgName, '--name', $ruleName, '--output', 'json')
    if ($LASTEXITCODE -ne 0 -or -not $json) {
        Stop-Run "Could not read NSG rule $ruleName (see above). Laptop database not changed."
    }
    $json | ConvertFrom-Json
}
# Azure keeps one address in sourceAddressPrefix and several in sourceAddressPrefixes
function Get-RuleSources($Rule) {
    @($Rule.sourceAddressPrefix) + @($Rule.sourceAddressPrefixes) | Where-Object { $_ }
}
# Everything in the rule except its source, to check that an update changed nothing else
function Get-RuleRest($Rule) {
    $Rule | Select-Object * -ExcludeProperty sourceAddressPrefix, sourceAddressPrefixes, etag, provisioningState |
        ConvertTo-Json -Depth 10 -Compress
}

# Points the NSG rule at the current public IP. Returns $true if it had to change the rule.
function Update-SshRule {
    if (-not (Get-Command az -ErrorAction SilentlyContinue)) {
        Stop-Run 'Azure CLI is not installed: run "winget install --exact --id Microsoft.AzureCLI", then "az login". Laptop database not changed.'
    }
    $ip = Get-PublicIp
    # Asks for a token (not printed), so an expired login is noticed too
    $null = Invoke-Az @('account', 'get-access-token', '--output', 'none')
    if ($LASTEXITCODE -ne 0) {
        Stop-Run 'Azure CLI is not logged in: run "az login". Laptop database not changed.'
    }
    $found = Invoke-Az @('network', 'nsg', 'list', '--query', "[?name=='$nsgName'].resourceGroup", '--output', 'tsv')
    if ($LASTEXITCODE -ne 0) { Stop-Run 'Could not list the NSGs (see above). Laptop database not changed.' }
    $groups = @($found -split '\s+' | Where-Object { $_ })
    if ($groups.Count -ne 1) {
        Stop-Run "Expected one NSG named $nsgName, found $($groups.Count): check the subscription with `"az account show`". Laptop database not changed."
    }
    $rule = Get-SshRule $groups[0]
    $old = @(Get-RuleSources $rule)
    $ports = @(@($rule.destinationPortRange) + @($rule.destinationPortRanges) | Where-Object { $_ })
    if ($rule.direction -ne 'Inbound' -or $rule.access -ne 'Allow' -or ($ports -join ',') -ne '22' -or $old.Count -ne 1) {
        Stop-Run "NSG rule $ruleName is not 'inbound, allow, port 22, one source': check it in the Azure Portal. Rule and laptop database not changed."
    }
    if ($old[0] -eq $ip -or $old[0] -eq "$ip/32") {
        Write-Log "NSG rule $ruleName already allows the current IP"
        return $false
    }

    # The only change this script makes in Azure: the source of this one rule, always a single /32
    $null = Invoke-Az @('network', 'nsg', 'rule', 'update', '--resource-group', $groups[0], '--nsg-name', $nsgName,
                        '--name', $ruleName, '--source-address-prefixes', "$ip/32", '--output', 'none')
    if ($LASTEXITCODE -ne 0) { Stop-Run "Updating NSG rule $ruleName failed (see above). Laptop database not changed." }

    $new = Get-SshRule $groups[0]
    $sources = @(Get-RuleSources $new)
    if ($sources.Count -ne 1 -or $sources[0] -notin $ip, "$ip/32" -or (Get-RuleRest $new) -ne (Get-RuleRest $rule)) {
        Stop-Run "NSG rule $ruleName is not as expected after the update: check it in the Azure Portal. Laptop database not changed."
    }
    Write-Log "NSG rule $ruleName source changed: $($old[0]) -> $ip/32"
    $true
}

Write-Log '=== weekly training started'

# 0. The home IP changes now and then; the VM accepts SSH only from the IP in the NSG rule
$ruleChanged = Update-SshRule

# 1. SSH first, so nothing on the laptop changes when the VM cannot be reached.
#    A changed rule can take a moment to apply, so try for longer then.
$tries = if ($ruleChanged) { 6 } else { 1 }
foreach ($i in 1..$tries) {
    if ($i -gt 1) { Start-Sleep -Seconds 10 }
    & ssh @sshOpts $Vm 'test -f ~/govi-bot/compose.yaml'
    if ($LASTEXITCODE -eq 0) { break }
}
if ($LASTEXITCODE -ne 0) {
    Stop-Run 'SSH to VM failed: check NSG rule IP / WARP. Laptop database not changed.'
}
if ($CheckOnly) {
    Write-Log '=== check only: SSH to the VM works, nothing else done'
    exit 0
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
