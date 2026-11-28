# Alan (domain)

Şablonun içerik modeli büyük şablonla (`python-base-big-layered`) aynıdır; şema `migrations/0001`'dir,
`0002` yalnızca oturumları değiştirir, `0003` Cloudflare'in günlük sayılarını tutan tabloyu ekler,
`0004` ürün kataloğunu ekler (spec 0003), `0005` sanatçıları ekler ve fiyat sütununu kaldırır
(spec 0004).

## Varlıklar

| Varlık | Tablo | Not |
|---|---|---|
| Yazı (Article) | `articles` | başlık, slug, özet, gövde (temiz HTML), SEO başlığı/açıklaması, durum, yayın zamanı, kategori, kapak, ses, okunma sayısı |
| Yazının yazarları | `article_authors` | sıralı (position) |
| Yazının etiketleri | `article_tags` | |
| Kategori | `categories` | ağaç (parent), sıra, açıklama |
| Etiket | `tags` | |
| Yazar | `authors` | ad, unvan, biyografi, fotoğraf |
| Ürün (Product) | `products` | ad, slug, SKU (isteğe bağlı, benzersiz), kısa açıklama, açıklama (temiz HTML), stok durumu, öne çıkan, durum, yayın zamanı, kategori, sanatçı, kapak, SEO alanları (spec 0003, 0004; fiyat yok) |
| Sanatçı (Artist) | `artists` | ad, unvan, biyografi, fotoğraf; yazarlar gibi (spec 0004) |
| Saklanan dosya | `stored_files` | rastgele anahtar, tür (image/audio/document), içerik türü, boyut, sha256, görünen ad |
| Dosya eki | `file_attachments` | bir sahibin (yazı / ürün) bir roldeki (yazıda document, üründe gallery) sıralı, başlıklı dosyaları |
| Yazı okunması | `article_views` | 24 saatlik tekilleştirme (ziyaretçi hash'i) |
| İletişim mesajı | `contact_messages` | new / read / archived; isteğe bağlı ürün (spec 0003) |
| Site ayarı | `site_settings` | anahtar (ör. `home.hero`) + JSON değer |
| Yönlendirme | `redirects` | site içi eski yol → yeni yol, 301/302, kullanım sayısı |
| Günlük olay toplamı | `site_events_daily` | gün × tür (page/click) × ad × cihaz × kaynak → sayı, ziyaret (spec 0002'den beri yalnızca tıklama) |
| Cloudflare günlük sayısı | `cloudflare_daily_stats` | gün × tür (total/pages/countries/sources/devices) × anahtar → sayfa görüntüleme, ziyaret |
| Yönetim kullanıcısı | `admin_users` | e-posta (küçük harf), ad, rol, etkin |
| Oturum | `auth_sessions` | token_hash, oluşturma, son görülme, bitiş, kapatılma |
| İşlem kaydı | `audit_log` | kim, rol, yöntem, yol, sonuç |

## İş kuralları

**Yazılar**
- Gövde her kayıtta `HtmlSanitizer` ile temizlenir (editörden de, içe aktarılan belgeden de).
- Özet boşsa gövdenin başından üretilir (300 karakter, kelimede kesilir).
- Slug boşsa başlıktan üretilir (Türkçe çeviri tablosu), benzersizdir (`-2`, `-3` ...).
- Yayınlamak, yayın zamanı yoksa şimdiyi yazar. Yalnızca taslaklar silinebilir.
- Yayındaki yazının slug'ı değişirse eski adresten yeni adrese 301 yazılır; eski yönlendirmeler de
  yeni adrese çevrilir (zincir tek adım kalır).
- Kapak ve ses birer dosya; belgeler sıralı, başlıklı bir liste. Yerine konan ya da kaldırılan dosya
  silinir (satırı ve baytları).
- Sitede yalnızca yayındaki yazılar görünür; taslak "bulunamadı"dır.
- Okunma, ziyaretçi başına 24 saatte bir sayılır; botlar sayılmaz.

**Ürünler (spec 0003, 0004)** — sepet, sipariş, ödeme ve fiyat yoktur; ziyaretçi ürün sayfasındaki "Contact us
about this product" ile iletişim formunu ürün seçili açar (`/contact?product=<slug>`).
- Açıklama her kayıtta `HtmlSanitizer` ile temizlenir; kısa açıklama boşsa açıklamadan üretilir.
- Fiyat tutulmaz ve hiçbir yerde gösterilmez (spec 0004; migration `0005` sütunu kaldırır).
  Sıralama: yeni eklenen, A-Z, Z-A.
- SKU isteğe bağlıdır, verilirse benzersizdir. Stok durumu `in_stock` / `out_of_stock` / `on_request`.
- Yayınlamak ve silmek yazılardaki gibidir (yalnızca taslak silinir); yayındaki ürünün slug'ı
  değişirse `/products/<eski>` → `/products/<yeni>` 301 yazılır.
- Kapak tek görsel; galeri sıralı görsel listesi. Yerine konan ya da kaldırılan görsel silinir.
- Kategori süzgeci alt kategorileri de kapsar. Sitede yalnızca yayındaki ürünler görünür.
- İletişim formuna gelen ürün slug'ı yayında değilse ya da yoksa yok sayılır (genel mesaj olur).
- Bir ürünün (eserin) isteğe bağlı tek bir sanatçısı vardır (spec 0004). Eseri olan sanatçı
  silinemez. Katalog sanatçıya göre süzülür, arama sanatçı adında da arar. `/artists` yalnızca
  yayında eseri olan sanatçıları listeler.

**Belgeden içe aktarma** — DOCX/PDF (en fazla 20 MB, PDF en çok 300 sayfa): DOCX'in "Title" stili
başlık olur, Heading 1/2/3 → h2/h3/h4, Quote → blockquote; resimler atılır; metin temizlenir ve editöre
konur. Hiçbir şey saklanmaz; kaydı editör yapar.

**Taksonomi** — kullanılan kategori/etiket/yazar silinemez (kategoriyi ürünler de kullanır); alt kategorisi olan kategori silinemez;
kategori kendi altına taşınamaz.

**İletişim** — CSRF + honeypot + (varsa) Turnstile; aynı adresten günde en çok 5 mesaj; istemci adresi
başına dakikada `CONTACT_RATE_LIMIT_PER_MINUTE`.

**Yönlendirmeler** — kaynak ve hedef site içi yollardır (`/` ile başlar, `//` değil, kontrol karakteri
yok); kaynak benzersizdir; bir yol kendine yönlenemez. Bulunamayan her herkese açık GET önce buraya
bakar.

**İstatistik (spec 0002)** — ziyaret ve sayfa görüntüleme **Cloudflare Web Analytics'ten** gelir; site
kendisi saymaz (sunucuda insanı bottan ayırmak tahmindir, Cloudflare yalnızca gerçek tarayıcıda çalışan
betikle sayar). Tıklama sitenin kendi sayacıdır ve ancak şunların hepsi sağlanırsa sayılır: ad izin
listesindedir (`app/web/tracking.py`, `CLICK_NAMES`), istek sitenin kendi sayfasından gelir
(`Sec-Fetch-Site: same-origin` ya da kendi `Origin`), bot değildir, panele girmiş yönetici değildir, iç
ağ adresi değildir ve aynı tarayıcı aynı adı 2 saniye içinde yeniden göndermemiştir. Günlük toplamlar
Europe/Istanbul gününe yazılır. `PageViewMiddleware` kodda durur ama eklenmez; geri açmak için
`app/main.py`'deki nota bakın.

**Kullanıcılar** — en az bir etkin süper yönetici kalır; kimse kendi rolünü değiştiremez, kendini
kapatamaz ya da silemez; rol değişikliği ve kapatma açık oturumları bitirir.

## Ziyaret sayıları: Cloudflare Web Analytics (spec 0002)

Cloudflare bölümü üç ayarla açılır (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_WEB_ANALYTICS_SITE_TAG`); token boş ya da yalnızca boşluksa kapalı sayılır. Cloudflare'in
veri toplaması için sayfalarda onun betiği çalışmalıdır: Web Analytics'te site "Automatic setup"
olduğunda Cloudflare betiği her sayfaya kendisi ekler; `CLOUDFLARE_WEB_ANALYTICS_BEACON=true` CSP'de
yalnızca bu betiğe ve rapor adresine izin verir. Sayfaya ikinci bir etiket koyulmaz, yoksa her ziyaret
iki kez sayılır.

**Kalıcı geçmiş.** Cloudflare veriyi yaklaşık 184 gün tutar. Uygulama açıldıktan 2 dakika sonra ve
sonra 6 saatte bir Cloudflare'in günlük sayılarını `cloudflare_daily_stats` tablosuna yazar: bugün
hiç, dün ve önceki gün her turda yeniden (geç gelen ölçümler için, eskinin yerine), daha eski günlerden
182 güne kadar yalnızca eksikler; yeniden eskiye, günler arasında 1 saniye; her türün günlük ilk 100
satırı. İlk tur Cloudflare'in elindeki ~6 ayı doldurur. Token reddedilirse tur durur, geçici hatada gün
atlanır ve sonraki turda yeniden denenir. Görev test ortamında hiç başlamaz.

**Panel.** Özet sayfası (`/admin`) son 30 günü Cloudflare'den canlı sorar (10 dk önbellek), "Kaynak:
Cloudflare Web Analytics" notunu ve verinin alındığı anı gösterir; günlük tablo kayıtlı günlerden gelir.
Ayar yoksa ya da Cloudflare yanıt vermezse sayfa yine açılır ve nedeni yazar; sahte ya da eski sayı
gösterilmez. `/admin/cloudflare` (editör ve üstü) istenen tarih aralığının (`bas`, `bit`; varsayılan
son 12 takvim ayı, en fazla 10 yıl) toplamını, aylık ve (93 güne kadar) günlük tablosunu ve
listelerini gösterir. Eski `site_events_daily` sayfa satırları silinmez, gösterilmez.
