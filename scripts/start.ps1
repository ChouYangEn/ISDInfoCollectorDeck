# =============================================================================
# 啟動情報桌。
#
#   .\scripts\start.ps1              開起來，順便開瀏覽器
#   .\scripts\start.ps1 --no-browser 不要自動開瀏覽器
#
# 專案根目錄的 start.cmd 是這支的雙擊版本，不用先開 PowerShell。
# =============================================================================

. "$PSScriptRoot\_common.ps1"

$root = Get-Root
$python = Assert-Python -RequireVenv
Import-DotEnv

Push-Location $root
try {
    # 用 & 呼叫，$args 原樣往下傳（--no-browser 之類）
    & $python (Join-Path $root 'run.py') @args
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}

# 雙擊 start.cmd 進來的時候，視窗會在程式結束的瞬間關掉，
# 錯誤訊息根本來不及看。非正常結束就停住等一下。
if ($code -ne 0 -and $env:NEWSDESK_LAUNCHED_FROM_CMD -eq '1') {
    Write-Host ""
    Write-Bad "程式以錯誤碼 $code 結束。上面的訊息就是原因。"
    Write-Host "  按 Enter 關閉這個視窗..."
    [void][Console]::ReadLine()
}

exit $code
