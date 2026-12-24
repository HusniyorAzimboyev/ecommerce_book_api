# Bring Book Journey back on a new server

Follow these in order. `NEW` means the new server's address.

## You need

- The newest backup, from `D:\BookJourneyBackups\daily` (or `weekly`).
- The private key `bookjourney-PRIVATE.asc` and its passphrase (password
  manager or USB stick).
- GitHub access to `ecommerce_book_api` and `book_journey_web`.
- Access to the DNS settings of `azimboyev.uz`.

## 1. Open the backup (on the PC)

```powershell
$gpg = 'C:\Program Files\Git\usr\bin\gpg.exe'
& $gpg --import C:\path\to\bookjourney-PRIVATE.asc
mkdir restore
& $gpg --output restore\backup.tar --decrypt D:\BookJourneyBackups\daily\bookjourney-DATE.tar.gpg
tar -xf restore\backup.tar -C restore
```

The `restore` folder now holds passwords and user data. Delete it at the end.

## 2. Prepare the server

Ubuntu, at least 1 GB of memory and 20 GB of disk, with ports 22, 80 and 443
open and nothing else.

```bash
sudo apt update && sudo apt install -y git nginx certbot python3-certbot-nginx
sudo snap install docker
# 2 GB of swap: building the image needs it on a 1 GB server.
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
git clone https://github.com/HusniyorAzimboyev/ecommerce_book_api.git
mkdir -m 700 restore
```

## 3. Copy the backup to the server (from the PC)

```powershell
scp -r restore\db.dump restore\files.tar restore\config ubuntu@NEW:restore/
```

## 4. Restore the settings, database and files (on the server)

Restore the database before the web container first starts, because starting it
creates empty tables.

```bash
cd ~/ecommerce_book_api
cp ~/restore/config/env .env && chmod 600 .env
sudo docker compose build web
sudo docker compose up -d --wait db
cat ~/restore/db.dump | sudo docker compose exec -T db pg_restore -U app -d app --no-owner --exit-on-error
cat ~/restore/files.tar | sudo docker compose run --rm --no-deps -T --entrypoint tar web -C /app -xf -
sudo docker compose up -d
curl -s http://127.0.0.1:8000/health/
```

`~/restore/config/commit.txt` is the code version that was running. If the
newest code does not start, `git checkout` that commit and run
`sudo docker compose up -d --build`.

## 5. Point the domain at the server

Change the `A` records of `book.azimboyev.uz` and `api.azimboyev.uz` to the new
address and wait until `ping api.azimboyev.uz` shows it.

## 6. Certificates and nginx (on the server)

```bash
sudo certbot certonly --nginx -d api.azimboyev.uz
sudo certbot certonly --nginx -d book.azimboyev.uz
for site in api.azimboyev.uz book.azimboyev.uz; do
    sudo cp ~/restore/config/$site.nginx /etc/nginx/sites-available/$site
    sudo ln -sf /etc/nginx/sites-available/$site /etc/nginx/sites-enabled/$site
done
sudo nginx -t && sudo systemctl reload nginx
```

## 7. Put the website back (from the PC)

The website is built from its repository; it is not in the backup. It needs
Node.js 22 or newer and no `VITE_API_ORIGIN` setting.

```powershell
git clone https://github.com/HusniyorAzimboyev/book_journey_web.git
cd book_journey_web
npm ci
npm run build
tar -czf dist.tar.gz -C dist .
scp dist.tar.gz ubuntu@NEW:
```

Then on the server:

```bash
sudo mkdir -p /var/www/book.azimboyev.uz
sudo tar -xzf ~/dist.tar.gz -C /var/www/book.azimboyev.uz
sudo chmod -R a+rX /var/www/book.azimboyev.uz
```

## 8. Reconnect Telegram (on the server)

```bash
cd ~/ecommerce_book_api && sudo docker compose exec web python manage.py telegram_webhook
```

## 9. Check

- `https://api.azimboyev.uz/health/` answers.
- `https://book.azimboyev.uz` shows the books with their covers, and one opens.
- Signing in with Telegram and with Google works.
- An old account still shows its shelf and reading progress.

## 10. Clean up and turn backups back on

```bash
rm -rf ~/restore ~/dist.tar.gz
```

Delete the `restore` folder on the PC. Then follow
[scripts/backup/README.md](../scripts/backup/README.md): put the public key on
the new server, add the backup line to `authorized_keys`, and change `Server` in
`%USERPROFILE%\.bookjourney-backup\config.psd1`.

## Not in the backup

The code (GitHub), TLS certificates (issued again in step 6), queued background
jobs in Redis, and any other project that shared the old server.
