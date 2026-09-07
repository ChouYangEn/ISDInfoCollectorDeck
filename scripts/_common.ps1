# =============================================================================
# 共用函式。其他腳本都用 . "$PSScriptRoot\_common.ps1" 載進來。
# =============================================================================
# 這個檔案不要直接執行，它只放函式。
#
# 為什麼是 PowerShell 而不是 .sh：這台機器是 Windows，沒有 cron，也沒有
# 內建的 bash。原本的 scripts/fetch.sh 在這裡連跑都跑不起來。
# =============================================================================

$ErrorActionPreference = 'Stop'

# 這個檔被 dot-source 進別的腳本時，$PSScriptRoot 仍然是「這個檔所在的資料夾」，
# 也就是 scripts\，所以往上一層就是專案根目錄。
$script:Root = Split-Path -Parent $PSScriptRoot
$script:VenvPython = Join-Path $script:Root '.venv\Scripts\python.exe'


function Get-Root {
    return $script:Root
}


function Write-Step {
    param([string]$Text)
    Write-Host ""
    Write-Host "  $Text" -ForegroundColor Cyan
}


function Write-Warn {
    param([string]$Text)
    Write-Host "  ! $Text" -ForegroundColor Yellow
}


function Write-Bad {
    param([string]$Text)
    Write-Host "  x $Text" -ForegroundColor Red
}


function Test-StoreStub {
    <#
      Windows 的「應用程式執行別名」會在 WindowsApps 底下放一個 0 位元組的
      python.exe。執行它不會跑 Python，而是彈出 Microsoft Store。
      這是 Windows 上找 Python 最常見的坑，先擋掉。
    #>
    param([string]$Path)
    if ($Path -like '*\WindowsApps\*') { return $true }
    $item = Get-Item -LiteralPath $Path -ErrorAction SilentlyContinue
    if ($item -and $item.Length -eq 0) { return $true }
    return $false
}


function Find-Python {
    <#
      回傳可用的 python.exe 完整路徑，找不到回 $null。
      優先序：專案的 .venv > PATH 上的 python > Python Launcher (py -3)
    #>
    if (Test-Path $script:VenvPython) { return $script:VenvPython }

    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cmd -and -not (Test-StoreStub $cmd.Source)) { return $cmd.Source }

    # 只裝了 Python Launcher 的情況：直接問它真正的執行檔在哪
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        $exe = & $py.Source -3 -c "import sys; print(sys.executable)"
        if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
    }
    return $null
}


function Assert-Python {
    <#
      拿到 python.exe，拿不到就講清楚下一步該做什麼再結束。
      -RequireVenv 用在需要相依套件的腳本上（抓取、啟動）。
    #>
    param([switch]$RequireVenv)

    if ($RequireVenv -and -not (Test-Path $script:VenvPython)) {
        Write-Bad "找不到虛擬環境：$script:VenvPython"
        Write-Host "  先跑一次：" -NoNewline
        Write-Host " .\scripts\setup.ps1" -ForegroundColor Cyan
        exit 1
    }

    $python = Find-Python
    if (-not $python) {
        Write-Bad "這台機器上找不到 Python。"
        Write-Host "  到 https://www.python.org/downloads/windows/ 裝 3.10 以上，"
        Write-Host "  安裝時記得勾選『Add python.exe to PATH』。"
        exit 1
    }
    return $python
}


function Split-ListArg {
    <#
      把「可以給多個值」的參數攤平成真正的陣列。

      為什麼需要：用 powershell.exe -File script.ps1 -Source a,b 呼叫時，
      參數是以純字串交進去的，PowerShell 不會幫你剖析，所以 [string[]]$Source
      會收到「一個元素、內容是 a,b」而不是兩個元素。工作排程器、cmd、
      其他程式呼叫進來都是走這條路，很容易踩到。
      在 PowerShell 裡直接 .\script.ps1 -Source a,b 則會正常綁成陣列。
      這裡把兩種情況都收斂成同一個結果。
    #>
    param([string[]]$Value)
    if (-not $Value) { return @() }
    return @($Value |
        ForEach-Object { $_ -split ',' } |
        ForEach-Object { $_.Trim() } |
        Where-Object { $_ -ne '' })
}

function Import-DotEnv {
    <#
      把專案根目錄的 .env 讀進這個 process 的環境變數。

      其實 newsdesk/config.py 自己也會讀 .env，所以一般情況不需要這個。
      留著是為了讓 .env 在 Python 還沒啟動前就生效 —— 例如工作排程器的
      log 路徑、或是之後想在腳本裡直接判斷 ANTHROPIC_API_KEY 有沒有設。
      已存在的環境變數優先，跟 config.py 的規則一致。
    #>
    $envFile = Join-Path $script:Root '.env'
    if (-not (Test-Path $envFile)) { return }

    foreach ($line in (Get-Content -LiteralPath $envFile -Encoding UTF8)) {
        $trimmed = $line.Trim()
        if ($trimmed -eq '' -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -lt 1) { continue }

        $key = $trimmed.Substring(0, $idx).Trim()
        if ($key.StartsWith('export ')) { $key = $key.Substring(7).Trim() }
        $value = $trimmed.Substring($idx + 1).Trim()

        if ($value.Length -ge 2 -and $value[0] -eq $value[-1] -and
            ($value[0] -eq '"' -or $value[0] -eq "'")) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        if (-not [Environment]::GetEnvironmentVariable($key, 'Process')) {
            [Environment]::SetEnvironmentVariable($key, $value, 'Process')
        }
    }
}
