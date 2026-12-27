---
trigger: always_on
description: EPUBArchiver temel kararları, proje yapısı ve çekirdek mimari kuralları (veri modeli, proje dosyası, OCR motoru, stil tespiti, OCR sonrası kurtarma).
---

# EPUBArchiver — Türkçe PDF → EPUB Dönüştürücü

Taranmış veya metin tabanlı Türkçe roman PDF'lerini yüksek doğrulukla EPUB 2.0.1'e dönüştüren masaüstü uygulaması (web arayüz: `pywebview` + WebView2). Son kullanıcı teknik olmayan bir roman okuru; Windows kullanıyor ve kitapları Kindle'da, telefonda ve PC'de okuyacak.

Orijinal şartname: `docs/SARTNAME.md`. Aşama komutları: `docs/ASAMALAR.md`. Örnek kitap gözlemleri ve ölçümleri: `docs/KITAP_NOTLARI.md`. Bu kurallar şartnameyle çelişirse **bu kurallar geçerlidir** (bilinçli mimari kararlar aşağıda).

---

## 1. Temel kararlar

- **Hedef format:** EPUB 2.0.1, XHTML 1.1. Gömülü font yok; CSS sade, birimler `em`/`%`. Kindle'a "Send to Kindle" ile gidecek.
- **Platform:** Windows 10/11, Python 3.12. Geliştirme ve test **Windows'ta yerel olarak** yapılır, WSL'de değil.
- **Teslim:** PyInstaller `--onedir` paketi. Tesseract, `tur` ve `osd` dil dosyaları paketin içinde; kullanıcı hiçbir şey kurmaz.
- **Kitap türü:** Roman. Öncelikler: italik, diyalog tireleri, bölüm başlıkları, sahne ayraçları, büyük ilk harf (drop cap), üstbilgi/sayfa numarası temizliği. Dipnot ve resim desteği basit düzeyde kalır.
- **OCR:** Tesseract 5, `tessdata_best` sürümünden `tur.traineddata`, `--oem 1`. Motor değiştirilebilir olmalıdır (bkz. 3.3).

## 2. Proje yapısı

```
EPUBProje/
  CLAUDE.md                  # .agents/rules/*.md dosyalarını @ ile içe aktarır
  .agents/
    rules/                   # Antigravity kural dosyaları (tek doğruluk kaynağı)
    skills/                  # İş akışları: incele, olc, asama-kapat
  docs/
    SARTNAME.md  ASAMALAR.md  KITAP_NOTLARI.md
  epub_uretici.py            # Şartnamedeki motor modülü: proje, metin akışı, bölüm tespiti, EPUB — epubarchiver paketinin dış cephesi ve CLI girişi
  EPUBArchiverApp.py         # Şartnamedeki arayüz modülü: uygulama giriş noktası
  epubarchiver/
    paths.py                 # Kaynak yolu (geliştirme / sys._MEIPASS), %LOCALAPPDATA%\EPUBArchiver altı
    log.py                   # Dönen dosya günlüğü
    pipeline.py              # Tek sayfa işleme hattı: metin katmanı → (yetersizse) render, deskew, ROI, OCR → postprocess
    models.py                # Veri modeli (dataclass'lar)
    turkish.py               # Türkçe dil yardımcıları
    image_processing.py      # Render, parlaklık/kontrast, deskew, ROI kırpma, disk önbelleği
    text_layer.py            # PDF metin katmanını okuma ve kalite kontrolü
    ocr/
      base.py                # OcrEngine soyut arayüzü
      tesseract_engine.py
      postprocess.py         # Karakter düzeltme, terim sözlüğü
    style_detector.py        # İtalik/kalın tespiti → StyleBox
    text_flow.py             # Üstbilgi temizliği, tireleme, paragraf birleştirme, bölüm tespiti
    project_store.py         # .epubproje.json okuma/yazma
    epub_builder.py          # XHTML, OPF, NCX, CSS, zip paketleme
    converter.py             # PDF → proje (paralel OCR, önbellek) → analiz → EPUB; CLI ve BulkWorker'ın ortak çekirdeği
    jobs.py                  # Arka plan işleri (Job, Event); sonuçlar pencerenin döngüsüne postalanır
    workflow.py              # Tarama → bölümler → stiller → inceleme sırası
    editor_session.py        # Metin düzenleme kuralları (penceresiz)
    settings.py              # Kalıcı ayarlar (HKCU, 0.6 ve öncesiyle aynı yer ve biçim)
    web/                     # Arayüz: loop.py, shell.py, book.py, ekran başına bir modül; static/ HTML/CSS/JS
  resources/
    terim_sozlugu.json
    tr_kelimeler.txt         # Tireleme ve metin katmanı kalite kontrolü için Türkçe kelime listesi (kelime<TAB>frekans)
    tessdata/                # tur + osd (tessdata_best), pakete girer
  tools/
    measure_accuracy.py      # OCR doğruluk ölçümü (CER/WER); referanslar samples/dogru/<kitap>_s<pdfsayfa>[L|R].txt
    build_wordlist.py        # tr_kelimeler.txt üretimi
  tests/
  samples/                   # Örnek PDF'ler ve doğru metinler — git'e girmez
  build/ dist/               # git'e girmez
```

