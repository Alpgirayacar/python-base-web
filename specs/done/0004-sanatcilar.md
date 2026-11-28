# Spec 0004 — Sanatçılar ve sitenin İngilizce mağaza tasarımı (mini)
<!-- Content in the document language from AGENTS.md (tr); headings, labels and Status values stay English. -->

- Status: Shipped
- Source: Sahibin isteği (2026-11-28): "sanatçı tablosu aç, aynı şu anki yazarlar gibi"; frontend
  örnek olarak sohohome.com/art'a benzeyecek. Orada her eser "'Eser adı' by Sanatçı" diye listelenir,
  süzgeçte sanatçı vardır, sıralamada A-Z ve Z-A bulunur. Ardından: "frontend'i de yap", "bu
  spec'te" — sitenin tasarımı da bu spec'e girer. Sonra: "fiyat bilgisi olmayacak demiştim",
  "tüm siteden"; "navbarın üstündeki siyah alanı tamamen sil".
- Supersedes: 0003 CB-1/CB-3'ün fiyat kısmı (fiyat, `shop.currency`, fiyata göre sıralama).

## Intent
Ürünler (eserler) bir sanatçıya bağlanır. Sanatçı, yazarlarla aynı biçimde panelden yönetilir (ad,
kısa ad, unvan, biyografi, fotoğraf). Site, katalogda sanatçıya göre süzer ve her sanatçının kendi
sayfasında eserlerini gösterir; böylece frontend "'Eser' by Sanatçı" kartlarını ve sanatçı süzgecini
kurabilir.

## Changed behavior
- [x] CB-1 — **Tablo.** Migration `0005`: `artists` (ad, slug, unvan — ör. "Painter", biyografi,
  fotoğraf; yazarlarla aynı kurallar); `products.artist_id` (boş bırakılabilir). Ürünü olan sanatçı
  silinemez (`artist_in_use`). Sanatçının fotoğrafı yerine konunca ya da kaldırılınca eskisi silinir.
- [x] CB-2 — **Panel: Sanatçılar** (`/admin/artists`, editör ve üstü). Yazarlar sayfasının aynısı:
  liste + yeni sanatçı formu, düzenleme, silme. Menüde "Ürünler"in altında. Her route
  `permissions.py`'de.
- [x] CB-3 — **Ürün formu ve listesi.** Ürün formunda "Sanatçı" seçimi; panelin ürün listesinde
  sanatçı sütunu ve sanatçı süzgeci; panelde ürün arama sanatçı adında da arar.
- [x] CB-4 — **Site.** `/products?artist=<slug>` süzgeci (diğer süzgeçlerle birlikte); sıralamaya
  `name_desc` (Z-A) eklenir; ürün sayfası ve ürün kartları için sanatçı bağlamda. `/artists`
  (eseri yayında olan sanatçılar, ada göre) ve `/artists/<slug>` (biyografi, fotoğraf, yayındaki
  eserleri, sayfalama). Bilinmeyen sanatçı 404. Sitede arama sanatçı adıyla da eser bulur.
  `sitemap.xml` sanatçı sayfalarını içerir.
- [x] CB-6 — **Fiyat yok.** Fiyat hiçbir yerde tutulmaz ve gösterilmez: migration `0005`
  `products.price`'ı kaldırır; panelin ürün formu ve listesi, sitenin kartları, eser sayfası ve
  sıralaması fiyatsızdır (sıralama: New in, A-Z, Z-A); `shop.currency` ayarı kullanılmaz.
- [x] CB-5 — **Site tasarımı ve İngilizce.** Herkese açık bütün sayfalar İngilizce (`lang="en"`):
  menünün üstünde şerit yok; ortada site adı, menü (Art, Artists, Journal, Contact, arama), mobilde açılır
  menü; ana sayfada büyük görsel alanı, öne çıkan eserler, yeni eserler, sanatçılar; katalogda süzgeç
  çubuğu (kategori, sanatçı, stok), sıralama, eser sayısı ve iki/dört sütunlu ızgara ("'Eser' by
  Sanatçı"); eser sayfasında galeri, bilgi kolonu, "Enquire about
  this work" düğmesi, sanatçı kutusu, ilgili eserler; sanatçı listesi ve sayfası; yazılar
  "Journal"; iletişim, arama ve hata sayfaları; form ve hata metinleri İngilizce (panel Türkçe
  kalır). Tasarım `site.css` + küçük bir `site.js` ile, sistem yazı tipleri (serif başlıklar), satır
  içi stil/script yok (CSP `'self'`), dar ekranda tek/iki sütun.

## Preserved behavior
- [x] PB-1 — Yazarlar, kategoriler, etiketler ve yazılar aynen çalışır.
- [x] PB-2 — Sanatçısız ürün kaydedilir ve gösterilir (alan isteğe bağlı).
- [x] PB-3 — Katman kuralları, CSP, yetki tablosu testi geçer.

## Out of scope
- Bir eserin birden çok sanatçısı (tek sanatçı; gerekirse sonra).
- Sanatçının ülkesi, doğum yılı, sosyal bağlantıları gibi ek alanlar (istenirse eklenir).
- Örnek sitenin markası, metinleri, görselleri kopyalanmaz; yalnızca düzen ve akış örnek alınır.
- Üyelik/üye fiyatı, favoriler, sepet (örnek sitede var; bizde yok).

## Plan
1. Model `Artist` (yazar kalıbı) + `products.artist_id`, migration `0005`, repository (`is_used`
   ürünlere bakar), `ArtistService` (`NamedEntityService`, fotoğraf kuralları yazarlardaki gibi).
2. Panel: taksonomi route'larına `artists` türü (aynı şablonlar, alanlar yazarlarınki),
   `permissions.py`, menü, hata metinleri.
3. Ürün formu/listesi: sanatçı seçimi, sütun, süzgeç; `ProductService` sanatçıyı kaydeder ve süzer.
4. Site: `artist` süzgeci, `name_desc`, `/artists`, `/artists/<slug>`, arama, sitemap; yer tutucu
   şablonlar.
5. Frontend: `base.html` (şerit, başlık, menü, alt bilgi), bütün site şablonları İngilizce,
   herkese açık sayfalar için İngilizce hata metinleri (`partials/messages_en.html`) ve sayfalama,
   `site.css`, `site.js` (mobil menü, galeri); tarayıcıda masaüstü ve mobil kontrol.
6. Testler (panel CRUD, kullanılan sanatçı silinemez, süzgeç, sanatçı sayfası, taslak eser
   görünmez, sıralama), `docs/domain.md`, `scripts/check` yeşil, commit + push.

## Notes
- Fiyatla birlikte `parse_price` ve onun birim testleri (`tests/unit/test_catalog.py`) kaldırıldı;
  fiyat testleri "fiyat görünmez" testlerine çevrildi.
- Sonradan eklenen: logo (`app/static/img/logo.svg`, `favicon.svg`; kaynak sahibin
  `studio.svg` dosyası, beyaz zemini ve gizli yer tutucu yazısı çıkarılıp kırpıldı) üst solda, alt
  bilgide ve site/panel sekme simgesinde.

## Definition of Done
- [x] `scripts/check` green
- [x] Every CB-* and PB-* checked (a test names it where possible)
- [x] Docs touched where behavior changed (`docs/domain.md`, `docs/security.md` ...)
- [x] Spec moved to `specs/done/` (immutable there)
