# =============================================================================
# 定時工作 —— Windows 工作排程器版本（等同於 macOS/Linux 的 crontab）。
#
#   .\scripts\schedule.ps1                       每天 07:00 與 19:00 各抓一次
#   .\scripts\schedule.ps1 -At 08:30,21:00       自己指定時間，可以給好幾個
#   .\scripts\schedule.ps1 -Job daily            每天 06:30 產生簡報、送到 Telegram
#   .\scripts\schedule.ps1 -Job daily -At 07:15  簡報改在別的時間
#   .\scripts\schedule.ps1 -Action status        看看排程現在長怎樣（加 -Job daily 看簡報那個）
#   .\scripts\schedule.ps1 -Action remove        取消排程（加 -Job daily 取消簡報那個）
#
# 不需要系統管理員權限：工作是註冊在你自己的使用者底下。
# 電腦關機或休眠而錯過的時段，開機後會補跑（StartWhenAvailable）。
# =============================================================================

param(
    [ValidateSet('install', 'remove', 'status')]
    [string]$Action = 'install',

    # fetch＝定時抓取；daily＝每天早上產生簡報並送到 Telegram
    [ValidateSet('fetch', 'daily')]
    [string]$Job = 'fetch',

    # 不給就用各工作的預設時間（抓取 07:00 與 19:00、簡報 06:30）
    [string[]]$At,

    [string]$TaskName
)

. "$PSScriptRoot\_common.ps1"

# 兩種工作各自的預設值。簡報排在抓取之前也沒關係：daily 自己會先抓一輪。
$jobs = @{
    fetch = @{
        Task = 'Newsdesk-Fetch'; At = @('07:00', '19:00'); Script = 'fetch.ps1'
        Log = 'fetch.log'; Hours = 2; What = '各抓一次'
        Desc = '情報桌：定時抓取 RSS 與全文封存'
    }
    daily = @{
        Task = 'Newsdesk-Daily'; At = @('06:30'); Script = 'daily.ps1'
        Log = 'daily.log'; Hours = 1; What = '產生簡報並送到 Telegram'
        Desc = '情報桌：每天早上產生簡報並送到 Telegram'
    }
}
$spec = $jobs[$Job]
if (-not $TaskName) { $TaskName = $spec.Task }

$root = Get-Root
$jobScript = Join-Path $PSScriptRoot $spec.Script
$logPath = Join-Path $root "data\$($spec.Log)"

# ScheduledTasks 模組是 Windows 8 / Server 2012 之後才有的
if (-not (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
    Write-Bad "這個 Windows 版本沒有 ScheduledTasks 模組。"
    Write-Host "  改用圖形介面：工作排程器 → 建立基本工作，程式填 powershell.exe，"
    Write-Host "  引數填： -NoProfile -ExecutionPolicy Bypass -File `"$jobScript`" -Quiet"
    exit 1
}

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue

# ------------------------------------------------------------------ status --
if ($Action -eq 'status') {
    if (-not $existing) {
        Write-Host ""
        Write-Host "  還沒設定排程。要設定：.\scripts\schedule.ps1 -Job $Job"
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
    Write-Host "  記錄       $logPath"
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
if (-not $times) { $times = $spec.At }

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
    -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$jobScript`" -Quiet" `
    -WorkingDirectory $root

# StartWhenAvailable      錯過的時段開機後補跑（筆電闔上蓋子的時候很需要）
# AllowStartIfOnBatteries 沒插電也照跑，不然只有插著電才會抓
# ExecutionTimeLimit      第一次抓全文可能很久，但也不能無上限地卡著
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours $spec.Hours)

if ($existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $TaskName `
    -Description "$($spec.Desc)（$root）" `
    -Action $taskAction `
    -Trigger $triggers `
    -Settings $settings `
    -RunLevel Limited | Out-Null

Write-Host ""
Write-Host "  排程建好了。" -ForegroundColor Green
Write-Host "  每天 $($times -join ' 與 ') $($spec.What)。"
Write-Host ""
Write-Host "  查看     .\scripts\schedule.ps1 -Job $Job -Action status"
Write-Host "  取消     .\scripts\schedule.ps1 -Job $Job -Action remove"
Write-Host "  馬上試跑 Start-ScheduledTask -TaskName $TaskName"
Write-Host "  記錄     $logPath"
Write-Host ""
