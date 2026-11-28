# Güvenlik

## Secrets

- Ayarlar yalnızca ortam değişkenlerinden okunur (`app/core/config.py`); `.env` git'e girmez.
- `SESSION_SECRET` ve `VIEW_SALT` en az 32 karakter; `scripts/set_env.py --security` rastgele üretir
  ve ekrana yazmaz. Eksik/geçersiz ayar hatası **adları** söyler, değerleri asla.
- Üretimde `AUTH_DEV_LOGIN=true` ya da `SECURE_COOKIES=false` ile uygulama **başlamaz**.
- Boş verilen değer (`.env`'de `AD=`, compose'da `${AD:-}`) **hiç verilmemiş** sayılır
  (`env_ignore_empty`): boş `TURNSTILE_SECRET_KEY` captcha'yı sırsız açmaz, boş `SESSION_SECRET`
  yine başlangıçta hata verir.
- Log satırları URL'deki `key=`, `token=` gibi değerleri maskeler.

## AuthN — Google ile giriş (yalnızca)

Uygulama OpenID Connect yetkilendirme kodu akışını kendisi yapar:

1. `/admin/auth/google/start`: rastgele `state`, `nonce` ve PKCE `code_verifier` üretilir; üçü
   HMAC ile imzalı, 10 dakikalık, HttpOnly bir çerezde (`signin`) tutulur; tarayıcı Google'a
   `code_challenge` (S256) ile gönderilir.
2. `/admin/auth/google/callback`: `state` çerezdekiyle sabit zamanlı karşılaştırılır; kod, verifier
   ve istemci sırrıyla Google'ın token ucunda ID token'a çevrilir (`GoogleOAuthClient`, httpx).
3. ID token `GoogleIdTokenVerifier` ile doğrulanır: imza (Google JWKS, RS256), `iss`, `aud` (bizim
   client id), `exp`, `nonce`, `email_verified`.
4. Adres `admin_users`'ta **ve** etkin olmalıdır. Bilinmeyen ve kapatılmış hesap aynı cevabı alır.

Giriş uçları istemci adresi başına dakikada `AUTH_RATE_LIMIT_PER_MINUTE` istekle sınırlıdır
(`SlidingWindowRateLimiter`, bellekte; üretimde tek worker). Yerelde `AUTH_DEV_LOGIN` bir
"geliştirici girişi" düğmesi gösterir (üretimde imkânsız).

## Oturumlar (sunucu tarafı)

- Giriş, `auth_sessions`'a yeni bir satır açar. Çerez yalnızca rastgele bir token taşır
  (`secrets.token_urlsafe(32)`); veritabanında yalnızca **sha256**'sı (`token_hash`) durur.
- Çerez: `__Host-atakerarthouse_session` (üretimde), `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/`, Domain
  yok. Yerel http için `SECURE_COOKIES=false` önek ve Secure'u kaldırır.
- Mutlak ömür `SESSION_HOURS` (12 saat), boşta kalma `SESSION_IDLE_MINUTES` (2 saat;
  `last_seen_at` en çok dakikada bir yazılır).
- Her giriş **yeni** oturum açar ve tarayıcının eski oturumunu kapatır (oturum sabitlemeye karşı).
- Çıkış, rol değişikliği ve hesabın kapatılması oturumları `revoked_at` ile bitirir. Rol her istekte
  kullanıcı satırından okunur, çerezden asla.

## AuthZ — roller

`superadmin > admin > editor`. Tek tablo, kapalı varsayılan: `app/admin/permissions.py`.

| Rol | Yetki |
|---|---|
| editor | Özet, yazılar, kategoriler, etiketler, yazarlar, dosya yükleme, belge içe aktarma |
| admin | + iletişim mesajları, site ayarları, yönlendirmeler |
| superadmin | + yönetim kullanıcıları, işlem kaydı |

Tabloda olmayan bir `/admin` route'u herkese 403 döner; birim testi tablo ile route'lar eşleşmeden
geçmez. Kurallar: en az bir etkin süper yönetici kalır; kimse kendi rolünü değiştiremez, kendini
kapatamaz/silemez.

## CSRF

