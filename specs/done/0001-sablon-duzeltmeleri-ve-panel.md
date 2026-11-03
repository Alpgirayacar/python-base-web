# Spec 0001 — Şablon düzeltmeleri ve yönetim paneli görünümü (mini)
<!-- Content in the document language from AGENTS.md (tr); headings, labels and Status values stay English. -->

- Status: Shipped
- Source: Kullanıcının isteği (2026-11-03): bizesor.com bu şablondan kurulurken çıkan hatalar
  şablonda düzeltilsin; yönetim paneli sitesiz, nötr bir tasarım alsın (beyaz + koyu bej, solda koyu
  bej menü), bizesor ve Hristiyan İlahiler panellerindeki düzene benzesin.

## Intent
Bu şablondan üretilen her projede tekrar eden dört kurulum hatası şablonun kendisinde düzeltiliyor:
CI'da `scripts/check` 126 ile düşüyor, yüklenen dosyaları Nginx okuyamıyor (403), `.env`'deki boş
değerler "ayarlı" sayılıyor ve Nginx arkasında ziyaretçi adresi Docker ağ geçidi görünüyor. Ayrıca
şimdiye kadar biçimsiz olan `/admin` sayfaları her projede kullanılabilecek nötr bir tasarım alıyor.

## Changed behavior
- [x] CB-1 — CI `sh scripts/check` ile çalışır ve git'te `scripts/check` 100755 kipindedir; Windows'ta oluşturulan projede de CI 126 ile düşmez.
- [x] CB-2 — `LocalFileStorage` ile yazılan dosya 0644 kipindedir (Nginx başka kullanıcıyla okuyabilir).
- [x] CB-3 — Ortam değişkeni boş verilirse (`TURNSTILE_SECRET_KEY=`, compose'da `${X:-}`) ayar hiç verilmemiş sayılır; captcha sırsız açılmaz.
- [x] CB-4 — Üretimde uvicorn `--proxy-headers --forwarded-allow-ips "*"` ile çalışır: istemci adresi Nginx'in gönderdiği `X-Forwarded-For`'dan gelir.
- [x] CB-5 — Panelin her sayfası aynı düzeni kullanır: solda koyu bej (`#6b5b45`) menü (`{{ app_name }}` + "Yönetim Paneli", simgeli maddeler, açık sayfa beyaz zeminde işaretli), üstte sayfa adı, kullanıcının adı, rolü ve "Çıkış yap"; kartlar, tablolar, rozetler, bildirimler.
- [x] CB-6 — Menüde yalnızca rolün açabildiği bölümler görünür (editör: Özet, Yazılar, Kategoriler, Etiketler, Yazarlar; yönetici: + Mesajlar, Ayarlar, Yönlendirmeler; süper yönetici: + Kullanıcılar, İşlem kaydı).
- [x] CB-7 — Giriş sayfası ortada tek kart (Google düğmesi; yerelde geliştirici girişi); dar ekranda (900 px altı) menü bir düğmeyle açılıp kapanır, JavaScript yoksa açık durur. Sistem yazı tipi kullanılır; hiçbir sayfada satır içi stil ya da script yoktur (CSP `'self'`).

## Preserved behavior
- [x] PB-1 — Bütün panel işlemleri, adresleri, form alan adları ve `name="csrf_token" value=...` sırası aynıdır; mevcut testler değişmeden geçer.
- [x] PB-2 — Herkese açık sitenin görünümü değişmez (`site.css` ve sitenin şablonlarına dokunulmaz).
- [x] PB-3 — Dolu verilen ayarlar eskisi gibi okunur; zorunlu ayarlar (ör. `SESSION_SECRET`) boş verilirse yine başlangıçta hata verir.

## Notes
- Testler: CB-2 `tests/unit/test_files.py` (Windows'ta atlanır), CB-3 `tests/unit/test_security.py`,
  CB-5…CB-7 `tests/integration/test_admin_panel.py`. CB-1 `git ls-files -s scripts/check` ile, CB-4
  `docker compose -f docker-compose.prod.yaml config` ile denendi; CB-7'nin dar ekran menüsü tarayıcıda
  375 px'te denendi. Dosya kipi testi Linux imajında (`docker build --target test`) çalışıp geçti.
- Ek düzeltme: `docs/deployment.md`'deki `chmod 750 data` Nginx'in klasörden geçmesini de
  engelliyordu (yine 403); `chmod 711 data` yapıldı.
- Tasarım bizesor'un `specs/active/0002-yonetim-paneli-gorunum.md`'sinden alındı; site adı, logo,
  gömülü yazı tipleri ve yalnız bizesor'da olan sayfaların stilleri (posta kutusu, etiket seçici,
  özet çubukları) alınmadı.
- Hata sayfaları (403, 404) menüsüz tek kart olarak görünür: hata işleyicisi oturumu sayfaya vermez.

## Out of scope
- Yeni panel özellikleri (grafik, toplu işlem, görsel seçici, zengin editör).
- `python-base-big-layered` (ayrı oturumda güncelleniyor).

## Plan
1. `.github/workflows/check.yml`: `sh scripts/check`; ilk commit'te `scripts/check` 100755.
2. `app/integrations/storage/local.py`: rename'den önce `os.chmod(..., 0o644)` + birim testi.
3. `app/core/config.py`: `env_ignore_empty=True` + birim testi.
4. `docker-compose.prod.yaml`: `--forwarded-allow-ips "*"` bayrağı (yalnızca 127.0.0.1'e açık port).
5. `admin.css` (renk değişkenleri, düzen, kart, tablo, form, rozet, bildirim, giriş, dar ekran), `admin.js` (dar ekran menüsü), `_icons.html`, `base.html`, `login.html`, diğer panel sayfaları.
6. `tests/integration/test_admin_panel.py`; belgeler (`README.md`, `docs/deployment.md`, `docs/security.md`).
7. `scripts/check` yeşil; uygulamayı çalıştırıp `/admin`'e tarayıcıda bakmak; commit + push.

## Definition of Done
- [x] `scripts/check` green
- [x] Every CB-* and PB-* checked (a test names it where possible)
- [x] Docs touched where behavior changed (`README.md`, `docs/security.md`, `docs/deployment.md`)
- [x] Spec moved to `specs/done/` (immutable there)
