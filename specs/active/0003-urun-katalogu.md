# Spec 0003 — Ürün kataloğu, ürün başına "Contact us", İngilizce site (mini)
<!-- Content in the document language from AGENTS.md (tr); headings, labels and Status values stay English. -->

- Status: In progress
- Source: Sahibin isteği (2026-11-28): şablon e-ticaret sitesi görünümünde olsun ama ödeme olmasın;
  sepet yok, her üründe "iletişime geç"; herkese açık sitenin tamamı İngilizce. Aynı gün: "backend'i
  yapalım, frontend'i adım adım ben vereceğim" — bu spec backend'i (veri, servis, route, panel) kapsar;
  herkese açık sayfaların tasarımı ve İngilizce metinleri sahibin vereceği adımlarla gelir.
- Supersedes: —

## Intent
Site bir ürün vitrinine dönüşür: ziyaretçi ürünleri kategoriye göre gezer, arar, ürün sayfasında
görselleri, fiyatı ve açıklamayı görür. Satın alma, sepet ve ödeme yoktur; her ürün sayfasındaki
"Contact us about this product" düğmesi, ürünü önceden seçilmiş iletişim formunu açar ve mesaj
panelde hangi ürünle ilgili olduğu görünerek düşer. Herkese açık sitenin bütün metinleri İngilizcedir.

## Changed behavior
- [x] CB-1 — **Ürün tablosu.** Migration `0004`: `products` (ad, slug, SKU (isteğe bağlı, benzersiz),
  kısa açıklama, açıklama (temiz HTML), fiyat (`numeric(12,2)`, boş = "Price on request"), para birimi
  (`site_settings`'ten tek değer, varsayılan USD), stok durumu `in_stock`/`out_of_stock`/`on_request`,
  öne çıkan, durum taslak/yayında, yayın zamanı, kategori, kapak görseli, SEO başlığı/açıklaması).
  Galeri görselleri mevcut `file_attachments` ile (rol `gallery`, sıralı). Kategoriler yazılarla ortak
  `categories` tablosundan; ürünü olan kategori silinemez.
- [x] CB-2 — **Panel: Ürünler** (`/admin/products`, editör ve üstü). Liste (arama, durum ve kategori
  süzgeci, sayfalama), yeni/düzenle formu (kapak + galeri yükleme, sıralama), yayınla/taslağa al,
  yalnızca taslak silinir. Yayındaki ürünün slug'ı değişirse eski adresten 301 yazılır (yazılardaki
  kural). Her route `permissions.py`'de.
- [x] CB-3 — **Site: katalog.** `/products` (ızgara; `category`, `stock` süzgeci; `sort`: en yeni /
  fiyat artan / fiyat azalan / ada göre; sayfalama; kategori süzgeci alt kategorileri de kapsar),
  `/products/{slug}` (galeri, fiyat ya da "Price on request", stok rozeti, açıklama, aynı kategoriden
  ilgili ürünler). Ana sayfa öne çıkan ürünleri ve kategorileri gösterir. Arama ürünleri de bulur.
  Taslak ürün "bulunamadı"dır. `sitemap.xml` ürünleri içerir.
- [x] CB-4 — **Ürün başına iletişim.** Ürün sayfasındaki düğme `/contact?product=<slug>`'ı açar; form
  ürünü gösterir, konu "Inquiry: <ürün adı>" olarak dolar. `contact_messages`'a boş bırakılabilir
  `product_id` eklenir; panelde mesaj listesi ve ayrıntısı ürünü (bağlantıyla) gösterir, ürüne göre
  süzülür. Geçersiz/taslak ürün slug'ı sessizce yok sayılır (genel mesaj olur). Mevcut korumalar
  (CSRF, honeypot, Turnstile, günlük 5 mesaj, rate limit) aynen geçerli. Tıklama sayacına
  `product_contact` adı eklenir.
