<p align="center"><img src="resources/icon/icon_256.png" width="128" alt="EPUBArchiver simgesi"></p>

# EPUBArchiver

Taranmış veya metin tabanlı Türkçe roman PDF'lerini yüksek doğrulukla **EPUB 2.0.1** (Kindle / e-okuyucu uyumlu) formatına dönüştüren Windows masaüstü uygulaması ve komut satırı aracı.

> **English Summary:** EPUBArchiver is a Windows desktop application (PyQt6) and CLI tool that converts scanned or born-digital Turkish novel PDFs into clean, Kindle-ready **EPUB 2.0.1** books. It combines Tesseract 5 (`tessdata_best`) OCR, automatic two-page spread splitting, deskewing, drop-cap and chapter-number recovery, image-based italic/bold detection with a 2× crop review queue, book-specific proper-name correction, and epubcheck-verified EPUB packaging — shipped as a self-contained Windows bundle requiring no Python or Tesseract installation.

---

## Ekran Görüntüleri

<!-- Ekran görüntülerini docs/img/ klasörüne ekledikten sonra aşağıdaki bağlantılar otomatik görünecektir. -->

| Ana Pencere ve Sayfa İnceleme | Stil Onay Penceresi (2× Kırpıntı) |
| --- | --- |
| ![Ana pencere](docs/img/ana-pencere.png) | ![Stil inceleme](docs/img/stil-inceleme.png) |

---

## Ne Yapar?

Taranmış kitap PDF'leri genellikle eğik taramalar, çift sayfa cilt gölgeleri, bozuk gömülü OCR katmanları, sayfa üstbilgileri, satır sonu tirelemeleri ve kaybolan italik/kalın vurgular içerir. EPUBArchiver bu sorunları token tabanlı bir veri modeli (`Project → Page → Line → Word`) üzerinde çözerek:

- Metni düz string yerine koordinatlı kelime token'larıyla işler; stil onayı, elle düzenleme ve geri alma işlemleri karakter konumu (offset) olmadan kararlı kelime kimlikleri üzerinden yürür.
- Gömülü font olmadan, sade CSS (`em`/`%` birimleri, sabit renk yok — Kindle gece modu uyumlu) ile **EPUB 2.0.1 / XHTML 1.1** çıktısı üretir.
- Tüm çalışmayı `.epubproje.json` proje dosyasında atomik olarak (`.bak` yedeğiyle) saklar; tarama ve düzeltmelere kalınan yerden devam edilebilir.

---

## Özellikler

- **Akıllı OCR ve Görüntü İşleme:**
  - Tesseract 5 (`tessdata_best` `tur` + `osd`, `--oem 1`, `--psm 4`), düşük güvenli satırlarda 1.5× / 2.0× yeniden okuma.
  - Yatay çift sayfa taramalarda otomatik cilt gölgesi / boşluk tespiti ile sol-sağ sayfa bölme.
  - Otomatik eğiklik düzeltme (deskew), parlaklık/kontrast iyileştirme ve sayfa bazlı veya toplu okuma alanı (ROI).
  - Doğuştan dijital PDF'lerde metin katmanını doğrudan kullanma; taranmış PDF üzerindeki düşük kaliteli eski OCR katmanlarını reddedip yeniden okuma.
- **Türkçe Dil ve Metin Akışı:**
  - Türkçe büyük/küçük harf kurallarına tam uyum (`i↔İ`, `ı↔I`), NFC normalizasyonu, kesme/tırnak/diyalog tire normalizasyonu (`’`, `“ ”`, `— `).
  - 300.000+ kelimelik Türkçe kelime listesiyle OCR karışıklık düzeltmesi (`ı/i`, `ş/s`, `ğ/g`, `rn/m`, `0/O`, `1/l/I`) ve satır sonu tireleme birleştirme.
  - Üstbilgi/altbilgi, sayfa numarası ve bölüm süs çizgisi (`ornament`) temizliği; drop cap (büyük ilk harf) ve bölüm numarası kurtarma; otomatik bölüm/kısım tespiti ve numara dizisi onarımı.
