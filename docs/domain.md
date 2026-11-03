# Alan (domain)

Şablonun içerik modeli büyük şablonla (`python-base-big-layered`) aynıdır; şema `migrations/0001`'dir,
`0002` yalnızca oturumları değiştirir.

## Varlıklar

| Varlık | Tablo | Not |
|---|---|---|
| Yazı (Article) | `articles` | başlık, slug, özet, gövde (temiz HTML), SEO başlığı/açıklaması, durum, yayın zamanı, kategori, kapak, ses, okunma sayısı |
| Yazının yazarları | `article_authors` | sıralı (position) |
| Yazının etiketleri | `article_tags` | |
| Kategori | `categories` | ağaç (parent), sıra, açıklama |
| Etiket | `tags` | |
| Yazar | `authors` | ad, unvan, biyografi, fotoğraf |
| Saklanan dosya | `stored_files` | rastgele anahtar, tür (image/audio/document), içerik türü, boyut, sha256, görünen ad |
| Dosya eki | `file_attachments` | bir sahibin (yazı) bir roldeki (document) sıralı, başlıklı dosyaları |
| Yazı okunması | `article_views` | 24 saatlik tekilleştirme (ziyaretçi hash'i) |
| İletişim mesajı | `contact_messages` | new / read / archived |
| Site ayarı | `site_settings` | anahtar (ör. `home.hero`) + JSON değer |
| Yönlendirme | `redirects` | site içi eski yol → yeni yol, 301/302, kullanım sayısı |
| Günlük olay toplamı | `site_events_daily` | gün × tür (page/click) × ad × cihaz × kaynak → sayı, ziyaret |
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

**Belgeden içe aktarma** — DOCX/PDF (en fazla 20 MB, PDF en çok 300 sayfa): DOCX'in "Title" stili
başlık olur, Heading 1/2/3 → h2/h3/h4, Quote → blockquote; resimler atılır; metin temizlenir ve editöre
konur. Hiçbir şey saklanmaz; kaydı editör yapar.

**Taksonomi** — kullanılan kategori/etiket/yazar silinemez; alt kategorisi olan kategori silinemez;
kategori kendi altına taşınamaz.

**İletişim** — CSRF + honeypot + (varsa) Turnstile; aynı adresten günde en çok 5 mesaj; istemci adresi
başına dakikada `CONTACT_RATE_LIMIT_PER_MINUTE`.

**Yönlendirmeler** — kaynak ve hedef site içi yollardır (`/` ile başlar, `//` değil, kontrol karakteri
yok); kaynak benzersizdir; bir yol kendine yönlenemez. Bulunamayan her herkese açık GET önce buraya
bakar.

**İstatistik** — sayfa görüntüleme: başarılı HTML GET (yönetim, statik, medya, bot hariç); tıklama:
yalnızca izin listesindeki adlar (`app/web/tracking.py`, `CLICK_NAMES`). Günlük toplamlar Europe/Istanbul
gününe yazılır.

**Kullanıcılar** — en az bir etkin süper yönetici kalır; kimse kendi rolünü değiştiremez, kendini
kapatamaz ya da silemez; rol değişikliği ve kapatma açık oturumları bitirir.
