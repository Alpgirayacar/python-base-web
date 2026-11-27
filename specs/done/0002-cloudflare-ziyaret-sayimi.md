# Spec 0002 — Ziyaretleri Cloudflare sayar, kalıcı geçmiş, süzgeçli tıklamalar (mini)
<!-- Content in the document language from AGENTS.md (tr); headings, labels and Status values stay English. -->

- Status: Shipped
- Source: Sahibin isteği (2026-11-27): bizesor'daki ziyaret sayımı kararları şablona taşınsın. Sitenin
  kendi sunucu tarafı sayfa/ziyaret sayacı botlarla şişiyor (günde yüzlerce, binlerce sahte ziyaret).
  Taşınanlar:
  - bizesor spec 0024/0025: yalnızca CSP'de Cloudflare Web Analytics betiğine izin veren ayar
    (`CLOUDFLARE_WEB_ANALYTICS_BEACON`); bizesor'un 0024'teki iletişim formu sınırları taşınmadı.
  - bizesor spec 0026: ziyaretler Cloudflare'den, günlük sayıların kalıcı geçmişi, süzgeçli tıklamalar.
  - ST projesinin aynı kararı (ST spec 0020: kendi ziyaret sayacının kapatılması ve tıklama
    süzgeçleri; ST spec 0023: Cloudflare sayılarının kalıcı geçmişi).
