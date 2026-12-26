<#
Retries a missed backup, and warns when there has been no good one for 48 hours.
A backup is good only once pc-backup.ps1 has verified it and moved it to "daily".
#>
[CmdletBinding()]
param(
    [string]$Config = (Join-Path $env:USERPROFILE '.bookjourney-backup\config.psd1')
)

$ErrorActionPreference = 'Stop'
$settings = Import-PowerShellDataFile -Path $Config

function Get-Setting($Name, $Default) {
    if ($settings.ContainsKey($Name) -and $settings[$Name]) { $settings[$Name] } else { $Default }
}

$daily = Join-Path $settings.Destination 'daily'
$alertFile = Get-Setting 'StaleAlertFile' (Join-Path ([Environment]::GetFolderPath('Desktop')) 'BOOKJOURNEY-NO-RECENT-BACKUP.txt')
$maxHours = [double](Get-Setting 'MaxAgeHours' 48)
$retryHours = [double](Get-Setting 'RetryAfterHours' 26)

$taken = $null
if (Test-Path -LiteralPath $daily) {
    $newest = Get-ChildItem -LiteralPath $daily -Filter 'bookjourney-*.tar.gpg' -File |
        Sort-Object Name -Descending | Select-Object -First 1
    if ($newest) {
        $taken = [datetime]::ParseExact($newest.Name.Substring(12, 17), 'yyyy-MM-dd_HHmmss', [Globalization.CultureInfo]::InvariantCulture)
    }
}
$age = if ($taken) { ((Get-Date) - $taken).TotalHours } else { [double]::MaxValue }

if ($age -ge $retryHours) {
    try {
        Start-ScheduledTask -TaskName (Get-Setting 'BackupTask' 'Book Journey backup')
    } catch {
        Write-Warning "could not start the backup task: $($_.Exception.Message)"
    }
}

if ($age -lt $maxHours) {
    if (Test-Path -LiteralPath $alertFile) { Remove-Item -LiteralPath $alertFile }
    Write-Output "last good backup: $($taken.ToString('yyyy-MM-dd HH:mm'))"
    exit 0
}

$message = if ($taken) {
    "No good Book Journey backup for more than $maxHours hours. The last one is from $($taken.ToString('yyyy-MM-dd HH:mm'))."
} else {
    "There is no good Book Journey backup in $daily."
}
Set-Content -LiteralPath $alertFile -Encoding ascii -Value $message
try {
    & (Get-Setting 'MessageCommand' (Join-Path $env:SystemRoot 'System32\msg.exe')) '*' $message
} catch {
    Write-Warning "could not show the message: $($_.Exception.Message)"
}
Write-Output $message
exit 1