Şartname "en az iki modül" der; büyük tek dosyalar yerine paket yapısı bilinçli bir karardır. İki ana dosya, şartnamedeki sorumlulukları paketten içe aktararak dışa sunar.

## 3. Mimari kurallar — Çekirdek

### 3.1 Veri modeli — en kritik karar
Metin **asla** düz string olarak saklanmaz. Hiyerarşi: `Project → Page → Line → Word`.

- `Word`: `id` (sayfa içinde kararlı, ör. `p0012-l004-w003`), `text`, `bbox` (sayfa piksel koordinatı, 300 DPI referans), `conf`, `style` (`normal|italic|bold|bold_italic`), `style_status` (`none|pending|approved|rejected`), `source` (`ocr|textlayer|manual`).
- `Line`: kelimeler, `bbox`, `height`, `para_start` (`auto|forced_on|forced_off`), `role` (`body|header|footer|page_number|chapter_title|scene_break|dropcap|ornament`). `ornament`: süs çizgisinin OCR çöpü; kelimeler silinmez, metne girmez.
- `Page`: `number` (projede sıralı), `pdf_index`, `half` (`full|left|right`), satırlar, `roi`, `deskew_angle`, `source_kind` (`scanned|digital|mixed`), `status` (`new|processed|reviewed`).
- **Çift sayfa taramalar** (yatay sayfa, en/boy ≥ 1.15) otomatik iki `Page`'e bölünür: bölme noktası ortadaki koyu cilt gölgesinden, yoksa iki metin bloğu arasındaki en geniş boş sütundan bulunur (`image_processing.detect_spread`). Sayfa genişliğinin %7'sinden geniş koyu bant cilt gölgesi değil siyah zemine basılmış sayfadır; bölme, koyu–açık geçişinin en keskin olduğu sütundur (Altın Oğul PDF 4: eskiden sağ sayfanın 500 px'i kesiliyordu). Her yarının koordinatları kendi görüntüsüne göredir.
- XHTML yalnızca en sonda token'lardan üretilir. Stil onayı, elle düzeltme ve birleştirme kelime kimlikleri üzerinden yapılır; karakter konumu (offset) asla saklanmaz.

### 3.2 Proje dosyası (`.epubproje.json`)
- Alanlar: `schema_version`, `pdf_path` (proje dosyasına göre göreli), `pdf_sha256`, `metadata` (başlık, yazar, dil=`tr`, uuid, kapak), `settings`, `pages`, `chapters`.
- **Atomik yazma:** geçici dosyaya yaz → `os.replace`. Her kayıttan önce bir `.bak` yedeği. Toplu taramada zamanlı kayıt (60 sn'de bir) ve iş sonunda/iptalde kayıt; sayfa başına kayıt yapılmaz (tam kitabın proje dosyası 27–61 MB). Arayüzde 2 dakikada bir otomatik kayıt.
- Açılışta PDF hash'i uyuşmazsa kullanıcıyı uyar. `schema_version` için göç fonksiyonu.

### 3.3 OCR motoru
- `OcrEngine.recognize(image, lang) -> list[Line]` ve tek başına bir işaretin okunması için `recognize_glyph(image, lang, single_char)` arayüzünün arkasında durur (Tesseract: psm 10 / psm 7). Tesseract'a özgü hiçbir şey bu arayüzün dışına sızmaz.
- Önce sayfanın metin katmanını dene (`text_layer.py`). Katman yoksa veya kalitesizse (geçerli Türkçe kelime oranı < %85) OCR'a düş.
- **Taranmış sayfanın üstündeki OCR katmanı kullanılmaz** (`source_kind=mixed`): sayfa her zaman kendi OCR'ımızla yeniden okunur ve `scanned` olarak kaydedilir. Gerçek dijital PDF'lerde (`digital`) metin katmanı kullanılmaya devam eder. Proje ayarı: `settings.ocr_scans_with_text_layer` (varsayılan `true`; `false` olursa %85 eşiğini geçen katman kullanılır). Gerekçe: örneklerde bu katmanlar bizim OCR'dan 5–10× kötü (bkz. `docs/KITAP_NOTLARI.md`).
- Güveni eşik değerin altındaki satırlar 1.5× ve 2.0× ölçekte yeniden okunur; ortalama güveni en yüksek sonuç seçilir.
- Tesseract yolu: geliştirmede `settings` / `TESSERACT_CMD` ortam değişkeni / `C:\Program Files\Tesseract-OCR`; pakette `sys._MEIPASS` altı.
- tessdata yolu: `resources/tessdata` (`tessdata_best` sürümünden `tur` ve `osd`), Tesseract'a `TESSDATA_PREFIX` ile verilir.
- Tesseract stdin/stdout + TSV (`-c tessedit_create_tsv=1`) ile çağrılır, `pytesseract` kullanılmaz. Varsayılan `--psm 4` (örneklerde psm 6'dan belirgin iyi: CER %0.19 / %0.43).
- Motor seçenekleri projede `settings.ocr_options` içinde opak sözlüktür (`{"psm": 4}`); dil kodu motor dışında ISO 639-1 (`tr`), `ocr/` içinde `tur`'a çevrilir. Motor `ocr.create_engine` ile kurulur.

### 3.4 Stil tespiti
Tesseract LSTM italik/kalın bilgisi **vermez**. Kurallar:
- Metin katmanı varsa: PyMuPDF span `flags` ve font adı (`Italic`, `Oblique`, `Bold`). Bunlara **yalnızca doğuştan dijital sayfada** güvenilir ve otomatik `approved` sayılır. Taramanın üstüne başka bir OCR'ın koyduğu katmanda (`mixed`) font bayrakları **yok sayılır** (kelimeler `normal` gelir); bu sayfalarda stil, aşağıdaki gibi görüntüden tespit edilir. `ocr_scans_with_text_layer=false` ile katman kullanılsa bile bu kural geçerlidir.
- Taranmış sayfada:
  - **Kalın:** kelime içi ortalama kontur kalınlığı (distance transform) sayfa medyanına oranla.
  - **İtalik:** kelime görüntüsü −20°…+5° arası eğilir, dikey izdüşümün keskinliğini en çok artıran eğim aranır. Eşik değer satır ortalamasına göre belirlenir.
  - Sonuçlar `pending` olarak `StyleReviewDialog` kuyruğuna girer.
- Komşu stilli kelimeler tek bir `StyleBox` altında gruplanır (tek kelimelik kutu yerine öbek halinde onay).

### 3.4b OCR sonrası görüntüden kurtarma (`pipeline.py`)
Satır OCR'ı iki şeyi kaçırıyor; ikisi de sayfa OCR'ından hemen sonra görüntüden onarılır:
- **Drop cap:** sol kenarda, yanında en az iki satır başlayan, 1.8–5 satır yüksekliğinde bileşen → tek başına okunur (`recognize_glyph`, psm 10) → `role=dropcap` satırı. Harfin yanındaki satırlar harf olmadan yeniden okunur (yoksa `K örlüğün` → `K “öğün`).
- **Bölüm numarası:** üst %45'te, ortalanmış, hiçbir kelimenin örtmediği büyük işaretler ve sayı olmayan kısa/büyük/ortalanmış satırlar (`öl`, `S4`, `)`) tek başına okunur (psm 7); sonuç sayıysa yazılır.
