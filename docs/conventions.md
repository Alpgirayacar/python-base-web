# Kurallar (conventions)

## Dil

- Kod, tanımlayıcılar, yorumlar, log mesajları, hata kodları, veritabanı adları: **İngilizce**.
- `.py` dosyalarında Türkçe karakter yok (`scripts/check` → `no-turkish`: ç ğ ı İ ö ş ü ...).
- Türkçe arayüz metni yalnızca şablonlarda (`app/templates`). Hata kodlarının Türkçesi tek yerde:
  `app/templates/partials/messages.html`. JS dosyaları metinlerini şablondaki `data-msg-*`
  özniteliklerinden okur.
- Slug çevirisi (ç→c ...) veri dosyasıdır: `app/service/data/transliteration.json`.

## Kod

- Python 3.14, `ruff format` + `ruff check` (E, W, F, I, N, UP, B, S, SIM, DTZ, RUF), satır 100.
- `mypy --strict` (`app/`). Saat dilimsiz `datetime` yasak (DTZ); zaman `Clock`'tan gelir.
- Sıkı OOP: her sorumluluk bir sınıf (servis, repository, doğrulayıcı, depo, middleware);
  bağımlılıklar kurucudan verilir, global durum yok. Soyutlamalar `ABC` ile (`FileStorage`,
  `IdentityVerifier`, `OAuthClient`, `CaptchaVerifier`, `RateLimiter`).
- Route'lar ince: formu okur, servisi çağırır, sayfayı çizer. İş kuralı servistedir.
- Veritabanına giden senkron iş `def` route'larda ya da `run_in_threadpool` ile yapılır.

## Hatalar

- Beklenen her hata bir `AppError` alt sınıfıdır (`app/core/errors.py`), makine kodu taşır
  (`slug_taken`, `file_type_not_allowed` ...). HTTP katmanı kodu sayfaya çevirir.
- Yönetim formları: kısa formlarda POST → `?error=<kod>` ile geri yönlendirme (PRG); yazı editöründe
  form, yazılanlarla birlikte 422 ile yeniden çizilir.
- Yeni hata kodu = `messages.html`'e bir Türkçe cümle.

## Veri

- Her tablo `Entity` (bigint identity) ya da açık birincil anahtar; adlandırma kuralı
  `NAMING_CONVENTION` (göç dosyaları her makinede aynı adları üretir).
- Kurallar mümkünse CHECK kısıtıdır (slug biçimi, durum, site yolu, sayaçlar).
- Şema yalnızca Alembic ile değişir; yayınlanmış bir migration düzenlenmez, yenisi yazılır
  (`0002` örneği). `alembic check` testlerde çalışır: model ile şema arasında fark kalmaz.
- Dosyanın URL'si saklanmaz, anahtarı saklanır (`STORAGE_PUBLIC_BASE_URL` + anahtar).

## Ön yüz

- Tasarım yok: anlamsal (semantic) HTML iskeleti, boş CSS. Satır içi `<script>`/`style=` yasak (CSP).
- JS yalnızca `app/static/js/` altında ve küçük: `editor.js`, `beacon.js`.
