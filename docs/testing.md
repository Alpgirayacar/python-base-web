# Testler

## Tek komut

`./scripts/check` (Git Bash) — adımlar `scripts/check.conf`'ta: `deps-policy`, `no-turkish`, `lint`,
`types`, `arch`, `unit`, `integration`. Yeşil değilse iş bitmemiştir. CI aynı komutu çalıştırır; ayrıca
`pip-audit` ve Docker imajları (`--target test` içinde birim testleri, `--target production`).

## Birim testleri (`tests/unit`, veritabanı yok)

- Metin: slug çevirisi (`tests/data/slug_cases.json`), HTML temizleyici, özet.
- Dosyalar: içerik tabanlı tür, EXIF silme, boyut sınırları, MP3, PDF/DOCX, zip bombası, belge içe
  aktarma, `LocalFileStorage` kök dışına yazmayı reddeder.
- Güvenlik: ayar korumaları (kısa sır, üretimde dev login / güvensiz çerez), CSRF (oturuma bağlı ve
  imzalı çift gönderim), imzalı akış çerezi, PKCE (RFC 7636 örneği), çerez bayrakları (`__Host-`,
  HttpOnly, Secure, SameSite=Lax), güvenlik başlıkları ve CSP, HTML hata sayfaları, **yetki tablosunun
  tamlığı** (her `/admin` route'u tabloda, tablodaki her satır bir route), rate limiter, Google ID
  token doğrulaması (imza, aud, nonce, email_verified, süre).
- `offline_client`: erişilemeyen bir veritabanına bağlı uygulama (port 1, anında red).

## Entegrasyon testleri (`tests/integration`, gerçek PostgreSQL)

- `scripts/check` geçici veritabanını kendisi açar (`compose.check.yaml`, proje `atakerarthouse-check`, port
  58432) ve `TEST_DATABASE_URL` verir; adım bitince `down -v` (kırmızıda ve Ctrl+C'de de).
- IDE'den ya da düz `uv run pytest` ile: oturum kendi kopyasını açar (proje `atakerarthouse-ide`, port 58433) ve
  sonunda siler. `DATABASE_URL` **asla** kullanılmaz (geliştirme veritabanı boşaltılmasın).
- Her test sonunda bütün tablolar `TRUNCATE` edilir.
- Google'ın tarafı sahtedir: `FakeOAuth` (PKCE verifier'ı gerçekten denetler) + `FakeIdentity`
  (nonce'u denetler). Dosya deposu `MemoryStorage`.
- Kapsam: migration'lar + `alembic check` (fark yok); listedeki/listede olmayan Google adresi; yanlış
  state; editör `/admin/users`'a giremez (403); çıkış oturum satırını kapatır; rol değişikliği oturumları
  kapatır; giriş oturumu yeniler; CSRF'siz ya da başka oturumun token'ıyla POST 403; işlem kaydı; kapak +
  belge ile yazı oluşturma ve yayın, sitede görünmesi; taslak sitede 404; kapak değişince eski dosya
  depodan silinir; başarısız kayıt yüklemeleri geri alır; yayındaki yazının slug'ı değişince
  yönlendirme ve eski adresin 301'i; belge içe aktarma; geliştirme `/media`; iletişim formu (honeypot,
  CSRF); sayfa görüntüleme artık sayılmaz, yalnızca süzgeçten geçen tıklamalar `site_events_daily`'ye ulaşır
  (spec 0002).

## Kaynak temizliği (resource hygiene)

Hiçbir komut arkada bir şey bırakmaz: `-p no:cacheprovider`, `lint-imports --no-cache`, dmypy yok,
xdist yok, geçici veritabanı her durumda `down -v`. Testler zayıflatılarak yeşile çevrilmez.