- **Stil Tespiti ve Onay Kuyruğu:**
  - Taranmış sayfalarda görüntüden italik (shear-projection) ve kalın (distance-transform) tespiti.
  - 2× büyütülmüş PDF kırpıntısı, bağlam cümlesi ve hızlı klavye kısayollarıyla (`Enter` onayla, `Del` reddet, `Boşluk` atla) onay penceresi; yalnızca onaylanan stiller EPUB'da `<i>`/`<b>` olur.
- **Düzenleme ve Kalite Araçları:**
  - Çift tıkla kelime düzenleme, `Ctrl+Tık` ile paragraf başı döngüsü, sağ tıkla satır rolü değiştirme.
  - Türkçe duyarsız **Bul / Değiştir** (`Ctrl+F` / `Ctrl+H`), **Geri Al / Yinele** (`Ctrl+Z` / `Ctrl+Y`), **Şüpheli Kelimeler Arası Gezinme** (`F3` / `Shift+F3`).
  - Kullanıcıya özel **Terim Sözlüğü** ve kitaba özel **Karakter Adları** (ön maddedeki *Dramatis Personae* sayfalarından otomatik çıkarım).
  - Gizlilik korumalı **Hata Bildir** (PDF'i eklemeden günlük ve aktif sayfa görüntüsüyle `.zip` raporu) ve iki parçalı **Güncelleme Yükle** (`SHA-256` doğrulamalı, hatalı sürümde otomatik geri dönüşlü).

---

## Ölçülen Doğruluk

5 tam Türkçe roman PDF'i (toplam **3.107 sayfa**, 15 elle doğrulanmış referans sayfa) üzerinde ölçülen sonuçlar:

| Ölçüm | Sonuç |
| --- | --- |
| **OCR Karakter Hata Oranı (CER)** | **%0.32** (15 referans sayfa; gövde sayfalarında %0.19) |
| **OCR Kelime Hata Oranı (WER)** | **%1.22** (ham OCR %3.66 → son işlem sonrası) |
| **İtalik Tespiti (taranmış sayfa)** | **%100.0 isabet / %98.4 kapsama / F1 %99.2** (126 TP, 0 FP, 2 FN) |
| **Kalın Tespiti (gövde + başlık)** | **%100.0 isabet / %100.0 kapsama / F1 %100.0** (tümü %100.0 / %92.7) |
| **EPUB Doğrulama (`epubcheck`)** | **5/5 kitapta 0 hata / 0 uyarı** (EPUB 2.0.1) |
| **Birim ve Entegrasyon Testleri** | **321/321 yeşil** (`pytest`) |

---

## Kurulum

### Son Kullanıcı (Windows — Kurulum Gerekmez)

1. [Releases](../../releases) sayfasından `EPUBArchiver-0.2.0-windows.zip` dosyasını indirin ve bir klasöre çıkarın.
2. `EPUBArchiver.exe` dosyasını çalıştırın. Python veya Tesseract kurmanıza gerek yoktur; tüm bağımlılıklar ve Türkçe dil dosyaları paketin içindedir.
3. Sonraki küçük sürümlerde yalnızca `app-X.Y.Z.zip` (ve `.sha256`) dosyasını indirip uygulama içinden **Yardım › Güncelleme Yükle…** ile güncelleyebilirsiniz.

Detaylı kullanım rehberi için [KULLANIM.md](KULLANIM.md) dosyasına bakın.

### Geliştirici Kurulumu (Windows 10/11, Python 3.12)

1. **Tesseract 5** kurun (UB Mannheim Windows kurulumu, varsayılan yol `C:\Program Files\Tesseract-OCR`).
2. Sanal ortamı oluşturup bağımlılıkları yükleyin:
   ```powershell
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. Uygulamayı veya CLI aracını çalıştırın:
   ```powershell
   # Masaüstü arayüzü
   .venv\Scripts\python EPUBArchiverApp.py

   # Komut satırı (CLI)
   .venv\Scripts\python epub_uretici.py kitap.pdf -o kitap.epub --rapor
   ```
4. Testleri çalıştırın:
   ```powershell
   .venv\Scripts\python -m pytest
   ```

---

## Paketleme (`build.bat`)

PyInstaller (`--onedir --windowed`) ve küçük güncelleme paketi tek betikle üretilir:

```powershell
# İlk seferde PyInstaller kurulumu
.venv\Scripts\pip install pyinstaller

# Tam çalışma ortamı paketi (dist\EPUBArchiver\) + küçük güncelleme paketi (dist\app-X.Y.Z.zip + .sha256)
.\build.bat

# Yalnızca küçük güncelleme paketi (~200 KB)
.\build.bat --app-only
```

---

## Proje Yapısı

```text
├── EPUBArchiverApp.py          # Masaüstü arayüz giriş noktası
├── epub_uretici.py             # Motor dış cephesi ve CLI girişi
├── launcher.py                 # PyInstaller başlatıcısı (güncelleme yükleme + otomatik geri dönüş)
├── epubarchiver.spec           # PyInstaller --onedir --windowed tarifi
├── build.bat                   # Windows derleme ve paketleme betiği
├── build_scripts/
│   └── build_app_zip.py        # Küçük güncelleme .zip + .sha256 üreticisi
├── epubarchiver/
│   ├── models.py               # Project → Page → Line → Word veri modeli
│   ├── turkish.py              # Türkçe harf dönüşümleri, NFC, kelime listesi, Kindle temizliği
│   ├── image_processing.py     # Render, deskew, çift sayfa bölme, ROI, disk önbelleği
│   ├── text_layer.py           # PDF metin katmanı okuma ve kalite ölçümü
│   ├── ocr/                    # OcrEngine arayüzü, Tesseract motoru, son işlem + terim sözlüğü
│   ├── pipeline.py             # Tek sayfa hattı (metin katmanı / OCR / drop cap / bölüm no)
│   ├── style_detector.py       # Görüntüden italik/kalın tespiti ve StyleBox gruplama
│   ├── names.py                # Dramatis Personae çıkarımı ve özel ad düzeltme
│   ├── text_flow.py            # Üstbilgi temizliği, tireleme, paragraf akışı, bölüm tespiti
│   ├── epub_builder.py         # EPUB 2.0.1 / XHTML 1.1 paketleyici
│   ├── project_store.py        # Atomik .epubproje.json okuma/yazma ve şema göçü (v0→v1→v2)
│   ├── converter.py            # Paralel tarama, önbellek ve dışa aktarma çekirdeği
│   ├── bug_report.py           # Gizlilik korumalı hata raporu paketleyici
│   ├── updater.py              # SHA-256 doğrulamalı atomik güncelleme motoru
│   └── ui/                     # PyQt6 koyu tema arayüzü, diyaloglar, worker'lar, HangWatchdog
├── resources/
│   ├── tessdata/               # tessdata_best tur + osd dil modelleri
│   ├── tr_kelimeler.txt        # Türkçe frekans sözlüğü
│   └── terim_sozlugu.json      # Varsayılan terim sözlüğü
├── tools/                      # OCR, stil ve ad doğruluk ölçüm araçları
└── tests/                      # 321 pytest birim ve entegrasyon testi
```

---

## Geliştirme Süreci

Proje 5 aşamada, her aşama sonunda gerçek roman PDF'leri üzerinde sayısal doğruluk ölçümü (`CER`/`WER`, stil F1, `epubcheck`) ve bağımsız kod incelemesi yapılarak geliştirildi:

1. **Aşama 1 — Motor Çekirdeği:** Veri modeli (`Project → Page → Line → Word`), Türkçe yardımcıları, görüntü işleme, Tesseract 5 entegrasyonu ve proje dosyası saklama kuruldu.
   - *Öğrenilenler:* Taranmış PDF'lerin üzerindeki eski OCR metin katmanları (PDF-XChange, ABBYY, PSPDFKit) kelime listesi testini %95+ ile geçse bile bizim OCR'ımızdan 5–10× daha hatalı çıktı; bu yüzden taranmış sayfalarda gömülü katman reddedilip kendi OCR'ımız çalıştırılıyor. `--psm 4`, `--psm 6`'ya kıyasla belirgin biçimde daha az kenar çöpü üretti. Yatay çift sayfalarda geniş siyah zeminli sayfaları cilt gölgesinden ayırmak için genişlik oranı sınırı (%7) eklendi.
2. **Aşama 2 — Metin Akışı ve EPUB:** Üstbilgi/altbilgi tespiti, tireleme birleştirme, paragraf akışı, bölüm tespiti, EPUB 2.0.1 paketleyici ve CLI tamamlandı.
   - *Öğrenilenler:* Bölüm başlarındaki süs çizgileri (`ornament`) ve büyük ilk harfler (drop cap) satır OCR'ını bozuyordu; görüntüden drop cap ve bölüm numarası kurtarma + dizi ofset onarımı ile 5 tam kitapta bölüm dizileri eksiksiz kuruldu ve gövdeye sızan üstbilgi sayısı 121'den 5'e indirildi.
3. **Aşama 3 — Masaüstü Arayüzü:** Koyu temalı PyQt6 arayüzü, ROI çizimi, `Ctrl+Tık` paragraf başı, terim sözlüğü ve arka plan iş parçacıkları (`QThread` + worker'lar) eklendi.
   - *Öğrenilenler:* İş parçacığı sinyallerini `lambda`'ya bağlamak PyQt6'da aralıklı erişim ihlallerine (access violation) yol açabildiği için tüm iş parçacığı bağlantıları GUI nesnesinin `@pyqtSlot` metodlarına `QueuedConnection` ile bağlandı; donma ve yerel çökmeler için `HangWatchdog` + `faulthandler` (`crash.log`) eklendi.
4. **Aşama 4 — Stil Sistemi:** Tesseract LSTM'in vermediği italik/kalın bilgisi için görüntü tabanlı tespit (`shear-projection` + `distance-transform`), `StyleReviewDialog` (2× kırpıntı) ve XHTML `<i>`/`<b>` entegrasyonu yapıldı.
   - *Öğrenilenler:* Küçük noktalama işaretlerini (tırnak, virgül) eğim hesabından ayıklamak ve kesme işaretli özel adlarda yalnız kökü ölçmek italik kapsamasını %98.4'e, isabeti %100'e taşıdı.
5. **Aşama 5 — Cila, Özel Ad Düzeltme ve Paketleme:** `QUndoStack` geri al/yinele, Türkçe Bul/Değiştir, `F3` şüpheli kelime gezinmesi, *Dramatis Personae* çıkarımı + şema v2 göçü, gizlilik korumalı Hata Bildir ve iki parçalı PyInstaller/güncelleme sistemi eklendi.
   - *Öğrenilenler:* Büyük çalışma ortamı paketinden (~150+ MB) ayrılan ~200 KB'lık uygulama güncelleme paketi (`app-X.Y.Z.zip`) + `launcher.py` otomatik geri dönüşü, teknik olmayan son kullanıcılar için hızlı ve güvenli güncelleme sağladı.

---

## Üçüncü Taraf Bileşenler ve Lisansları

| Bileşen | Kullanım Amacı | Lisans |
| --- | --- | --- |
| **PyMuPDF (fitz)** | PDF okuma, metin katmanı ve sayfa render | **GNU AGPL-3.0** |
| **PyQt6** | Masaüstü kullanıcı arayüzü | **GNU GPL-3.0** |
| **Tesseract OCR** | Optik karakter tanıma motoru | **Apache-2.0** |
| **tesseract-ocr / tessdata_best** (`tur`, `osd`) | Türkçe ve yönelim OCR dil modelleri | **Apache-2.0** |
| **OpenCV (`opencv-python-headless`)** | Görüntü işleme, deskew, stil tespiti | **Apache-2.0** |
| **NumPy** | Sayısal görüntü dizileri | **BSD-3-Clause** |
| **RapidFuzz** | Bulanık metin ve ad eşleştirme | **MIT** |
| **FrequencyWords (`tr_full.txt`)** | Türkçe kelime frekans listesi (`resources/tr_kelimeler.txt`) | **CC-BY-SA 4.0** |

---

## Lisans

Bu proje **GNU Affero General Public License v3.0 (AGPL-3.0)** ile lisanslanmıştır. Ayrıntılar için [LICENSE](LICENSE) dosyasına bakın.
