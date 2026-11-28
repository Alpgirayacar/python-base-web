# Mimari

## Genel bakış

Tek süreç, tek FastAPI uygulaması. Tarayıcı HTML ister; uygulama sayfayı Jinja2 ile sunucuda üretir.
Veritabanına bağlanan tek parça bu uygulamadır; ayrı bir JSON API yoktur (yalnızca iki küçük JSON ucu:
editörün belge içe aktarması ve `/healthz`).

```
Tarayıcı ──HTML──► app.web   (herkese açık site)  ─┐
Tarayıcı ──HTML──► app.admin (/admin, yöneticiler) ─┴─► app.service ─┬─► app.repositories ─► app.models ─► PostgreSQL
                                                                       └─► app.integrations ─► yerel disk / S3, Google, Turnstile, Cloudflare
Tarayıcı ◄── /media/ (yerelde uygulama, üretimde Nginx doğrudan diskten)
```

## Katmanlar (yukarıdan aşağıya)

| Katman | Sorumluluk |
|---|---|
| `app.web` | Herkese açık route'lar: ana sayfa, ürün kataloğu (`/products`, spec 0003), yazılar, kategori/etiket, arama, iletişim, `/e` tıklama beacon'ı (süzgeçli), `/media` (yalnızca geliştirme), `/healthz`, `robots.txt`, `sitemap.xml` |
| `app.admin` | `/admin` route'ları: Google girişi, oturum, `guard` (yetki tablosu + CSRF), içerik/site/kullanıcı yönetimi, işlem kaydı middleware'i |
| `app.service` | İş kuralları: yazılar, ürünler, taksonomi, dosyalar, kimlik/oturum, iletişim, ayarlar, yönlendirmeler, istatistik, kullanıcılar. `ServiceRegistry` / `ServiceContainer` (DI) |
| `app.repositories` | Satır okuma/yazma; `UnitOfWork` = bir işlem (transaction) + bütün repository'ler |
| `app.integrations` | Dış dünya: `FileStorage` (yerel / S3), `GoogleOAuthClient` + `GoogleIdTokenVerifier`, `TurnstileVerifier`, `CachedCloudflare` (Web Analytics GraphQL) |
| `app.models` | SQLAlchemy modelleri; kurallar mümkün olduğunca veritabanı CHECK'i |
| `app.core` | Ayarlar, hatalar, log, sayfalama, rate limit, CSRF, imzalı değerler, çerezler, güvenlik başlıkları, şablon motoru, `HttpToolkit` |

Katmanların dışında: `app/main.py` (fabrika: middleware sırası, hata sayfaları, router'lar) ve
`app/container.py` (composition root: ayarlara göre somut sınıflar).

## Bağımlılık enjeksiyonu

`Dependencies` (süreç boyunca bir kez: ayarlar, `Database`, saat, dosya deposu, doğrulayıcılar, OAuth,
captcha, slug üretici, sanitizer, belge içe aktarıcı, isteğe bağlı Cloudflare istemcisi) → `ServiceContainer.scope()` her istekte **bir**
`UnitOfWork` açar ve `ServiceRegistry` verir; servisler ilk kullanımda oluşur ve aynı UoW'u paylaşır.
FastAPI bağımlılığı (`services`) istek başına önbelleklenir: `guard` ile route aynı registry'yi kullanır.
Yeni modül = registry'ye bir özellik + route'lar.

## Yasak bağımlılıklar (import-linter, `pyproject.toml`)

| Kural | Kaynak | Yasak | Neden |
|---|---|---|---|
| Katmanlar | yukarıdaki sıra | alttaki katman üsttekini import edemez | iş kuralı tek yerde (`app.service`) |
| Kardeşler | `app.web` ↔ `app.admin` | birbirini import etmez (`|` = bağımsız kardeş) | site ile yönetim alanı ayrı kalır; ortak yardımcılar `app.core`'da |
| Kardeşler | `app.repositories` ↔ `app.integrations` | birbirini import etmez | veritabanı ve dış dünya ayrı |
| FD-2 | `app.web`, `app.admin` | `app.models`, `app.repositories`, `app.integrations`, `sqlalchemy` | HTTP katmanı veriye yalnızca servisle ulaşır |
| FD-3 | `app` (integrations hariç) | `boto3`, `botocore`, `httpx` | dış SDK'lar ve HTTP istemcisi tek yerde |
| FD-8 | `app.repositories` | `app.service`, `app.integrations`, `app.web`, `app.admin` | repository yalnızca satır okur/yazar |

HTTP katmanının ihtiyaç duyduğu sabitler (roller, durumlar, dosya türleri, olay türleri) servis
modüllerinde yeniden adlandırılarak verilir (ör. `app.service.auth.EDITOR`,
`app.service.files.service.IMAGE`).

## İstek yaşam döngüsü (middleware sırası, dıştan içe)

1. `SecurityHeadersMiddleware` — CSP, nosniff, X-Frame-Options, Referrer-Policy, Permissions-Policy; `/admin` için ayrıca `X-Robots-Tag: noindex`, `Cache-Control: no-store`.
2. `RequestIdMiddleware` — `X-Request-ID`, JSON log satırlarında da.
3. `AuditMiddleware` — `/admin` altındaki her POST'u (giriş yapmış kişi için) sonucuyla kaydeder.
4. Router: `/admin` router'ının her route'u önce `guard`'dan geçer.

`PageViewMiddleware` (`app/web/tracking.py`) kodda durur ama spec 0002'den beri eklenmez (aşağıda,
"Kararlar").

Arka plan görevi: `lifespan`, Cloudflare ayarları varsa ve ortam `test` değilse, Cloudflare'in günlük
sayılarını 2 dakika sonra ve sonra 6 saatte bir veritabanına yazan görevi başlatır; kapanışta bir
`threading.Event` turu iki gün arasında durdurur.

Hatalar `ErrorPages` ile HTML sayfasıdır; herkese açık bir 404 önce `redirects` tablosuna bakar.

## Kararlar

### Ziyaretleri Cloudflare sayar, site saymaz (spec 0002)

Bu şablondan üretilen projelerde ziyaret ve sayfa görüntüleme **Cloudflare Web Analytics** ile sayılır,
sitenin kendisi saymaz. Sunucu tarafında insanı bottan ayırmak tahmindir: kendini bot diye tanıtmayan her
istek ziyaret sayılır ve sayaç günde yüzlerce, binlerce sahte ziyaretle şişer (bizesor'da görüldü; ST
projesinde aynı iş için Cloudflare'de günde 10 civarı görünüyordu). Cloudflare yalnızca gerçek tarayıcıda
betiğinin çalıştığı sayfaları sayar ve bilinen botları ayıklar.

- Site yalnızca **tıklamaları** sayar, o da süzgeçle: izin listesindeki ad, kendi sayfamızdan gelen istek,
  bot değil, panele girmiş yönetici değil, iç ağ adresi değil, aynı tıklama 2 saniye içinde bir kez.
- Cloudflare veriyi yaklaşık 184 gün tutar; bu yüzden günlük sayıları sitenin kendi veritabanında
  (`cloudflare_daily_stats`) **kalıcı** olarak saklanır.
- `PageViewMiddleware` silinmedi; bir proje gerçekten kendi sayacını isterse `app/main.py`'deki notla geri
  açılır.

Kaynak: bizesor spec 0024/0025 (yalnızca CSP'de Cloudflare betiğine izin), bizesor spec 0026 (kalıcı
geçmiş, süzgeçli tıklamalar) ve ST projesinin aynı kararı (spec 0020 ve 0023).