- Supersedes: — (şablonda daha önce Cloudflare yoktu; kendi sayfa sayacı spec'siz, ilk sürümden geliyordu)

## Intent
Sunucu tarafında "bu bot mu, insan mı" ayrımı iyi yapılamaz: kendini bot diye tanıtmayan her istek
ziyaret sayılır. Cloudflare Web Analytics yalnızca gerçek tarayıcıda betiğinin çalıştığı sayfaları sayar
ve bilinen botları ayıklar. Bu şablondan üretilen projelerde ziyaret ve sayfa görüntüleme Cloudflare'den
gelir; Cloudflare yaklaşık 184 gün tuttuğu için günlük sayılar sitenin veritabanında kalıcı saklanır.
Tıklamalar sitenin kendi sayacında kalır, süzgeçle.

## Changed behavior
- [x] CB-1 — **Kendi sayfa sayacı kapanır.** `PageViewMiddleware` artık eklenmez; kod ve testi kalır,
  `app/main.py`'de nasıl geri açılacağı yazılıdır.
- [x] CB-2 — **Tablo.** Migration `0003`: `cloudflare_daily_stats` (`day` = Türkiye günü, `kind` =
  `total`/`pages`/`countries`/`sources`/`devices`, `key` toplamda `*`, `page_views`, `visits`,
  `fetched_at`); `(day, kind, key)` benzersiz; türlerin günlük ilk 100 satırı; kişisel veri yok.
- [x] CB-3 — **Arka plan görevi.** `lifespan` içinde, ayarlar varsa ve ortam `test` değilse: 2 dakika
  sonra, sonra 6 saatte bir. Bugün çekilmez; dün ve önceki gün her turda yeniden yazılır; daha eski
  günlerden 182 güne kadar yalnızca eksikler; yeniden eskiye, günler arasında 1 saniye. Token reddedilirse
  tur durur, geçici hatada gün atlanır. Kapanışta `threading.Event` turu iki gün arasında keser.
- [x] CB-4 — **Özet (`/admin`).** "Kaynak: Cloudflare Web Analytics" notu ve verinin alındığı an; son
  30 günün ziyaret ve sayfa görüntülemesi ile sayfalar, ülkeler, kaynaklar, cihazlar (canlı, 10 dk
  önbellek); günlük tablo kayıtlı günlerden. Kendi sayacın görüntüleme/ziyaret/sayfa/kaynak/cihaz
  bölümleri kalkar. Ayar yoksa ya da Cloudflare yanıt vermezse sayfa açılır ve nedeni yazar.
- [x] CB-5 — **Geçmiş (`/admin/cloudflare`, editör ve üstü).** `bas`/`bit` tarih aralığı (varsayılan son
  12 takvim ayı, en fazla 10 yıl; geçersizde varsayılan + not), toplam, kayıt durumu, aylık tablo, 93
  güne kadar günlük tablo, listeler. Cloudflare'den gelen adlar kaçışlanır.
- [x] CB-6 — **Tıklama süzgeçleri (`/e`).** Tıklama ancak şunların hepsiyle sayılır: ad `CLICK_NAMES`'te,
  bot değil, istek kendi sitemizden (`Sec-Fetch-Site: same-origin`, yoksa kendi `Origin`), panele girmiş
  yönetici değil, iç ağ adresi değil, aynı adres grubu + tarayıcı + ad 2 saniye içinde bir kez. Yanıt
  her durumda 204.
- [x] CB-7 — **CSP ve ayarlar.** `CLOUDFLARE_WEB_ANALYTICS_BEACON=true` iken yalnızca herkese açık
  sayfaların CSP'si `static.cloudflareinsights.com` betiğine ve `cloudflareinsights.com` raporuna izin
  verir; panelde asla. Boş ya da yalnızca boşluk olan `CLOUDFLARE_API_TOKEN` "kapalı" demektir.
  `scripts/set_env.py --cloudflare`, compose ve örnek `.env` dosyaları yeni ayarları taşır.

## Preserved behavior
- [x] PB-1 — Token yokken site, panel ve testler çalışır; görev başlamaz, test ortamında hiç başlamaz.
- [x] PB-2 — `CLICK_NAMES` izin listesi, taslaklar ve tıklama tablosu aynen kalır.
- [x] PB-3 — Ayar kapalıyken CSP değişmez; Turnstile kaynağı eskisi gibi.
- [x] PB-4 — Katman kuralları (`lint-imports`) geçerli; yeni route'un `permissions.py` satırı var.
- [x] PB-5 — `PageViewMiddleware` geri eklenirse eskisi gibi sayar.

## Out of scope
- bizesor'un şehir/ülke başlıklarıyla tıklama yeri, "Yardımcı oldu mu?" oyları, 7/30/90 gün seçimi ve
  `bar_list` çubuk grafikleri: şablonda bunlar yok; şablonun tablo görünümü korunur.
- bizesor spec 0024'ün iletişim formu sınırları ve "yalnızca Cloudflare'den gelen trafik" nginx kuralı.
- Cloudflare'in 184 günden eski verisi (geri getirilemez); grafik.

## Plan
1. bizesor'dan `app/integrations/cloudflare.py` ve `app/core/addresses.py`; ayarlar, `build_cloudflare`,
   `Dependencies.cloudflare`, CSP `web_analytics`, `set_env.py --cloudflare`, compose ve `.env` örnekleri.
2. Model `CloudflareDailyStat`, migration `0003`, `CloudflareStatRepository`, UnitOfWork.
3. `app/service/cloudflare.py` (planlayıcı, aralık, tur, okuma); registry `cloudflare`,
   `cloudflare_history`; `lifespan` görevi.
4. `PageViewMiddleware` eklenmez; `ClickFilter`.
5. `dashboard.html` yeniden, `admin/cloudflare.html`, route ve `permissions.py` satırı.
6. Testler; belgeler (`docs/domain.md`, `docs/security.md`, `docs/deployment.md`, `docs/architecture.md`
   "Kararlar").

## Proof
| Kriter | Test |
|---|---|
| CB-1 | `tests/integration/test_content.py::test_pages_are_not_counted_and_only_filtered_clicks_reach_the_daily_totals` |
| CB-2 | `tests/integration/test_cloudflare_history_page.py::test_a_day_kept_again_replaces_the_rows_before_it`, `tests/integration/test_auth.py::test_migrations_reach_head_without_drift` (head `0003`, tablo var) |
| CB-3 | `tests/unit/test_cloudflare_history.py` (planlayıcı, pencere, satırlar, tur: kapalı / kayıt / atlama / durma / kapanış), `tests/integration/test_cloudflare_history_page.py::test_a_run_keeps_the_days_cloudflare_gives` |
| CB-4 | `tests/integration/test_cloudflare_history_page.py::test_with_cloudflare_the_dashboard_shows_its_visits_and_the_kept_days`, `…::test_without_the_token_the_dashboard_says_so_and_shows_no_counts_of_its_own`, `…::test_when_cloudflare_fails_the_dashboard_says_so` |
| CB-5 | `tests/integration/test_cloudflare_history_page.py::test_the_history_page_sums_the_kept_days_and_escapes_cloudflares_names`, `…::test_a_bad_range_shows_the_default_with_a_notice`, `…::test_an_editor_may_open_the_history_page`, `tests/unit/test_cloudflare_history.py` (aralık) |
| CB-6 | `tests/unit/test_cloudflare_history.py::test_only_requests_from_this_sites_pages_count`, `…::test_private_addresses_never_count`, `…::test_the_same_click_within_two_seconds_counts_once`, `tests/integration/test_content.py::test_pages_are_not_counted_and_only_filtered_clicks_reach_the_daily_totals` (bot, yönetici, başka site, tekrar) |
| CB-7 | `tests/unit/test_web_analytics.py` (CSP açık/kapalı, ayar varsayılanı, boş token), `tests/integration/test_web_analytics_page.py::test_the_csp_opens_for_the_beacon_on_public_pages_only_when_on` |
| PB-1 | `tests/integration/test_cloudflare_history_page.py::test_without_the_token_…`; bütün testler `ENVIRONMENT=test` ile görevsiz çalışır |
| PB-2 | `tests/integration/test_content.py::test_pages_are_not_counted_…` (izin listesi dışı ad sayılmaz) |
| PB-3 | `tests/unit/test_security.py::test_csp_is_strict_and_allows_the_media_origin_only`, `tests/unit/test_web_analytics.py::test_when_off_the_csp_stays_closed_to_cloudflares_beacon` |
| PB-4 | `scripts/check` → `arch`; `tests/unit/test_security.py::test_every_admin_route_is_in_the_permission_table` |
| PB-5 | `tests/integration/test_content.py::test_the_kept_page_view_middleware_still_counts_when_added_back` |

## Definition of Done
- [x] `scripts/check` green
- [x] Every CB-* and PB-* checked (a test names it where possible)
- [x] Docs touched where behavior changed (`docs/domain.md`, `docs/security.md`, `docs/deployment.md`, `docs/architecture.md`)
- [x] Spec moved to `specs/done/` (immutable there)
