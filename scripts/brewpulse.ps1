<#
.SYNOPSIS
  BrewPulse control script (Windows PowerShell 5.1+).

.EXAMPLE
  .\scripts\brewpulse.ps1 up                     # build + start everything, print the URLs
  .\scripts\brewpulse.ps1 status                 # containers, connector state, row counts
  .\scripts\brewpulse.ps1 scenario refund_burst  # inject one anomaly scenario
  .\scripts\brewpulse.ps1 batch                  # run the batch pipeline once, now
  .\scripts\brewpulse.ps1 report                 # build today's daily reports now (they also run at 21:00)
  .\scripts\brewpulse.ps1 report 2026-12-19      # rebuild the reports for one day
  .\scripts\brewpulse.ps1 users                  # list the login accounts
  .\scripts\brewpulse.ps1 logs stream            # follow one service's logs
  .\scripts\brewpulse.ps1 web                    # React dev server with hot reload (needs Node)
  .\scripts\brewpulse.ps1 phone                  # public link, so sellers can open the photo menu in Telegram
  .\scripts\brewpulse.ps1 phone-off              # close that public link
  .\scripts\brewpulse.ps1 down                   # stop (keeps data)
  .\scripts\brewpulse.ps1 reset                  # stop and DELETE all volumes
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('up', 'down', 'status', 'scenario', 'batch', 'report', 'users', 'logs', 'web', 'phone', 'phone-off', 'reset', 'help')]
    [string]$Command = 'help',
    [Parameter(Position = 1)]
    [string]$Arg
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor DarkYellow }

function Ensure-Env {
    if (-not (Test-Path .env)) {
        Copy-Item .env.example .env
        Write-Step 'Created .env from .env.example (local demo credentials).'
    }
}

function Get-EnvValue($name) {
    $line = Get-Content .env | Where-Object { $_ -match "^$name=" } | Select-Object -First 1
    if ($line) { return $line.Split('=', 2)[1] } else { return $null }
}

function Invoke-CH($sql) {
    $user = Get-EnvValue 'CLICKHOUSE_USER'; $pass = Get-EnvValue 'CLICKHOUSE_PASSWORD'
    docker exec brewpulse-clickhouse clickhouse-client --user $user --password $pass --query $sql
}

function Show-Urls {
    Write-Host ''
    Write-Host '  Live Ops Board (React)  http://localhost:8050' -ForegroundColor Green
    Write-Host "    log in as super.admin, manager.<branch> or seller.<branch> (password: DEMO_USER_PASSWORD in .env)"
    Write-Host '    branches: bkk1 rvf ttp srp btb kpt   e.g. manager.rvf'
    Write-Host '  Metabase dashboards     http://localhost:3030   (login from .env: MB_ADMIN_EMAIL / MB_ADMIN_PASSWORD)'
    Write-Host '  Kafka UI                http://localhost:18080'
    Write-Host '  ClickHouse HTTP         http://localhost:18123'
    Write-Host '  PostgreSQL              localhost:15432'
    Write-Host ''
}

