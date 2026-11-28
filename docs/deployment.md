# Canlıya alma (genel sunucu)

Düzen: kod `/opt/atakerarthouse` (git clone), container'lar Docker Compose ile
(`docker-compose.prod.yaml`), veritabanı sunucudaki ortak `main-db-postgres` içinde **kendi
kullanıcısı ve kendi veritabanıyla** (`postgres-network`), önde Nginx (TLS, HSTS, `/media/`).
Aşağıdaki `atakerarthouse.com`, `atakerarthouse` ve `8095` yeni projeye göre değişir.

## Ne nereye

| Parça | Nerede | Dışarıya |
|---|---|---|
| Uygulama (site + /admin) | container `app`, `127.0.0.1:8095` | Nginx → `https://atakerarthouse.com` |
| Yüklenen dosyalar | host klasörü `/opt/atakerarthouse/data/files` (uid 10001) | Nginx → `https://atakerarthouse.com/media/` (yalnızca okuma, doğrudan diskten) |
| Veritabanı | `main-db-postgres` içinde `atakerarthouse` veritabanı / kullanıcısı | hiç |
| Migration | container `migrate` (tek seferlik `alembic upgrade head`) | — |

## 0 · Ön kontrol (hiçbir şey değişmez)

```bash
docker ps --format '{{.Names}}  {{.Ports}}'
sudo ss -ltnp | grep -E ':8095\b'                       # boş olmalı
docker network ls | grep postgres-network
docker exec main-db-postgres psql -U masteruser -d postgres -tAc "SELECT datname FROM pg_database WHERE datname = 'atakerarthouse';"   # boş
df -h /opt | tail -1
```

Port doluysa `.env`'de `APP_HOST_PORT` ve `deploy/nginx/site.conf`'taki `proxy_pass` birlikte değişir.

## 1 · Kodu al

```bash
sudo mkdir -p /opt/atakerarthouse && sudo chown "$USER:$USER" /opt/atakerarthouse
git clone <repo-adresi> /opt/atakerarthouse
cd /opt/atakerarthouse || exit
mkdir -p data/files && sudo chown -R 10001:10001 data/files && chmod 711 data
```

`data` 711: Nginx (`www-data`) klasörden geçebilir ama içini listeleyemez; 750 olursa `/media/`
altındaki her dosya 403 döner. Uygulama dosyaları 0644, klasörleri 0755 yazar.

## 2 · .env

```bash
cd /opt/atakerarthouse || exit
cp deploy/env.production.example .env && chmod 600 .env
python3 scripts/set_env.py --server --security     # PYWEB_DB_PASSWORD, SESSION_SECRET, VIEW_SALT
python3 scripts/set_env.py --google                # GOOGLE_CLIENT_ID + GOOGLE_CLIENT_SECRET
python3 scripts/set_env.py PUBLIC_BASE_URL=https://atakerarthouse.com INITIAL_SUPERADMINS=ben@atakerarthouse.com
python3 scripts/set_env.py --turnstile             # isteğe bağlı
python3 scripts/set_env.py --cloudflare            # ziyaret sayıları için (spec 0002)
python3 scripts/set_env.py CLOUDFLARE_WEB_ANALYTICS_BEACON=true   # site Cloudflare arkasındaysa
grep -v '^#' .env | grep -v '^$' | cut -d= -f1     # yalnızca adlar
```

Sırlar bilgisayardaki `.env`'den kopyalanmaz; sunucuda üretilir.

Site ziyaretleri kendisi saymaz; ziyaret ve sayfa görüntüleme Cloudflare Web Analytics'ten gelir
(spec 0002). Cloudflare API token'ının yetkisi yalnızca "Account > Account Analytics > Read" olmalıdır.
Token yoksa panel ziyaret sayısı gösteremez ve geçmiş kaydı çalışmaz; site etkilenmez. Token sunucuda
`.env`'ye girildikten sonra `app` yeniden başlatılır; ilk kayıt turu 2 dakika sonra loglarda görünür
(`cloudflare history: … saved`).

## 3 · Veritabanı kullanıcısı ve veritabanı

```bash
cd /opt/atakerarthouse || exit
PW=$(grep '^PYWEB_DB_PASSWORD=' .env | cut -d= -f2-)
echo "CREATE ROLE atakerarthouse LOGIN PASSWORD :'pw';" | docker exec -i main-db-postgres psql -U masteruser -d postgres -v ON_ERROR_STOP=1 -v pw="$PW"
unset PW
docker exec main-db-postgres psql -U masteruser -d postgres -c 'CREATE DATABASE atakerarthouse OWNER atakerarthouse;'
```

## 4 · Derle, başlat, içeriden dene

```bash
cd /opt/atakerarthouse || exit
docker compose -f docker-compose.prod.yaml config --quiet
docker compose -f docker-compose.prod.yaml up -d --build
docker compose -f docker-compose.prod.yaml ps                          # migrate: Exited (0); app: healthy
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8095/healthz      # 200
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8095/admin/login  # 200
docker compose -f docker-compose.prod.yaml logs --tail 30 app
```

## 5 · Nginx (Cloudflare önde)

Site Cloudflare arkasındadır (sunucudaki bizesor gibi): `site.conf` yalnızca Cloudflare'den gelen
istekleri kabul eder, ziyaretçinin adresini `CF-Connecting-IP`'den alır. Sertifika ilk kez alınırken
Cloudflare'deki A kayıtları **DNS only** (gri bulut) olmalıdır.

