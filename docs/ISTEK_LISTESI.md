# EPUBArchiver — Kullanıcı İstek ve Geri Bildirim Listesi

Kullanıcılardan gelen her yeni istek veya hata bildirimi uygulamaya alınmadan önce bu dosyaya eklenir.

**Durumlar:** `bekliyor` · `planlandı` · `yapıldı`

| Tarih | Kimden | İstek / Bildirim | Durum | Sürüm |
|---|---|---|---|---|
| 2026-12-10 | Beta kullanıcısı | Basit modda PDF seçilince tarama başlamıyor; PDF seçilince tarama otomatik başlasın. | yapıldı | 0.5.2 |
| 2026-12-10 | Beta kullanıcısı | Stil incelemesi eski ayrı pencerede açılıyor ve kırpıntı ters renkli; tüm giriş noktaları metin düzenleyiciyi ilk bekleyen stilde açsın. | yapıldı | 0.5.2 |
| 2026-12-10 | Beta kullanıcısı | Stil adayı sayısı çok fazla (677), puanlar 0.00 ve kapak/arka kapak/tire parçaları soruluyor; yüksek güvenli tespitler otomatik onaylansın, düzenleyicide noktalı alt çizgiyle görünüp tek tıkla reddedilebilsin. | yapıldı | 0.5.3 |
| 2026-12-10 | Beta kullanıcısı | Sayfa ortasında boş satırla yapılan sahne geçişleri EPUB'da (özellikle Kindle'da) görünmüyor; görünür ayırıcı (`* * *` / `⁂` / `Boşluk`) ayarı ve sayfa sınırı olası sahne geçişleri için tek tıkla ekleme/kaldırma olsun. | yapıldı | 0.5.4 |
| 2026-12-10 | Geliştirici | Kullanıcı istek ve geri bildirimlerini takip eden merkezi `docs/ISTEK_LISTESI.md` dosyası oluşturulsun. | yapıldı | 0.5.4 |
| 2026-12-10 | Beta kullanıcısı | Gelişmiş modda özel bölüm XHTML/CSS şablonu düzenlenebilsin; `{{bolum_no}}`, `{{bolum_adi}}`, `{{icerik}}` vb. yer tutucularla canlı önizleme, doğrulama ve hazır şablonlar olsun. | planlandı | 0.6.0 |
| 2026-12-10 | Geliştirici | `samples/` klasörü olmayan bilgisayarlarda örnek kitaplara dayanan testler (`test_text_editor_perf.py` vb.) başarısız olmak yerine atlansın; 0.6.0 sürüm kapanışı ve kılavuz güncellemeleri tamamlansın. | planlandı | 0.6.0 |
