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
| 2026-12-10 | Beta kullanıcısı | Gelişmiş modda özel bölüm XHTML/CSS şablonu düzenlenebilsin; `{{bolum_no}}`, `{{bolum_adi}}`, `{{icerik}}` vb. yer tutucularla canlı önizleme, doğrulama ve hazır şablonlar olsun. | yapıldı | 0.6.0 |
| 2026-12-10 | Geliştirici | `samples/` klasörü olmayan bilgisayarlarda örnek kitaplara dayanan testler (`test_text_editor_perf.py` vb.) başarısız olmak yerine atlansın; 0.6.0 sürüm kapanışı ve kılavuz güncellemeleri tamamlansın. | yapıldı | 0.6.0 |
| 2026-12-26 | Beta kullanıcısı | *Sabah Yıldızı* (v0.6.1): hep kalın konuşan karakterin (Ragnar) replikleri stiller onaylandığı hâlde EPUB'da kalın çıkmıyor. | yapıldı | 0.6.2 |
| 2026-12-26 | Beta kullanıcısı | Sahne bitince zaman atlamasını gösteren boş satır (sahne geçişi) EPUB'da eksik kalıyor; kullanıcı elle `<br/><br/>` eklemek zorunda kalıyor. | yapıldı | 0.6.2 |
| 2026-12-26 | Beta kullanıcısı | Stil onay ekranı tek kelimeyi gösteriyor; cümle olan stiller satır/sayfa sınırında bölünmeden metinde ve PDF'te bütün hâlde gösterilip tek kararla onaylansın. | yapıldı | 0.6.2 |
| 2026-12-26 | Geliştirici | `_is_ornament` kısa metin/diyalog satırlarını (`Daxo.`, `nacaklardı.`, `“Sevro!”`) süs sanıp EPUB'dan siliyor ve sahne boşluklarını gizliyor. | yapıldı | 0.6.2 |
| 2026-12-26 | Geliştirici | Arayüz hataları: `Kitap › Sahne Geçişi Gösterimi` menüsünde tanımsız `_sync_actions` (`AttributeError`), Eğitim Verisi Dışa Aktar'da tanımsız `_cancel`, ve Basit Mod'da bekleyen stil varken uyarmadan dışa aktarım. | yapıldı | 0.6.2 |
| 2026-12-28 | Geliştirici | Sahne geçişi gösterimi Aktar'dan Kontrol et'e taşınsın, kitaba özel olsun; yazı ya da XHTML kodu yazılabilsin. | planlandı | 0.8.0 |
| 2026-12-28 | Geliştirici | Başlangıç'taki listeden kitap kaldırılabilsin, istenirse proje dosyası da silinebilsin (PDF ve EPUB silinmez). | planlandı | 0.8.0 |
