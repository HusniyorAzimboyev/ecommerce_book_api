# Nightly backups

Every night this Windows PC asks the server for one backup and keeps 7 daily
and 4 weekly copies. To bring the site back from one, see
[docs/RESTORE.md](../../docs/RESTORE.md).

A backup holds the database (`pg_dump -Fc`), the media and private
proof-of-rights files, `.env`, the two nginx site files and row counts. It is
encrypted on the server before it is sent. The server has only the public key,
so it cannot open its own backups.

## Set up once

### 1. Create the encryption key (on the PC)

```powershell
$gpg = 'C:\Program Files\Git\usr\bin\gpg.exe'
& $gpg --quick-generate-key "Book Journey Backup" default default never
& $gpg --armor --output "$env:USERPROFILE\Desktop\bookjourney-PUBLIC.asc" --export "Book Journey Backup"
& $gpg --armor --output "$env:USERPROFILE\Desktop\bookjourney-PRIVATE.asc" --export-secret-keys "Book Journey Backup"
```

**Without the private key and its passphrase every backup is useless.** Keep
`bookjourney-PRIVATE.asc` in two places that are neither the server nor the
backup folder: your password manager (attach the file and save the passphrase)
and a USB stick kept somewhere else. Then delete it from the Desktop.

### 2. Put the public key on the server

```bash
mkdir -p ~/.config/bookjourney-backup
# copy bookjourney-PUBLIC.asc there as public.asc
```

### 3. Install on the PC

```powershell
.\scripts\backup\install-pc-backup.ps1 -Server ubuntu@your-server -AdminKeyFile C:\path\to\admin-key.pem -PingUrl https://hc-ping.com/your-check-id
```

It prints one line to add to `~/.ssh/authorized_keys` on the server. That line
lets the new key run the backup script and nothing else.

### 4. Alerts

Create a free check at <https://healthchecks.io> with period 1 day and grace
2 days, turn on email, and give its ping URL to `-PingUrl`. It emails you when a
backup fails, is much smaller than the last one, or does not arrive at all. The
PC also puts `BOOKJOURNEY-BACKUP-FAILED.txt` on the Desktop.

A second task, `Book Journey backup check`, runs every 6 hours. It starts the
backup again when the newest good copy is more than 26 hours old, and after 48
hours it shows a message and puts `BOOKJOURNEY-NO-RECENT-BACKUP.txt` on the
Desktop. It can only warn while this computer is on; healthchecks.io covers the
time it is off.

A run waits up to 5 minutes for the network (the computer may have just woken)
and gives up after 20 minutes, so a stuck run is reported as failed.

## Everyday use

| What | Command |
|---|---|
| Back up now | `Start-ScheduledTask -TaskName 'Book Journey backup'` |
| Check the result | `Get-Content D:\BookJourneyBackups\backup.log -Tail 5` |
| Prove a restore works | `& "$env:USERPROFILE\.bookjourney-backup\pc-restore-test.ps1"` |
| Accept an expected shrink | `& "$env:USERPROFILE\.bookjourney-backup\pc-backup.ps1" -AcceptSmaller` |

A backup is "much smaller" when the database, the files, or the number of
books, users or reading-progress rows falls below 70% of the last accepted one.
It is then saved under `suspect` and nothing old is removed.