- `/admin` (giriş yapmış): oturuma bağlı senkronizör token = HMAC(SESSION_SECRET, oturum token'ının
  sha256'sı). Her POST'ta `guard` denetler; başka oturumun token'ı geçmez.
- Herkese açık formlar ve giriş formu: imzalı çift gönderim (rastgele nonce çerezde, formda
  `nonce.HMAC(nonce)`).
- `SameSite=Lax` ikinci savunma hattıdır.

## Girdi ve çıktı

- Jinja2 autoescape açıktır. Projedeki **tek** `|safe` yazı gövdesidir (`web/article.html`); gövde
  kaydedilmeden önce `HtmlSanitizer` (nh3, izin listesi) ile temizlenir: script/style/iframe/olay
  özniteliği/`javascript:` bağlantı kalmaz, görseller yalnızca kendi depomuzdan.
- CSP: `default-src 'self'`, satır içi script/stil **yok**, `object-src 'none'`,
  `frame-ancestors 'none'`, `base-uri 'none'`, `form-action 'self'`; görsel/ses yalnızca kendi
  kaynağımız ve `STORAGE_PUBLIC_BASE_URL`'in kaynağı; Turnstile kaynağı yalnızca site anahtarı varsa;
  Cloudflare Web Analytics betiği (`static.cloudflareinsights.com`) ve rapor adresi
  (`cloudflareinsights.com`) yalnızca `CLOUDFLARE_WEB_ANALYTICS_BEACON=true` iken ve yalnızca herkese
  açık sayfalarda, panelde asla (spec 0002). Betiği Cloudflare kendisi ekler; betik çerez kullanmaz.
  Yönetim panelinin görünümü de buna uyar: stil `admin.css`, dar ekran menüsü `admin.js`, simgeler
  şablon içi SVG; hiçbir sayfada `style=`, `<style>`, `<script>` gövdesi ya da `on…=` yoktur
  (`tests/integration/test_admin_panel.py`).
- `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`,
  `Permissions-Policy`, `Cross-Origin-Opener-Policy`. HSTS Nginx'te.
- Hatalar HTML sayfasıdır; yığın izi, SQL, dosya yolu asla gösterilmez (500'de yalnızca istek kimliği).
- Yönlendirmeler yalnızca site içi yollardır (veritabanı CHECK'i): açık yönlendirme yok.

## Dosya yüklemeleri

- Tür **içerikten** belirlenir (ad ya da bildirilen tür değil): JPEG/PNG/WebP görseller yeniden
  kodlanır (EXIF/GPS silinir, piksel bombası sınırı), ses gerçek MP3 olmalı, belge PDF (şifresiz) ya da
  DOCX (zip bombası denetimi) olmalı. Boyut sınırları `*_MAX_MB`; okuma sırasında da kesilir.
- Dosya rastgele bir anahtarla saklanır (`kind/yyyy/mm/token.ext`); kullanıcının dosya adı yalnızca
  temizlenmiş görünen ad olarak tutulur. `LocalFileStorage` kök klasör dışına yazmayı reddeder.
- `LocalFileStorage` dosyayı geçici dosyaya yazıp yerine taşır ve kipini **0644** yapar
  (`mkstemp` 0600 açar; öyle kalsa Nginx başka kullanıcı olduğu için 403 verir). Dosyalar zaten
  herkese açıktır; yazabilen yalnızca uygulamadır (uid 10001).
- Yerine konan ya da kaldırılan dosya **serbest bırakılır**: satırı aynı işlemde silinir, baytları
  işlem kaydedildikten sonra depodan silinir. Kaydı başarısız olan formun yeni yüklemeleri geri alınır.
- `/media/`: üretimde Nginx diskten salt-okunur sunar (`limit_except GET HEAD`, liste yok, sorgu
  dizesi yok, nosniff, belgeler `attachment`). Yerelde yalnızca katalogdaki dosyalar, kayıtlı türüyle.

## Gizlilik

İstatistik ziyaretçiyi tanımlamaz: IP, çerez ya da user agent saklanmaz. Ziyaretçi =
HMAC(VIEW_SALT, gün | IP | UA); her gün değişir. Yalnızca günlük toplamlar (`site_events_daily`) ve
yazı başına 24 saatlik tekilleştirme (`article_views`) tutulur. Cloudflare'den gelen sayılar
(`cloudflare_daily_stats`, spec 0002) yalnızca toplamdır; Cloudflare API token'ı yalnızca sunucuda
durur, isteğin Authorization başlığına girer, loga ve sayfaya çıkmaz. Tıklamalardaki 2 saniyelik
tekrar süzgeci bellekte adres grubu + UA + adın sha256 özetini tutar, adresin kendisini değil. İşlem
kaydı gövde ve IP içermez.

## Bağımlılıklar

Kilitli bağımlılıklar CI'da `pip-audit --strict` ile taranır. Yalnızca uv (`deps-policy`).
