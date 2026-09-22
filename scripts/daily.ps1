# =============================================================================
# 產生今天的簡報並送到 Telegram。這支是給 Windows 工作排程器叫的。
#
#   .\scripts\daily.ps1              跑一次，輸出同時進畫面與 log
#   .\scripts\daily.ps1 -Quiet       只寫 log，不印到畫面（排程器用這個）
#   .\scripts\daily.ps1 -DryRun      只印出來、不送 Telegram（還是會呼叫 AI）
#
# 要排成每天早上自動跑：.\scripts\schedule.ps1 -Job daily
# =============================================================================

param(
    [switch]$Quiet,
    [switch]$DryRun
)

. "$PSScriptRoot\_common.ps1"

$root = Get-Root
$python = Assert-Python -RequireVenv
Import-DotEnv

$dataDir = Join-Path $root 'data'
if (-not (Test-Path $dataDir)) {
    New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
}

$log = Join-Path $dataDir 'daily.log'

# log 超過 5 MB 就轉存一份舊的，跟 fetch.ps1 一樣。
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
    Move-Item $log "$log.1" -Force
}

$cliArgs = @('-m', 'newsdesk.cli', 'daily')
if ($DryRun) { $cliArgs += '--dry-run' }

$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$header = "`r`n===== $stamp  開始產生簡報 ====="

Push-Location $root
try {
    Add-Content -LiteralPath $log -Value $header -Encoding UTF8

    # 2>&1 把 Python 的 stderr 也收進來：排程跑失敗時，原因通常就在 stderr。
    $output = & $python @cliArgs 2>&1 | ForEach-Object { $_.ToString() }
    $code = $LASTEXITCODE

    if ($output) {
        Add-Content -LiteralPath $log -Value $output -Encoding UTF8
        if (-not $Quiet) { $output | ForEach-Object { Write-Host $_ } }
    }

    $done = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    Add-Content -LiteralPath $log -Value "===== $done  結束（exit $code）=====" -Encoding UTF8
} finally {
    Pop-Location
}

if (-not $Quiet) {
    Write-Host ""
    Write-Host "  log：$log" -ForegroundColor DarkGray
}

exit $code
