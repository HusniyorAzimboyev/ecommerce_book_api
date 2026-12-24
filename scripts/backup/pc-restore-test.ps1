<#
Proves that a backup can be restored: decrypts the newest copy, restores its
database into a temporary container on the server, and compares row counts with
the backup and with the live site. gpg asks for your passphrase.
#>
[CmdletBinding()]
param(
    [string]$Config = (Join-Path $env:USERPROFILE '.bookjourney-backup\config.psd1'),
    # A particular backup file; the newest daily copy by default.
    [string]$File
)

$ErrorActionPreference = 'Stop'
$settings = Import-PowerShellDataFile -Path $Config

function Get-Setting($Name, $Default) {
    if ($settings.ContainsKey($Name) -and $settings[$Name]) { $settings[$Name] } else { $Default }
}

if (-not $File) {
    $newest = Get-ChildItem -LiteralPath (Join-Path $settings.Destination 'daily') -Filter 'bookjourney-*.tar.gpg' -File |
        Sort-Object Name -Descending | Select-Object -First 1
    if (-not $newest) { throw 'there is no backup to test yet' }
    $File = $newest.FullName
}
$gpg = Get-Setting 'Gpg' 'C:\Program Files\Git\usr\bin\gpg.exe'
$ssh = Get-Setting 'SshCommand' (Join-Path $env:SystemRoot 'System32\OpenSSH\ssh.exe')
$tar = Join-Path $env:SystemRoot 'System32\tar.exe'

# Holds the decrypted database and settings for a few minutes; removed below.
$temp = Join-Path $env:TEMP ('bj-restore-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temp | Out-Null
try {
    Write-Output "Testing $File"
    & $gpg --quiet --output (Join-Path $temp 'backup.tar') --decrypt $File
    if ($LASTEXITCODE -ne 0) { throw 'decryption failed' }
    & $tar -xf (Join-Path $temp 'backup.tar') -C $temp
    if ($LASTEXITCODE -ne 0) { throw 'the archive could not be unpacked' }
    foreach ($part in 'db.dump', 'files.tar', 'counts.txt', 'config\env', 'RESTORE.md') {
        if (-not (Test-Path -LiteralPath (Join-Path $temp $part))) { throw "the backup has no $part" }
    }
    $fileNames = & $tar -tf (Join-Path $temp 'files.tar')
    if ($LASTEXITCODE -ne 0) { throw 'the media archive is damaged' }

    $counts = @{}
    foreach ($row in Get-Content -LiteralPath (Join-Path $temp 'counts.txt')) {
        $what, $number = $row -split ' '
        $counts["backup $what"] = [int]$number
    }
    $counts['restored files'] = @($fileNames | Where-Object { $_ -notmatch '/$' }).Count

    $key = Get-Setting 'AdminKeyFile' ''
    $arguments = @('-o', 'BatchMode=yes', '-o', 'ConnectTimeout=30')
    if ($key) { $arguments += @('-i', "`"$key`"") }
    $arguments += @((Get-Setting 'Server' $null), '"bash ecommerce_book_api/scripts/backup/server-restore-test.sh"')
    $process = Start-Process -FilePath $ssh -ArgumentList $arguments -NoNewWindow -Wait -PassThru `
        -RedirectStandardInput (Join-Path $temp 'db.dump') `
        -RedirectStandardOutput (Join-Path $temp 'out.txt') -RedirectStandardError (Join-Path $temp 'err.txt')
    if ($process.ExitCode -ne 0) {
        Get-Content -LiteralPath (Join-Path $temp 'err.txt') | Write-Warning
        throw "the restore on the server failed (exit code $($process.ExitCode))"
    }
    foreach ($row in Get-Content -LiteralPath (Join-Path $temp 'out.txt')) {
        if ($row -match '^(restored|live) (\w+)\s+(\d+)\s*$') { $counts["$($Matches[1]) $($Matches[2])"] = [int]$Matches[3] }
    }

    $failed = @()
    $table = foreach ($what in 'books', 'users', 'library_entries', 'reading_days', 'files') {
        $expected = $counts["backup $what"]
        $restored = $counts["restored $what"]
        $live = $counts["live $what"]
        if ($null -eq $restored -or $restored -ne $expected) { $failed += $what }
        [pscustomobject]@{ what = $what; 'in backup' = $expected; restored = $restored; 'live now' = $live }
    }
    $table | Format-Table -AutoSize | Out-String | Write-Output
    if ($failed) { throw "FAILED: $($failed -join ', ') did not come back as recorded" }
    Write-Output 'PASSED: everything recorded in the backup was restored. A "live now" number that differs means the site changed since the backup.'
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force
}
