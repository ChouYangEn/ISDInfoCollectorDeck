# =============================================================================
# 第一次安裝。只要跑這一支。
#
#   PowerShell 裡執行：
#       .\scripts\setup.ps1
#
#   如果出現「因為這個系統上已停用指令碼執行」，用這行繞過（只影響這次）：
#       powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
# =============================================================================

. "$PSScriptRoot\_common.ps1"

$root = Get-Root
$venv = Join-Path $root '.venv'
$venvPython = Join-Path $venv 'Scripts\python.exe'

Write-Host ""
Write-Host "  情報桌 · 安裝" -ForegroundColor White
Write-Host "  $root"

# --- 1. Python ---------------------------------------------------------------
Write-Step "檢查 Python"
$python = Assert-Python
$version = & $python -c "import sys; print('%d.%d.%d' % sys.version_info[:3])"
Write-Host "    $python  ($version)"

$tooOld = & $python -c "import sys; print(1 if sys.version_info < (3, 10) else 0)"
if ($tooOld -eq '1') {
    Write-Bad "需要 Python 3.10 以上，這個是 $version。"
    Write-Host "  到 https://www.python.org/downloads/windows/ 裝新版再回來。"
    exit 1
}

# --- 2. 虛擬環境 -------------------------------------------------------------
if (Test-Path $venvPython) {
    Write-Step "虛擬環境已經存在，跳過建立"
} else {
    Write-Step "建立虛擬環境 .venv"
    & $python -m venv $venv
    if ($LASTEXITCODE -ne 0) {
        Write-Bad "建立失敗。如果錯誤訊息提到 ensurepip，裝 Python 時要勾 pip。"
        exit 1
    }
}

# --- 3. 相依套件 -------------------------------------------------------------
Write-Step "安裝相依套件（第一次會比較久，trafilatura 有點大）"
& $venvPython -m pip install --upgrade pip --quiet
& $venvPython -m pip install -r (Join-Path $root 'requirements.txt')
if ($LASTEXITCODE -ne 0) {
    Write-Bad "套件安裝失敗，把上面的錯誤訊息貼出來看。"
    exit 1
}

# --- 4. .env -----------------------------------------------------------------
$envFile = Join-Path $root '.env'
if (Test-Path $envFile) {
    Write-Step ".env 已經有了，沒有動它"
} else {
    Copy-Item (Join-Path $root '.env.example') $envFile
    Write-Step "從 .env.example 複製出 .env"
    Write-Warn "要用 AI 摘要的話，把 ANTHROPIC_API_KEY 填進 .env"
}

# --- 5. 資料夾與資料庫 -------------------------------------------------------
Write-Step "初始化資料庫"
& $venvPython -c "from newsdesk import db, sources; db.init_db(); print('  ', sources.sync_to_db())"

# --- 完成 --------------------------------------------------------------------
Write-Host ""
Write-Host "  裝好了。" -ForegroundColor Green
Write-Host ""
Write-Host "  接下來："
Write-Host "    .\start.cmd                    開起來看看（或 .\scripts\start.ps1）"
Write-Host "    .\scripts\fetch.ps1            手動抓一輪"
Write-Host "    .\scripts\schedule.ps1         設定每天自動抓（Windows 工作排程器）"
Write-Host ""
Write-Host "  先確認來源還活著："
Write-Host "    .venv\Scripts\python.exe -m newsdesk.cli doctor"
Write-Host ""
