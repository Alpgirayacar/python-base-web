# pybase-web

Küçük siteler için yeniden kullanılabilir başlangıç şablonu: **tek** FastAPI + Jinja2 uygulaması hem
herkese açık siteyi hem de yalnızca yöneticilere açık `/admin` alanını sunar ve PostgreSQL'e
**doğrudan** bağlanır (ayrı bir API yoktur). Katmanlı OOP, sıkı güvenlik, tek doğrulama komutu
(`./scripts/check`).

Büyük kardeşi `python-base-big-layered` (backend API + site + panel) ile aynı servis, depo
(repository), model ve şema kodunu kullanır; burada HTTP katmanı API yerine iki HTML alanıdır
(`app/web`, `app/admin`). Ayrıntı: `docs/architecture.md`.

## Gerekenler

- [uv](https://docs.astral.sh/uv/) 0.13+ (Python 3.14'ü kendisi kurar, `.python-version`)
- Docker (Docker Desktop ya da Engine) — yerel veritabanı ve entegrasyon testleri için
- Windows'ta Git Bash (`scripts/check` POSIX `sh` betiğidir)

## Yerelde çalıştırma (Docker Compose)

```bash
cp .env.example .env
python scripts/set_env.py --security     # SESSION_SECRET + VIEW_SALT (rastgele, ekrana yazılmaz)
docker compose up -d --build             # db + migrate (tek seferlik) + app (--reload)
```

| Ne | Adres |
|---|---|
| Site | http://127.0.0.1:8095 |
| Yönetim | http://127.0.0.1:8095/admin (yerelde "Geliştirici girişi" düğmesi) |
| Sağlık | http://127.0.0.1:8095/healthz |
| PostgreSQL | `127.0.0.1:5434` (kullanıcı/şifre `.env`'de) |

Bütün portlar yalnızca `127.0.0.1`'e bağlıdır. `app/` klasörü container'a bağlanır; kod değişince
uygulama kendini yeniden başlatır (`WATCHFILES_FORCE_POLLING=true`). Yüklenen dosyalar `files` adlı
Docker volume'unda (`/data/files`) durur ve yerelde uygulamanın kendi `/media/` yolundan sunulur.

Google ile giriş (isteğe bağlı): Google Cloud Console'da bir OAuth "Web application" istemcisi
oluşturun, yönlendirme adresi `http://127.0.0.1:8095/admin/auth/google/callback`; sonra
`python scripts/set_env.py --google` ve `docker compose up -d`. Giriş yapabilecek adresler yönetim
alanındaki **Kullanıcılar** sayfasından eklenir (ilk süper yönetici: `INITIAL_SUPERADMINS`).

Durdurmak: `docker compose down` (veriyle birlikte silmek: `docker compose down -v`).

## Yönetim paneli

`/admin` sitesiz, nötr bir tasarımla gelir: solda koyu bej menü (`APP_NAME` + "Yönetim Paneli",
simgeli maddeler, yalnızca rolün açabildiği bölümler), üstte sayfa adı, kullanıcı, rolü ve "Çıkış
yap"; beyaz kartlar ve tablolar, rozetler, bildirimler; giriş sayfası ortada tek kart. Dar ekranda
(900 px altı) menü bir düğmeyle açılır (`app/static/js/admin.js`; JavaScript yoksa açık durur).
Sistem yazı tipi kullanılır, satır içi stil/script yoktur (CSP `'self'`).

Projeye kendi rengini vermek için `app/static/css/admin.css` başındaki `:root` değişkenlerini
değiştirmek yeter (`--brand` menü ve ana düğmeler, `--bg` sayfa zemini, `--accent` işaretler); metin
karşıtlığı 4.5:1'in altına düşmesin. Menü maddeleri `app/templates/admin/base.html`'deki `menu`
listesindedir; yeni bölüm eklerken `app/admin/permissions.py` satırı ve
`tests/integration/test_admin_panel.py`'daki menü listesi de güncellenir.

## Komutlar

```bash
uv sync                                   # bağımlılıklar (.venv)
./scripts/check                           # TEK doğrulama komutu: politika, lint, tip, mimari, testler
uv run ruff format . && uv run ruff check .
uv run mypy app
uv run lint-imports --no-cache            # katman ve yasak bağımlılık kontratları
uv run pytest -q -p no:cacheprovider      # birim + entegrasyon (kendi geçici PostgreSQL'ini açar/kapatır)
uv run alembic revision --autogenerate -m "..."   # yeni migration (DATABASE_URL gerekir)
docker build --target production .
```

Docker olmadan, makinede çalıştırmak için (veritabanı compose'dan, port 5434):

```bash
export DATABASE_URL=postgresql+psycopg://pyweb:<şifre>@127.0.0.1:5434/pyweb
export SESSION_SECRET=... VIEW_SALT=... SECURE_COOKIES=false AUTH_DEV_LOGIN=true STORAGE_LOCAL_DIR=./data/files
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --reload     # http://127.0.0.1:8000
```

## Bu şablondan yeni proje başlatmak

> **Bu repo bir şablondur, üstüne proje yazılmaz.** Her yeni site kendi reposunda yaşar; bu repo
> yalnızca şablonun kendisi için değişir.

1. Klasörü kopyalayın (ya da GitHub'da "Use this template"), `git init`. Windows'ta ilk commit'ten
   önce `git add -A && git update-index --chmod=+x scripts/check` (CI yine de `sh scripts/check`
   çalıştırır, ama yerelde `./scripts/check` için bit gerekir).
2. `pyproject.toml` → `name`, `description`; `.env.example` ve `deploy/env.production.example` →
   `APP_NAME`, veritabanı adları; `docker-compose*.yaml` → `name:`; `compose.check.yaml` ve
   `scripts/check.conf` → proje adı (`pyweb-check`) ve portlar (`58432`/`58433`) başka projelerle
   çakışmasın.
3. `deploy/nginx/site.conf` → alan adı, port (`8095`), dosya klasörü.
4. `AGENTS.md` ilk satırı ve `docs/domain.md` yeni projenin alanını anlatsın; `AGENTS.md`'deki
   "Bu bir ŞABLON" bölümünü silin (o kural yalnızca şablon reposu içindir).
5. Yeni varlık: model (`app/models`) → migration → repository (+ `UnitOfWork`) → servis (+
   `ServiceRegistry` özelliği) → `app/admin/routes` + `app/admin/permissions.py` satırları → şablon.
6. `./scripts/check` yeşil olmadan iş bitmiş sayılmaz.

## Klasörler

```
app/main.py        uygulama fabrikası (middleware, hata sayfaları, router'lar)
app/container.py   composition root (somut sınıflar ayarlardan seçilir)
app/web/           herkese açık sayfalar, iletişim formu, tıklama sayımı (ziyaretler: Cloudflare)
app/admin/         /admin: Google girişi, oturumlar, yetki tablosu, içerik yönetimi
app/service/       iş kuralları (tek iş kuralı yeri)
app/repositories/  veritabanı erişimi + UnitOfWork
app/integrations/  dış dünya: dosya deposu (yerel/S3), Google OAuth, Turnstile
app/models/        SQLAlchemy modelleri
app/core/          ayarlar, hatalar, log, CSRF, çerezler, güvenlik başlıkları, şablon motoru
app/templates/     Jinja2 şablonları (Türkçe arayüz metni yalnızca burada)
app/static/        site.css (boş iskelet), admin.css (panel tasarımı), admin.js, editor.js, beacon.js
migrations/        Alembic (0001 şema, 0002 sunucu tarafı oturumlar)
tests/unit, tests/integration
docs/, specs/      belgeler, mini-spec'ler
deploy/            Nginx ve üretim .env örneği
```
