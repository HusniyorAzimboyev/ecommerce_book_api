<#
Fetches one encrypted backup of Book Journey to this computer and keeps
7 daily and 4 weekly copies. Old copies are removed only after the new one has
arrived complete, with the right checksum, and is not much smaller than the last.
#>
[CmdletBinding()]
param(
    [string]$Config = (Join-Path $env:USERPROFILE '.bookjourney-backup\config.psd1'),
    # Accept a backup that is much smaller than the last one (after you checked why).
    [switch]$AcceptSmaller
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$settings = Import-PowerShellDataFile -Path $Config

function Get-Setting($Name, $Default) {
    if ($settings.ContainsKey($Name) -and $settings[$Name]) { $settings[$Name] } else { $Default }
}

function Get-Backups($Folder) {
    @(Get-ChildItem -LiteralPath $Folder -Filter 'bookjourney-*.tar.gpg' -File | Sort-Object Name -Descending)
}

function Get-BackupDate($File) {
    [datetime]::ParseExact($File.Name.Substring(12, 10), 'yyyy-MM-dd', [Globalization.CultureInfo]::InvariantCulture)
}

function Send-Ping($Suffix, $Message) {
    $url = Get-Setting 'PingUrl' ''
    if (-not $url) { return }
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-RestMethod -Uri ($url.TrimEnd('/') + $Suffix) -Method Post -Body $Message -TimeoutSec 20 | Out-Null
    } catch {
        Add-Content -LiteralPath $log -Value "$(Get-Date -Format s) could not reach the alert service"
    }
}

# Just after the computer wakes, the network is often not back yet.
function Wait-ForServer($HostName, $Seconds) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    do {
        $client = New-Object Net.Sockets.TcpClient
        try {
            if ($client.ConnectAsync($HostName, 22).Wait(10000)) { return }
        } catch {
            Start-Sleep -Seconds 5
        } finally {
            $client.Close()
        }
    } while ((Get-Date) -lt $deadline)
    throw "the server could not be reached for $Seconds seconds"
}

$destination = Get-Setting 'Destination' $null
if (-not $destination) { throw "Destination is missing from $Config" }
$daily = Join-Path $destination 'daily'
$weekly = Join-Path $destination 'weekly'
$suspect = Join-Path $destination 'suspect'
New-Item -ItemType Directory -Force -Path $daily, $weekly, $suspect | Out-Null

$log = Join-Path $destination 'backup.log'
$state = Join-Path $destination 'last-accepted.json'
$sshMessages = Join-Path $destination 'last-ssh-messages.txt'
$alertFile = Get-Setting 'AlertFile' (Join-Path ([Environment]::GetFolderPath('Desktop')) 'BOOKJOURNEY-BACKUP-FAILED.txt')

$name = "bookjourney-$(Get-Date -Format 'yyyy-MM-dd_HHmmss').tar.gpg"
$partial = Join-Path $destination "$name.partial"
$staleAlertFile = Get-Setting 'StaleAlertFile' (Join-Path ([Environment]::GetFolderPath('Desktop')) 'BOOKJOURNEY-NO-RECENT-BACKUP.txt')

# A run that is cut off logs nothing else, so say that it began.
Add-Content -LiteralPath $log -Value "$(Get-Date -Format s) started"