- [x] CB-5 — **Yeni sayfaların şablonları yer tutucudur.** `/products`, `/products/{slug}` ve ana
  sayfadaki ürün bölümü İngilizce, sade şablonlarla gelir; route'lar tasarımın ihtiyaç duyacağı bütün
  veriyi (ürün, galeri, fiyat, stok, ilgili ürünler, süzgeçler, sayfalama) bağlama koyar. Asıl tasarım
  ve mevcut sayfaların İngilizceye çevrilmesi sahibin frontend adımlarıyla yapılır (bu spec'in dışı).

## Preserved behavior
- [x] PB-1 — Yazılar (blog) sitede ve panelde eskisi gibi çalışır; yalnızca site tarafı metinleri İngilizce.
- [x] PB-2 — Ürünsüz gönderilen iletişim mesajı eskisi gibi kaydedilir ve panelde görünür.
- [x] PB-3 — Katman kuralları (`lint-imports`), CSP (satır içi stil/script yok), yetki tablosu testi geçer.
- [x] PB-4 — Kategori/etiket kuralları (kullanılan silinemez, ağaç) yazılar için aynen geçerli.
- [x] PB-5 — Yönlendirmeler, Cloudflare istatistikleri ve süzgeçli tıklamalar değişmez.

## Out of scope
- Sepet, sipariş, ödeme, kargo, vergi, müşteri hesabı, favoriler.
- Ürün varyantları (beden/renk) ve varyant başına stok/fiyat — gerekirse ayrı spec.
- Çok dilli site (yalnızca İngilizce); çoklu para birimi.
- WhatsApp düğmesi (açık soru 3'e göre eklenebilir).
- Herkese açık sayfaların tasarımı ve İngilizce metinleri (sahibin frontend adımları).

## Decisions (önerilen varsayılanlar; sahip değiştirebilir)
1. **Panel dili:** Türkçe kalır.
2. **Fiyat:** boş bırakılabilir; boşsa site "Price on request" gösterir. Fiyatı hiç göstermemek
   frontend kararıdır (veri yine de durur).
3. **İletişim kanalı:** site içi form; WhatsApp bu spec'in dışında.
4. **Blog:** yazılar backend'de olduğu gibi kalır; sitede gösterilip gösterilmeyeceği frontend kararı.

## Plan
1. Model + migration `0004` (`products`, `contact_messages.product_id`), repository, `ProductService`
   (yazı servisindeki slug/sanitize/yayın/301 kurallarını ortak yardımcıya çekerek); birim testleri.
2. Taksonomi: kategori silme kuralı ürünleri de sayar.
3. Panel: `/admin/products` route'ları, şablonlar, menü maddesi, `permissions.py` + menü testi.
4. Site: katalog, kategori, ürün sayfası, ana sayfa, arama, sitemap; entegrasyon testleri.
5. İletişim: `?product=` akışı, `product_id` kaydı, panelde gösterim/süzgeç; testler.
6. `docs/domain.md`, `docs/architecture.md`, README güncellemesi; `scripts/check` yeşil.

## Notes
- Yolda bulunan eski hata da düzeltildi: panelde mesaj ayrıntısı sayfası hiç açılmıyordu
  (`admin/base.html`'in içe aktardığı `message` makrosu aynı adlı bağlam değişkenini gölgeliyordu);
  değişken `item` oldu, ürünlü iletişim testi bu sayfayı açıyor.
- Ürün adresi önekidir, ayar değildir: `/products` (`app.service.catalog.PRODUCT_PATH_PREFIX`).
- Spec, frontend adımları bitince `specs/done/`'a taşınacak.

## Definition of Done
- [x] `scripts/check` green
- [x] Every CB-* and PB-* checked (a test names it where possible)
- [x] Docs touched where behavior changed (`docs/domain.md`, `docs/security.md` ...)
- [ ] Spec moved to `specs/done/` (immutable there)
