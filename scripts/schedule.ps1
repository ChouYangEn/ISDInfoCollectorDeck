# =============================================================================
# 每天自動抓 —— Windows 工作排程器版本（等同於 macOS/Linux 的 crontab）。
#
#   .\scripts\schedule.ps1                       每天 07:00 與 19:00 各抓一次
#   .\scripts\schedule.ps1 -At 08:30,21:00       自己指定時間，可以給好幾個
#   .\scripts\schedule.ps1 -Action status        看看排程現在長怎樣
#   .\scripts\schedule.ps1 -Action remove        取消排程
#
# 不需要系統管理員權限：工作是註冊在你自己的使用者底下。
# 電腦關機或休眠而錯過的時段，開機後會補跑（StartWhenAvailable）。
# =============================================================================

param(
    [ValidateSet('install', 'remove', 'status')]
    [string]$Action = 'install',

    [string[]]$At = @('07:00', '19:00'),

    [string]$TaskName = 'Newsdesk-Fetch'
)

. "$PSScriptRoot\_common.ps1"

$root = Get-Root
$fetchScript = Join-Path $PSScriptRoot 'fetch.ps1'

# ScheduledTasks 模組是 Windows 8 / Server 2012 之後才有的
if (-not (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
    Write-Bad "這個 Windows 版本沒有 ScheduledTasks 模組。"
    Write-Host "  改用圖形介面：工作排程器 → 建立基本工作，程式填 powershell.exe，"
    Write-Host "  引數填： -NoProfile -ExecutionPolicy Bypass -File `"$fetchScript`" -Quiet"
    exit 1
}

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

# ------------------------------------------------------------------ status --
if ($Action -eq 'status') {
    if (-not $existing) {
        Write-Host ""
        Write-Host "  還沒設定排程。要設定：.\scripts\schedule.ps1"
        Write-Host ""
        exit 0
    }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    Write-Host ""
    Write-Host "  工作名稱   $TaskName"
    Write-Host "  狀態       $($existing.State)"
    Write-Host "  上次執行   $($info.LastRunTime)  (結果碼 $($info.LastTaskResult))"
    Write-Host "  下次執行   $($info.NextRunTime)"
    Write-Host "  觸發時間   $(($existing.Triggers | ForEach-Object { $_.StartBoundary }) -join ', ')"
    Write-Host ""
    Write-Host "  抓取記錄   $(Join-Path $root 'data\fetch.log')"
    Write-Host ""
    exit 0
}

# ------------------------------------------------------------------ remove --
if ($Action -eq 'remove') {
    if (-not $existing) {
        Write-Host ""
        Write-Host "  本來就沒有這個排程，不用取消。"
        Write-Host ""
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host ""
    Write-Host "  排程已取消。" -ForegroundColor Green
    Write-Host ""
    exit 0
}

# ----------------------------------------------------------------- install --
Assert-Python -RequireVenv | Out-Null

$times = Split-ListArg $At
if (-not $times) { $times = @('07:00', '19:00') }

$triggers = @()
foreach ($time in $times) {
    try {
        $triggers += New-ScheduledTaskTrigger -Daily -At $time
    } catch {
        Write-Bad "看不懂的時間格式：$time（要像 07:00 或 19:30）"
        exit 1
    }
}

# -Quiet：排程沒有畫面可印，全部進 data\fetch.log
$taskAction = New-ScheduledTaskAction `
    -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$fetchScript`" -Quiet" `
    -WorkingDirectory $root

# StartWhenAvailable      錯過的時段開機後補跑（筆電闔上蓋子的時候很需要）
# AllowStartIfOnBatteries 沒插電也照跑，不然只有插著電才會抓
# ExecutionTimeLimit      第一次抓全文可能很久，但也不能無上限地卡著
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

if ($existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "情報桌：定時抓取 RSS 與全文封存（$root）" `
    -Action $taskAction `
    -Trigger $triggers `
    -Settings $settings `
    -RunLevel Limited | Out-Null

Write-Host ""
Write-Host "  排程建好了。" -ForegroundColor Green
Write-Host "  每天 $($times -join ' 與 ') 各抓一次。"
Write-Host ""
Write-Host "  查看     .\scripts\schedule.ps1 -Action status"
Write-Host "  取消     .\scripts\schedule.ps1 -Action remove"
Write-Host "  馬上試跑 Start-ScheduledTask -TaskName $TaskName"
Write-Host "  抓取記錄 $(Join-Path $root 'data\fetch.log')"
Write-Host ""
