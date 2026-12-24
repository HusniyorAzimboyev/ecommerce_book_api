<#
Sets up the nightly backup on this computer: copies the scripts out of the
repository, writes the settings file, creates an SSH key used only for backups,
and registers the scheduled task. Run it again to update the scripts.
#>
[CmdletBinding()]
param(
    # For example ubuntu@your-server. Needed the first time only.
    [string]$Server,
    # The SSH key you normally log in with, used only by the restore test.
    [string]$AdminKeyFile = '',
    [string]$Destination = 'D:\BookJourneyBackups',
    [string]$PingUrl = '',
    [string]$Time = '21:00'
)

$ErrorActionPreference = 'Stop'
$base = Join-Path $env:USERPROFILE '.bookjourney-backup'
$config = Join-Path $base 'config.psd1'
$keyFile = Join-Path $base 'ssh_ed25519'
New-Item -ItemType Directory -Force -Path $base, $Destination | Out-Null
Copy-Item -Path (Join-Path $PSScriptRoot 'pc-backup.ps1'), (Join-Path $PSScriptRoot 'pc-restore-test.ps1') -Destination $base -Force

if (-not (Test-Path -LiteralPath $config)) {
    if (-not $Server) { throw 'Give -Server the first time, for example -Server ubuntu@your-server' }
    function ConvertTo-Literal($Text) { "'" + $Text.Replace("'", "''") + "'" }
    Set-Content -LiteralPath $config -Encoding utf8 -Value @(
        '@{'
        "    Server       = $(ConvertTo-Literal $Server)"
        "    KeyFile      = $(ConvertTo-Literal $keyFile)"
        "    AdminKeyFile = $(ConvertTo-Literal $AdminKeyFile)"
        "    Destination  = $(ConvertTo-Literal $Destination)"
        "    PingUrl      = $(ConvertTo-Literal $PingUrl)"
        '}'
    )
} else {
    Write-Output "Keeping the settings already in $config"
}

if (-not (Test-Path -LiteralPath $keyFile)) {
    & (Join-Path $env:SystemRoot 'System32\OpenSSH\ssh-keygen.exe') -q -t ed25519 -N '""' -C bookjourney-backup -f $keyFile
    if ($LASTEXITCODE -ne 0) { throw 'ssh-keygen failed' }
}

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -File `"$(Join-Path $base 'pc-backup.ps1')`""
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
# StartWhenAvailable: a night the computer was off is made up when it is next on.
$options = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName 'Book Journey backup' -Action $action -Trigger $trigger -Settings $options -Force | Out-Null

Write-Output "Installed. The task runs daily at $Time and saves to $Destination."
Write-Output ''
Write-Output 'Add this as ONE line to ~/.ssh/authorized_keys on the server:'
Write-Output ('restrict,command="bash /home/ubuntu/ecommerce_book_api/scripts/backup/server-backup.sh" ' +
    (Get-Content -LiteralPath "$keyFile.pub" -Raw).Trim())
