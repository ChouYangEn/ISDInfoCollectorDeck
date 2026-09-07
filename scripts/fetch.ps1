# =============================================================================
# 抓一輪。這支是給 Windows 工作排程器叫的（等同於 macOS/Linux 的 cron job）。
#
#   .\scripts\fetch.ps1              抓一輪，輸出同時進畫面與 log
#   .\scripts\fetch.ps1 -Quiet       只寫 log，不印到畫面（排程器用這個）
#   .\scripts\fetch.ps1 -Source technews,hn_front
#                                    只抓指定來源。多個用逗號 —— PowerShell 的
#                                    陣列是這樣寫的，重複給 -Source 會被拒絕。
#
# 要排成每天自動跑：.\scripts\schedule.ps1
#
# 這樣就算你好幾天沒開瀏覽器，資料還是每天都有抓下來。
# =============================================================================

param(
    [switch]$Quiet,
    [string[]]$Source
)

. "$PSScriptRoot\_common.ps1"

$root = Get-Root
$python = Assert-Python -RequireVenv
Import-DotEnv

$dataDir = Join-Path $root 'data'
if (-not (Test-Path $dataDir)) {
    New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
}

$log = Join-Path $dataDir 'fetch.log'

# log 超過 5 MB 就轉存一份舊的。不做輪替的話跑一年會變成幾百 MB。
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
    Move-Item $log "$log.1" -Force
}

$sources = Split-ListArg $Source
$cliArgs = @('-m', 'newsdesk.cli', 'fetch')
foreach ($s in $sources) { $cliArgs += @('--source', $s) }

$stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
$header = "`r`n===== $stamp  開始抓取 ====="

Push-Location $root
try {
    # 輸出一律用 UTF-8 寫檔，不然中文在 log 裡會是亂碼。
    # PowerShell 5.1 的 Out-File -Encoding utf8 會加 BOM，只在檔案是新的時候有。
    Add-Content -LiteralPath $log -Value $header -Encoding UTF8

    # 2>&1 把 Python 的 stderr 也收進來；排程跑失敗的時候，
    # 原因通常就在 stderr，不收就等於什麼都查不到。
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
