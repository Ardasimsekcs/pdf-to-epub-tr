# Değişiklik Günlüğü

Bu projedeki tüm önemli değişiklikler bu dosyada belgelenir.

Biçim [Keep a Changelog](https://keepachangelog.com/tr/1.1.0/) kurallarına ve
[Anlamsal Sürümleme](https://semver.org/lang/tr/) düzenine uygundur.

## [0.2.0] - 2026-12-06

### Eklenenler
- İki parçalı Windows paketleme sistemi: PyInstaller çalışma ortamı (`--onedir --windowed`) ve küçük uygulama güncelleme paketi (`app-X.Y.Z.zip` + `.sha256`).
- Uygulama içi güncelleme yükleme penceresi (`Yardım › Güncelleme Yükle…`), SHA-256 bütünlük doğrulaması ve yeni sürüm değişiklik notları önizlemesi.
- Başlatıcı (`launcher.py`): `%LOCALAPPDATA%\EPUBArchiver\app\` altındaki en yeni geçerli sürümü yükler; açılış hatasında önceki sürüme veya gömülü koda otomatik geri döner.
- İtalik/kalın stil tespiti, stil inceleme penceresi ve EPUB çıktısında `<i>`/`<b>` desteği.
- Şüpheli kelimeler arasında gezinme, bul/değiştir, geri al/yinele, karakter adları düzeltme ve hata raporu paketleme araçları.

## [0.1.0] - 2026-12-06

### Eklenenler
- Türkçe PDF → EPUB 2.0.1 motor çekirdeği: çift sayfa bölme, Tesseract 5 OCR, sözlük tabanlı Türkçe son işleme ve atomik `.epubproje.json` kayıt sistemi.
- Metin akışı analizi: üstbilgi/altbilgi/sayfa numarası temizliği, büyük ilk harf (drop cap), bölüm tespiti, tireleme, paragraf birleştirme ve EPUB 2.0.1 üretimi.
- PyQt6 koyu temalı masaüstü arayüzü: sayfa görünümü, okuma alanı (ROI), `Ctrl+Tık` paragraf başı döngüsü, toplu tarama, terim sözlüğü ve dönen dosya günlüğü.