try {
    # Unfinished copies left by runs that were cut off.
    Get-ChildItem -LiteralPath $destination -Filter '*.partial' -File |
        Where-Object { $_.LastWriteTime -lt (Get-Date).AddHours(-2) } | Remove-Item
    $ssh = Get-Setting 'SshCommand' (Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe')
    $keyFile = Get-Setting 'KeyFile' ''
    $arguments = @('-n', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30', '-o', 'ServerAliveInterval=30')
    if ($keyFile) { $arguments += @('-i', "`"$keyFile`"", '-o', 'IdentitiesOnly=yes') }
    $server = Get-Setting 'Server' $null
    $arguments += $server

    $networkWait = [int](Get-Setting 'NetworkWaitSeconds' 300)
    if ($networkWait -gt 0) { Wait-ForServer ($server -split '@')[-1] $networkWait }

    # Start-Process writes the bytes as they are; a PowerShell pipe would damage them.
    $process = Start-Process -FilePath $ssh -ArgumentList $arguments -NoNewWindow -PassThru `
        -RedirectStandardOutput $partial -RedirectStandardError $sshMessages
    $null = $process.Handle  # without this, Windows PowerShell loses the exit code
    $minutes = [double](Get-Setting 'TimeLimitMinutes' 20)
    if (-not $process.WaitForExit([int]($minutes * 60000))) {
        $process.Kill()
        $process.WaitForExit()
        throw "gave up after $minutes minutes without a complete answer from the server"
    }
    if ($process.ExitCode -ne 0) {
        throw "the server or the connection reported an error (exit code $($process.ExitCode)); see $sshMessages"
    }

    $line = Get-Content -LiteralPath $sshMessages |
        Where-Object { $_ -like 'BOOKJOURNEY-BACKUP *' } | Select-Object -Last 1
    if (-not $line) { throw "the server did not describe the backup; see $sshMessages" }
    $report = @{}
    foreach ($pair in ($line.Trim() -split ' ' | Select-Object -Skip 1)) {
        $key, $value = $pair -split '=', 2
        $report[$key] = $value
    }

    if ((Get-Item -LiteralPath $partial).Length -ne [int64]$report['bytes']) {
        throw 'the copy is incomplete (its size differs from the server)'
    }
    if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash -ne $report['sha256']) {
        throw 'the copy is damaged (its checksum differs from the server)'
    }

    # Much smaller than the last accepted backup: keep it aside, remove nothing.
    if ((Test-Path -LiteralPath $state) -and -not $AcceptSmaller) {
        $last = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
        $percent = [int](Get-Setting 'MinPercentOfLast' 70)
        $shrunk = foreach ($key in 'db_bytes', 'files_bytes', 'books', 'users', 'library_entries', 'reading_days') {
            if ([int64]$report[$key] * 100 -lt [int64]$last.$key * $percent) {
                "$key went from $($last.$key) to $($report[$key])"
            }
        }
        if ($shrunk) {
            Move-Item -LiteralPath $partial -Destination (Join-Path $suspect $name)
            throw "much smaller than the last backup: $($shrunk -join '; '). Saved in $suspect; no old copy was removed. If this is expected, run pc-backup.ps1 -AcceptSmaller."
        }
    }

    $final = Join-Path $daily $name
    Move-Item -LiteralPath $partial -Destination $final
    $report | ConvertTo-Json | Set-Content -LiteralPath $state -Encoding ascii

    # One weekly copy every 7 days.
    $newestWeekly = Get-Backups $weekly | Select-Object -First 1
    if (-not $newestWeekly -or ((Get-Date).Date - (Get-BackupDate $newestWeekly)).Days -ge 7) {
        $copy = Join-Path $weekly $name
        Copy-Item -LiteralPath $final -Destination $copy
        if ((Get-FileHash -LiteralPath $copy -Algorithm SHA256).Hash -ne $report['sha256']) {
            Remove-Item -LiteralPath $copy
            throw 'the weekly copy is damaged; check the disk'
        }
    }

    # Keep the newest copy of each of the last 7 days that have one, and 4 weekly.
    $keep = Get-Backups $daily | Group-Object { $_.Name.Substring(12, 10) } |
        Sort-Object Name -Descending | Select-Object -First 7 |
        ForEach-Object { ($_.Group | Sort-Object Name -Descending | Select-Object -First 1).FullName }
    Get-Backups $daily | Where-Object { $keep -notcontains $_.FullName } | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
    Get-Backups $weekly | Select-Object -Skip 4 | ForEach-Object { Remove-Item -LiteralPath $_.FullName }

    $summary = "ok $name $($report['bytes']) bytes, books=$($report['books']) users=$($report['users'])"
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format s) $summary"
    Write-Output $summary
    foreach ($file in $alertFile, $staleAlertFile) {
        if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file }
    }
    Send-Ping '' 'Book Journey backup ok'
} catch {
    $reason = $_.Exception.Message
    Add-Content -LiteralPath $log -Value "$(Get-Date -Format s) FAILED $reason"
    Set-Content -LiteralPath $alertFile -Encoding ascii -Value @(
        "The Book Journey backup failed on $(Get-Date -Format 'yyyy-MM-dd HH:mm')."
        $reason
        "Log: $log"
    )
    Send-Ping '/fail' 'Book Journey backup failed; see backup.log on the PC'
    Write-Warning $reason
    exit 1
} finally {
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial }
}