switch ($Command) {
    'up' {
        Ensure-Env
        if (-not (Test-Path data/raw) -or -not (Get-ChildItem data/raw -Filter 'sales_*.csv' -ErrorAction SilentlyContinue)) {
            Write-Step 'No historical CSV exports yet; the batch service generates them on its first run.'
        }
        Write-Step 'Building images and starting the stack (first run takes a few minutes)...'
        docker compose up -d --build
        Write-Step 'Waiting for the Live Ops Board...'
        $ok = $false
        foreach ($i in 1..60) {
            try { Invoke-WebRequest -UseBasicParsing http://localhost:8050/health -TimeoutSec 2 | Out-Null; $ok = $true; break }
            catch { Start-Sleep -Seconds 3 }
        }
        if (-not $ok) { Write-Warning 'Live board not answering yet; check: .\scripts\brewpulse.ps1 logs liveboard' }
        Show-Urls
        Write-Host '  Metabase provisions its dashboards ~1-2 minutes after it starts (metabase-init).'
    }
    'phone' {
        docker compose --profile phone up -d --no-deps miniapp
        # Always a new tunnel: after an internet cut the old one keeps running, but its link is dead.
        docker compose --profile phone up -d --no-deps --force-recreate tunnel
        if ($LASTEXITCODE -ne 0) { throw 'The public link did not start' }
        Write-Step 'The order page (and only that page) is now public. In Telegram, a seller presses New order.'
        Write-Step 'Close it with: .\scripts\brewpulse.ps1 phone-off'
    }
    'phone-off' { docker compose --profile phone rm -sf tunnel }
    'down' { docker compose --profile phone down }
    'reset' {
        $answer = Read-Host 'This deletes ALL BrewPulse data volumes. Type YES to continue'
        if ($answer -eq 'YES') { docker compose --profile phone down -v } else { Write-Host 'Cancelled.' }
    }
    'status' {
        docker compose ps --format 'table {{.Name}}\t{{.State}}\t{{.Status}}'
        Write-Step 'Debezium connector'
        try { (Invoke-RestMethod http://localhost:18083/connectors/brewpulse-postgres-source/status) | ConvertTo-Json -Depth 4 }
        catch { Write-Warning 'Kafka Connect not reachable' }
        Write-Step 'Kafka consumer groups (LAG = messages still to read)'
        docker exec brewpulse-kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --all-groups
        Write-Step 'Warehouse row counts'
        Invoke-CH @"
SELECT 'rt_orders' AS t, count() FROM brewpulse_dw.rt_orders FINAL
UNION ALL SELECT 'fact_sales_line', count() FROM brewpulse_dw.fact_sales_line
UNION ALL SELECT 'fact_inventory_daily', count() FROM brewpulse_dw.fact_inventory_daily
UNION ALL SELECT 'alerts', count() FROM brewpulse_dw.alerts FINAL
UNION ALL SELECT 'dq_issues', count() FROM brewpulse_dw.dq_issues
FORMAT PrettyCompact
"@
    }
    'scenario' {
        $valid = 'large_order', 'heavy_discount', 'price_override', 'refund_burst', 'impossible_travel'
        if ($valid -notcontains $Arg) { throw "Pick a scenario: $($valid -join ', ')" }
        docker compose exec simulator python -m simulator.pos_simulator --scenario $Arg
        Write-Step "Injected '$Arg'. Watch the anomaly feed on http://localhost:8050"
    }
    'batch' { docker compose exec batch python -m batch.run_batch }
    'report' {
        if ($Arg) { docker compose exec reports python -m reports.daily --date $Arg --no-notify }
        else { docker compose exec reports python -m reports.daily }
        Write-Step 'Open the Reports tab on http://localhost:8050 (managers only)'
    }
    'users' {
        $user = Get-EnvValue 'POSTGRES_USER'; $db = Get-EnvValue 'POSTGRES_DB'
        docker exec brewpulse-postgres psql -U $user -d $db -c @"
SELECT u.username, u.full_name, u.role, coalesce(b.branch_code, '-') AS branch, u.is_active,
       to_char(u.last_login_at AT TIME ZONE 'Asia/Phnom_Penh', 'YYYY-MM-DD HH24:MI') AS last_login
FROM app_users u LEFT JOIN branches b ON b.branch_id = u.branch_id
ORDER BY u.role = 'super_admin' DESC, b.branch_id, u.role
"@
    }
    'logs' {
        if (-not $Arg) { docker compose logs -f --tail 100 } else { docker compose logs -f --tail 100 $Arg }
    }
    'web' {
        Push-Location liveboard/web
        try {
            if (-not (Test-Path node_modules)) { npm install }
            Write-Step 'Vite dev server on http://localhost:5173 (API proxied to :8050; add ?demo for simulated data)'
            npm run dev
        } finally { Pop-Location }
    }
    default { Get-Help $PSCommandPath -Detailed }
}