İlk kurulum (sertifika yokken `site.conf` `nginx -t`'den geçmez, önce geçici http bloğu):

```bash
cd /opt/atakerarthouse || exit
sudo cp deploy/nginx/bootstrap-http.conf /etc/nginx/sites-available/atakerarthouse
sudo ln -s /etc/nginx/sites-available/atakerarthouse /etc/nginx/sites-enabled/atakerarthouse
sudo nginx -t && sudo systemctl reload nginx
sudo certbot certonly --nginx -d atakerarthouse.com -d www.atakerarthouse.com
sudo cp deploy/nginx/site.conf /etc/nginx/sites-available/atakerarthouse
sudo nginx -t && sudo systemctl reload nginx
```

Hemen ardından Cloudflare → DNS → iki A kaydını **Proxied** (turuncu bulut) yapın ve SSL/TLS
modunu **Full (strict)** seçin. Proxy açılmadan site dışarıdan açılmaz (`444`).

Sonraki güncellemelerde yalnızca: `sudo cp deploy/nginx/site.conf /etc/nginx/sites-available/atakerarthouse`
ve `sudo nginx -t && sudo systemctl reload nginx`. Sertifika yenilemesi certbot'un zamanlayıcısıyla
kendiliğinden olur (port 80 bloğu her şeyi https'e yönlendirir; certbot yenilemede kendi yolunu ekler).

Kontrol:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://atakerarthouse.com/                     # 200
curl -s -o /dev/null -w '%{http_code} %{redirect_url}\n' https://www.atakerarthouse.com/  # 301 -> https://atakerarthouse.com/
curl -s -o /dev/null -w '%{http_code}\n' https://atakerarthouse.com/admin/login          # 200
curl -sI https://atakerarthouse.com/ | grep -i strict-transport                          # HSTS var
curl -s -o /dev/null -w '%{http_code}\n' https://atakerarthouse.com/media/               # 404 (liste kapalı)
curl -s -o /dev/null -w '%{http_code}\n' "https://atakerarthouse.com/media/x.jpg?a=1"    # 404 (sorgu yok)
curl -s -o /dev/null -w '%{http_code}\n' -X PUT https://atakerarthouse.com/media/deneme  # 403
```

## 6 · Dışarıdaki ayarlar

- DNS: `atakerarthouse.com` ve `www.atakerarthouse.com` için A (ve varsa AAAA) kaydı sunucuya;
  certbot'tan önce yayılmış olmalı.

- Google Cloud Console → OAuth istemcisi → Authorized redirect URIs:
  `https://atakerarthouse.com/admin/auth/google/callback`; onay ekranı **Published**.
- Cloudflare Turnstile (kullanılıyorsa) → Hostname listesinde `atakerarthouse.com`.
- Cloudflare Web Analytics → siteyi "Automatic setup" ile ekleyin; site tag'i ve hesap kimliğini
  `--cloudflare` ile girin, `CLOUDFLARE_WEB_ANALYTICS_BEACON=true` yapın (yoksa CSP betiği engeller).

## Bu şablondan gelen kurulum tuzakları

Şablondan kurulan ilk sitede (bizesor.com) çıkan ve şablonda düzeltilen sorunlar; eski bir projeyi
güncellerken aynılarına bakın:

| Belirti | Neden | Şablondaki çözüm |
|---|---|---|
| GitHub Actions `check` adımı **exit code 126** | `scripts/check` Windows'ta oluşturulunca git'te çalıştırılabilir değil (100644) | CI `sh scripts/check` çalıştırır; ilk commit'ten önce `git update-index --chmod=+x scripts/check` (`git ls-files -s scripts/check` → `100755`) |
| Yüklenen görsel/belge `/media/` altında **403** | `mkstemp` dosyayı 0600 açar, Nginx okuyamaz | `LocalFileStorage` kipi 0644 yapar; `data` klasörü 711. Eski dosyalar için bir kez: `sudo find data/files -type f -exec chmod 644 {} +` |
| `TURNSTILE_SECRET_KEY=` boşken iletişim formu captcha istiyor | boş değer "ayarlı" sayılıyordu | `Settings` boş değeri verilmemiş sayar (`env_ignore_empty`) |
| Herkes aynı adresten geliyor (giriş sınırı herkese birden işliyor) | uvicorn yalnızca `--proxy-headers` ile container'ın gördüğü Docker ağ geçidine güvenmiyor | `--forwarded-allow-ips "*"`: port yalnızca `127.0.0.1`'e açık, tek karşı taraf Nginx |

## Güncelleme

```bash
cd /opt/atakerarthouse || exit
docker exec main-db-postgres pg_dump -U atakerarthouse -d atakerarthouse | gzip > /opt/backups/atakerarthouse-$(date +%F-%H%M).sql.gz
git pull
docker compose -f docker-compose.prod.yaml up -d --build      # migrate yeni migration'ları uygular
docker compose -f docker-compose.prod.yaml ps
```

Asla `docker compose ... down -v` (üretimde volume yok ama alışkanlık olarak).

## Yedek (cron, root)

```cron
15 3 * * * docker exec main-db-postgres pg_dump -U atakerarthouse -d atakerarthouse | gzip > /opt/backups/atakerarthouse-db-$(date +\%F).sql.gz
30 3 * * 0 tar czf /opt/backups/atakerarthouse-files-$(date +\%F).tgz -C /opt/atakerarthouse/data files
0 4 * * * find /opt/backups -name 'atakerarthouse-*' -mtime +14 -delete
```

## Geri dönüş

Önceki sürüme: `git checkout <önceki-commit>` + `up -d --build`. Şemayı geri almak gerekirse önce
yedekten dönülür (migration'ların `downgrade`'i veri kaybettirebilir).
