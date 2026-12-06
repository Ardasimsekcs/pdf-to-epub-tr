# EPUBArchiver — Türkçe PDF → EPUB Dönüştürücü

Taranmış veya metin tabanlı Türkçe roman PDF'lerini yüksek doğrulukla EPUB 2.0.1'e dönüştüren PyQt6 masaüstü uygulaması. Son kullanıcı teknik olmayan bir roman okuru; Windows kullanıyor ve kitapları Kindle'da, telefonda ve PC'de okuyacak.

Orijinal şartname: `docs/SARTNAME.md`. Aşama komutları: `docs/ASAMALAR.md`. Bu dosya şartnameyle çelişirse **bu dosya geçerlidir** (bilinçli mimari kararlar aşağıda).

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
  CLAUDE.md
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
    ui/
      theme.py  main_window.py  page_view.py  style_review_dialog.py  workers.py  settings.py  terms_dialog.py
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

## 3. Mimari kurallar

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
- **Taranmış sayfanın üstündeki OCR katmanı kullanılmaz** (`source_kind=mixed`): sayfa her zaman kendi OCR'ımızla yeniden okunur ve `scanned` olarak kaydedilir. Gerçek dijital PDF'lerde (`digital`) metin katmanı kullanılmaya devam eder. Proje ayarı: `settings.ocr_scans_with_text_layer` (varsayılan `true`; `false` olursa %85 eşiğini geçen katman kullanılır). Gerekçe: örneklerde bu katmanlar bizim OCR'dan 5–10× kötü (Kitap notları).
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

### 3.5 Metin akışı (`text_flow.py`) — sıra önemlidir
`analyze()` satır rollerini ve `project.chapters`'ı kurar (projeye kaydedilir; `reviewed` sayfaların rollerine dokunmaz, tekrar çalıştırılabilir). `build_document()` kaydedilmeyen `Document → Section → Block → Run` belgesini üretir.
1. **Üstbilgi/altbilgi:** sayfaların üst ve alt %13'lük bölgesinde (örneklerde üstbilgi sayfanın %4–12'sinde) her bölgenin konumca en dıştaki iki kısa satırı (≤ 7 kelime, ≥ 3 harf) aday; rakamlar `#` yapılıp ≥ 3 sayfada tekrar eden (normalize edilmiş benzerlik ≥ 0.8) adaylar üstbilgi/altbilgi. Bulunan üstbilginin üstündeki (altbilginin altındaki) tarama lekeleri (`il!`, `kei |`) de kenar sayılır. Arap ve geçerli Roma rakamlı sayfa numaraları (büyük olmayan) → `page_number`. Hiçbiri metne girmez.
2. **Drop cap:** bölüm başında satır yüksekliğinin 2 katını aşan tek harf, ilk satırın başına eklenir.
2b. **Süs satırı (`ornament`):** harf/rakam içermeyen satır (çok büyük değilse: o yanlış okunmuş bölüm numarasıdır); ince (≤ 0.6× gövde) ve gerilmiş ortalanmış satır; ya da bölüm numarası ile başlık arasına sıkışmış, sözlükte olmayan kelimeli satır.
3. **Bölüm tespiti:** anahtar kelimeler (`BÖLÜM`, `KISIM`), sıra sayıları (`BİRİNCİ`…`YİRMİNCİ`, `1.`, Roma rakamları, tek başına `l`/`|` → 1), satır yüksekliği gövde medyanının ≥ 1.4 katı, üstte büyük boşluk, büyük harf, kısa ve ortalanmış satır. Satır skoru ≥ 3 ve ortalanmış → başlık satırı; aynı sayfada art arda gelen başlık satırları (ve hemen altlarındaki yalnız, ortalanmış alt başlık/epigraf) tek grup. Grup skoru ≥ 4 ve içinde numara, anahtar kelime ya da büyük satır varsa bölüm. `Chapter.title` = satırlar ` — ` ile (`3 — DEFNE`); `KISIM` grupları `level=1`, kısım varsa diğerleri `level=2`. **Numara onarımı:** numara − sıra farkı (ofset) doğru okunan bir dizide sabittir; yuvanın ofseti pencerede (±12 bölüm) azınlıktaysa ve bir ofset yuvanın *iki yanında da* çoğunluktaysa yuva o numarayı alır (`24, 29, 26` → `25`; `49, So, sıl, 92, Sİ, …, 99, 60` → `50…59`). Gerçek boşluk ya da 1'den yeniden başlama ofseti tek yanda değiştirir, korunur. Kitabın başında/sonunda okunamayan yuva (`0`, `ol`) komşusunun paylaştığı tek yanlı çoğunluğu alır. Her bölüm (numarasız da) sırada yer tutar; numara yerine anlamsız ilk kelime (`— İKARUS`) varsa onarılan numara oraya yazılır. Onarım kelime metnine yazılır (proje dosyasında kalır). **Gruplar:** aynı sayfada arada hiç ya da en çok iki kısa/çoğu sözlük dışı satır olan başlık parçaları tek başlıktır (`GİRİŞ` + `DARROW — Kan Kızıl`); kısım başlığından sonra her iki satır köprülenir. Başlık içindeki süs çizgisi çöpü `ornament` olur: tümü büyük harf, ≥ 3 kelime, yarısı nadir (sıklık < 100; FrequencyWords `LER`, `RR` gibi parçaları içerdiği için üyelik değil sıklık), ya da ≥ 12 karakterlik rakam-harf karışık parça; grubun son satırı (asıl başlık yeri, `HIC SUNT LEONES`) yalnız harf üçlemesi ya da 15+ harflik parça varsa çöptür. **Ön/arka madde:** ilk kısımdan (kısım yoksa ilk numaralı bölümden) önce, ardından 150'den az tam genişlikte satır gelen başlık ön maddedir (iç kapak, künye, Dramatis Personae, renk sözlüğü; gerçek numarasız bölümlerde ≥ 174); son numaralı bölümden sonra son PDF sayfasındaki başlıklar arka kapaktır; önceki başlığı tekrarlayan başlık üstbilgidir. Bunlar bölüm olmaz, metinleri akışta kalır. **Boşluk doldurma:** eşiğin bir altında kalan (skor 3), başlığa benzeyen aday, ilk gerçek başlıktan sonra ve numara dizisindeki boşluğu (ya da ilk numaradan önceki eksik bölümü) kapatıyorsa bölüm olur. **Dar sayfa:** sayfanın ölçtüğü metin bloğu kitabınkinin %60'ından darsa (yalnız epigrafı olan kısım sayfası) kitap kenar boşlukları kullanılır. Rapor (`--rapor`) ön madde, arka kapak ve boşluk doldurma kararlarını listeler. Kullanıcı her zaman elle düzeltebilir (Aşama 3).
4. **Sahne ayracı:** `* * *`, `***`, `⁂`, ortalanmış tek simge → `<p class="sahne">* * *</p>`. Gövde yüksekliğinin %35'inden küçük simge tarama lekesidir (`ornament`). Simgesiz sahne arası (iki gövde satırının aralığı satır adımının ≥ 1.7 katı) **boşluk olarak kalır**: sonraki paragraf `<p class="ara">`. Kullanıcı kararı (2026-12-04): kitapta basılı olmayan `* * *` EPUB'a eklenmez.
5. **Tireleme:** satır sonu `-` ile biten parça + sonraki satırın ilk parçası birleşik hâlde `tr_kelimeler.txt` içindeyse ya da birleşik hâli veya ikinci parça küçük harfle başlıyorsa birleştirilir (özel ad bölünmesi: `Alexan-` + `dar’ı` → `Alexandar’ı`). İki parçanın ikisi de büyük harfle başlıyorsa tire korunur (`Ankara-İstanbul`).
6. **Paragraf başı:** girinti, önceki satırın kısa kalması, `—` ile başlayan diyalog satırı (diyalog **her zaman** yeni paragraftır). Manuel `forced_on/off` her şeyin önüne geçer.
7. **Sayfalar arası birleştirme:** sayfanın son gövde satırı cümle sonu noktalamasıyla bitmiyorsa ve sonraki sayfanın ilk gövde satırı paragraf başı değilse birleştir. Cümle sonuyla biten ama kısa olmayan satırdan sonra girintisiz devam eden sayfa da birleşir (paragraf ortasında sayfa dönmüş); yeni paragraf için girinti, diyalog ya da kısa + cümle sonuyla biten önceki satır gerekir.
8. İlk bölümden önceki içerik (iç kapak, künye, ithaf, listeler, Dramatis Personae) **EPUB'a girmez**; `settings.include_front_matter=true` (arayüz: Kitap › Ön Maddeyi EPUB'a Ekle) ise `Başlangıç` bölümüne gider. Hiç bölüm bulunmayan kitapta tüm metin kalır. Kullanıcı kararı (2026-12-04): ön madde sayfaları akışa katılınca sayfa düzeni bozuluyordu (ithaf sonraki sayfayla aynı paragrafa yapışıyordu). Arka kapak `--sayfalar` ile dışarıda bırakılabilir.

### 3.5b CLI (`epub_uretici.py`)
`python epub_uretici.py kitap.pdf -o kitap.epub [--proje] [--sayfalar 15-432] [--baslik] [--yazar] [--kapak N|yok] [--is N] [--yeniden-tara] [--epubcheck] [--rapor]`. Proje dosyası EPUB'ın yanına yazılır ve önbellektir: tekrar çalıştırmada yalnız işlenmemiş sayfalar OCR'lanır (metin akışı ayarı saniyeler sürer). OCR iş parçacıklarıyla paraleldir (PyMuPDF erişimi kilitli, her PDF sayfası bir kez render edilir, `OMP_THREAD_LIMIT=1`). İşlenemeyen sayfa kitabı durdurmaz: EPUB o sayfa olmadan üretilir, sayfa uyarıyla listelenir ve sonraki çalıştırmada yeniden denenir. `--yeniden-tara` `reviewed` sayfalara dokunmaz ve sayfanın kayıtlı ROI'sini kullanır. PDF taşınmışsa (hash aynı) proje yolu güncellenir.

### 3.6 EPUB üretimi
- `mimetype` arşivde ilk dosya ve `ZIP_STORED`. Diğerleri `ZIP_DEFLATED`.
- Her bölüm ayrı XHTML dosyası (`bolum_001.xhtml`). XHTML 1.1 DOCTYPE, `xml:lang="tr"`, tüm metin `xml.sax.saxutils.escape` ile kaçışlanır.
- `content.opf`: `dc:identifier` = `urn:uuid:…`, `dc:language` = `tr`, `<meta name="cover">` (kapak varsa), spine sırası. `toc.ncx`: ardışık `playOrder`.
- Stil: `<i>`, `<b>`. Onaylanmayan stil düz metindir.
- CSS: `p { text-indent: 1.5em; margin: 0; }`, diyalog paragrafı da girintili, `.sahne { text-align:center; margin:1em 0; text-indent:0 }`, `.ara { margin-top:1.5em; text-indent:0 }`, bölüm başlığı `h2`. Sabit renk, arka plan rengi veya font ailesi yok (Kindle gece modu).
- Her test EPUB'ı **epubcheck** ile doğrulanır; hata sayısı 0 olmalı. Ayrıca **Kindle Previewer 3** ile Kindle dönüşümü denenir.
- Kindle uyumu: metin girişte `turkish.kindle_safe` ile temizlenir (yumuşak tire, sıfır genişlikli karakterler, bağ harfleri, ayrık birleşik işaretler). Kindle yazı tiplerinde olmayan `⁂` gibi simgeler modelde kalır, XHTML'e `* * *` olarak yazılır.

### 3.7 Arayüz
- `Fusion` stili + koyu palet (`theme.py`). `QSettings` ile son PDF, son sayfa, pencere düzeni ve Tesseract yolu saklanır.
- Sayfa görünümü: `QGraphicsView`. Sürükleme → ROI. **Ctrl+Tık** bir satıra → `para_start` döngüsü (`auto → forced_on → forced_off`). Satır rolleri ve düşük güvenli kelimeler renkle gösterilir.
- **İş parçacıkları:** tüm ağır işler `QThread` + worker nesnesinde. Worker arayüze **asla** doğrudan dokunmaz, yalnızca sinyal yayar. İptal bayrağı her sayfa arasında kontrol edilir. Hata worker içinde yakalanıp sinyalle iletilir. İş parçacığından gelen sinyal **lambda'ya bağlanmaz**: GUI iş parçacığında yaşayan bir QObject'in `@pyqtSlot`'una `QueuedConnection` ile bağlanır (lambda bağlantısı sayfa yükleyicide ara sıra access violation'a yol açıyordu, 2026-12-04). Donma/çökme izi: `HangWatchdog` arayüz 8 sn yanıt vermezse tüm iş parçacıklarının yığınını `app.log`'a, `faulthandler` yerel çökmeleri `logs/crash.log`'a yazar.
- Görüntüler bellekte tutulmaz; `%LOCALAPPDATA%\EPUBArchiver\cache\<pdf_sha256>\` altında PNG olarak önbelleğe alınır.
- **Terim sözlüğü** (Kitap › Terim Sözlüğü…, ya da sayfada kelimeye sağ tık › “Sözlüğe Ekle”): doğru yazım + yanlış okunuşlar tablosu, “benzer okunuşları da düzelt” seçeneği. Kullanıcının sözlüğü `%LOCALAPPDATA%\EPUBArchiver\terim_sozlugu.json` (yoksa paketteki `resources/terim_sozlugu.json` kullanılır ve ilk kayıtta kopyalanır; program güncellemesi kullanıcının eklemelerini silmez). Kaydedince `converter.reapply_corrections` OCR'sız tüm taranmış sayfalara uygulanır (elle yazılmış kelime içeren sayfaya dokunmaz; satır kimlikleri, roller, paragraf işaretleri korunur). CLI de aynı etkin sözlüğü kullanır.
- `StyleReviewDialog`: sol panelde 2× büyütülmüş kırpıntı (kutunun çevresinde biraz pay ile), sağ panelde metin, stil türü, bağlam cümlesi ve Onayla / Reddet / Atla / Tümünü Onayla düğmeleri. Klavye kısayolları: `Enter` onayla, `Del` reddet, `Space` atla.

## 4. Türkçe kuralları (kesin)

- `str.upper()`, `str.lower()`, `str.casefold()`, `str.title()` Türkçe metinde **kullanılmaz**. `turkish.tr_upper`, `tr_lower`, `tr_casefold` kullanılır (i↔İ, ı↔I).
- Tüm metin girişte `unicodedata.normalize("NFC", …)` ile normalize edilir. PDF metin katmanlarında "i̇" (i + birleşik nokta) ve ayrık şapkalı harfler sık görülür.
- OCR karışıklıkları `ocr/postprocess.py` içinde, **kelime listesi doğrulamasıyla** düzeltilir: `ı/i`, `ş/s`, `ğ/g`, `ç/c`, `ö/o`, `ü/u`, `rn/m`, `0/O`, `1/l/I`. Düzeltme yalnızca düzeltilmiş kelime listede varken ve orijinali listede yokken uygulanır; birden çok aday varsa en sık geçen seçilir. (Denenip geri alındı: "20× daha sık aday orijinalin yerine geçer" kuralı gerçek metinde `ölür→olur`, `peş→pes`, `kor→kör` gibi doğru kelimeleri bozdu. Bedeli: listede kirli biçimi bulunan `simdi`, `kizil` gibi okumalar düzelmez.) Roma rakamlarına dokunulmaz; `I`/`l` ile başlayan kelimenin ilk harfi yalnızca aday çok yaygınsa (frekans ≥ 20.000) değişir (`Isparta`, `Ian` korunur, `Için → İçin` düzelir).
- `tr_kelimeler.txt` biçimi: satır başına `kelime<TAB>frekans`, `tr_casefold` edilmiş. Kaynak: hermitdave/FrequencyWords 2018 `tr_full.txt` (CC-BY-SA 4.0), frekans ≥ 2; `tools/build_wordlist.py` ile üretilir, atıf `resources/tr_kelimeler.KAYNAK.md`.
- Kesme işareti: `' ` ´ ’` → `’` (U+2019). Tırnaklar: `" „ ''` → `“ ”`, açılış ve kapanış konuma göre belirlenir.
- Diyalog: satır başındaki `-`, `–`, `--` → `— ` (U+2014 + boşluk).
- `terim_sozlugu.json` biçimi: `{"surum": 1, "otomatik_benzer": true, "terimler": [{"dogru": "Roque", "yanlis": ["Rogue"]}]}` (eski düz `{"yanlis": "dogru"}` de okunur, benzer yazım kapalı). Açık yanlış yazımlar her zaman, ekli hâlleriyle de (`Rogue’un`, `Roguenun`) uygulanır; büyük/küçük harf `tr_*` ile korunur. `otomatik_benzer`: büyük harfle başlayan kelime bir doğru terimden yalnız OCR benzerleriyle (q/g/o/0/c, c/s/e, m/n, n/u, i/l/1, ü/ii) ayrılıyorsa düzeltilir (≤ 4 harfte 1, uzunlarda 2 fark; kalan yalnız ad çekim eki olabilir, `-lı/-sız` gibi türetme eki olamaz). Cümle başında sözlükteki gerçek kelimeye ya da 2 farklı okumaya dokunulmaz (`Sakal` ≠ `Çakal`). Ayrık ek birleştirilir (`Rogue a.` → `Roque’a.`). Tam kitaplarda ~730 düzeltme (`Rogue/Ouinn/Çuinn/Cuinn`), yanlış düzeltme görülmedi.
- Ad sonrası kesme onarımı: `Cassius*a`, `Hükümdar”ın`, `Bellona? yı` → `’`; açık bir tırnak varken `”` korunur (`“Maske”yi`), soru/bağlaç kelimeleri (`Neden? de`) ad sayılmaz.
- İngilizce modelle yeniden okuma (yabancı `q`, tırnak türü) **alınmadı**: `eng` modeli pakete ~15 MB ekler ve motor arayüzüne ikinci dil sokar; örneklerdeki `q` hatalarının hepsi tekrar eden adlarda, sözlük + benzer yazımla çözülüyor. Tırnak hataları örneklerde nadir (OCR CER'de görünmüyor).

## 5. Windows tuzakları

- **Her** dosya açılışında `encoding="utf-8"` açıkça yazılır. Windows'un varsayılanı cp1254'tür; yazılmazsa Türkçe karakterler bozulur.
- Yollar her yerde `pathlib.Path`. Türkçe karakterli ve boşluklu yollarla (`C:\Users\Şükrü\Masaüstü\kitap.pdf`) test edilir. `cv2.imread`/`imwrite` Unicode yollarda bozulur; `cv2.imdecode(np.fromfile(...))` / `cv2.imencode(...).tofile(...)` kullanılır.
- Tesseract alt süreci `CREATE_NO_WINDOW` ile çalıştırılır; pakette her sayfada konsol penceresi açılmaz.
- PyInstaller: `--onedir --windowed`. `--onefile` kullanılmaz (yavaş açılış ve antivirüs yanlış alarmları).

## 6. Kodlama standartları

- Nesne yönelimli, `dataclass` ve tip ipuçları. Her modülün tek bir sorumluluğu olur.
- Gereksiz satır içi yorum yok. Docstring yalnızca bariz olmayan algoritmalarda.
- Placeholder, `pass` ile boş bırakılmış fonksiyon veya `TODO` ile teslim yok. Her aşama çalışır durumda biter.
- `logging`: `%LOCALAPPDATA%\EPUBArchiver\logs\app.log` (dönen dosya, 5×1 MB). Beklenmeyen istisnalar kullanıcıya anlaşılır bir mesajla gösterilir ve loga tam traceback yazılır.
- Testler `pytest` ile. Algoritmik modüller (`turkish`, `text_flow`, `epub_builder`, `project_store`) için birim testleri zorunlu.
- Bağımlılıklar `requirements.txt` içinde sürüm sabitlenmiş olarak tutulur.

## 7. Çalışma kuralları

- Her aşamaya **plan moduyla** başla, planı kullanıcıya onaylat, sonra kod yaz.
- Aşama bitişi: testler yeşil → `kod-inceleyici` agent'ı → bulguları düzelt → `test-olcum` agent'ı → git commit → bu dosyadaki **Durum** bölümünü güncelle.
- Örnek kitaplardan öğrenilen kalıcı bilgiler (sık karışan kelimeler, üstbilgi düzenleri, ölçülen doğruluk) **Kitap notları** bölümüne eklenir.
- Mimari kararı değiştirmeden önce kullanıcıya sor ve kararı bu dosyaya işle.

## 8. Aşamalar ve bitiş ölçütleri

1. **Motor çekirdeği:** models, turkish, image_processing, text_layer, ocr, project_store, `tools/measure_accuracy.py`. *Bitiş:* örnek sayfalarda CER ölçülüp raporlandı, proje dosyası kaydet/yükle testi geçiyor.
2. **Metin akışı + EPUB:** text_flow, epub_builder, `epub_uretici.py` CLI (`python epub_uretici.py kitap.pdf -o kitap.epub`). *Bitiş:* örnek kitaptan epubcheck'ten 0 hatayla geçen EPUB çıktı.
3. **Arayüz:** tema, ana pencere, sayfa görünümü, ROI, Ctrl+Tık, BulkWorker, ayarlar. *Bitiş:* arayüzden bir kitap baştan sona EPUB'a dönüştürüldü, arayüz donmuyor.
4. **Stil sistemi:** style_detector, global tarama, StyleReviewDialog, XHTML entegrasyonu. *Bitiş:* örnek kitapta italik tespitinin isabet ve kapsama oranı raporlandı, onaylananlar EPUB'da `<i>`/`<b>` olarak görünüyor.
5. **Cila + paket:** şüpheli kelimeler arasında gezinme, bul/değiştir, geri al/yinele, PyInstaller paketi. *Bitiş:* Python kurulu olmayan temiz bir Windows'ta `.exe` çalışıyor.

## Durum

- Aşama 1 — motor çekirdeği **tamam** (2026-12-04). models, turkish, image_processing (çift sayfa bölme dahil), text_layer, ocr (Tesseract, postprocess), project_store, pipeline, `tools/measure_accuracy.py`. 141 test yeşil. Örneklerde OCR CER %0.19 / WER %1.06 (10 referans sayfa).
- Aşama 2 — metin akışı + EPUB **tamam** (2026-12-04). text_flow (analiz + akış), epub_builder, converter, `epub_uretici.py` CLI; pipeline'da drop cap ve bölüm numarası kurtarma (§3.4b). 187 test yeşil. 5 kitabın tamamı (3107 sayfa) EPUB'a dönüştürüldü, epubcheck 0 hata / 0 uyarı. 15 referans sayfada akış CER %0.25. Tüm kitaplarda gövdeye giren üstbilgi 121'den 5'e indi (kalan: ağır bozuk OCR, sayfa ortasına düşen 2 üstbilgi, ön/arka kapak metni). OCR CER 15 sayfada %0.32 / WER %1.25 (gerileme yok).
- Sıradaki: Aşama 3 — arayüz. Kindle denemesi (Send to Kindle / Kindle Previewer 3) kullanıcıda.
- Örnek PDF'ler: `samples/` (5 kitap), referanslar `samples/dogru/` — kullanıcı kontrolü bekliyor.

## Kitap notları

Örnekler: *Kızıl Yükseliş* serisi 1–5 (Pierce Brown, Türkçe baskı), `samples/`. Referans: her kitaptan 2 gövde sayfası + bold ölçümü için 1 sayfa (çoğu bölüm başı; 15 sayfa, `<i>`/`<b>` işaretli), `samples/dogru/` (seçim nedenleri ve şüpheli yerler `samples/dogru/NOTLAR.md`).

**Ortak düzen (5 kitap):**
- Üstbilgi ilk satırda, ince dikey çizgiyle ayrılmış: çift sayfa `<no> | KİTAP ADI`, tek sayfa `PIERCE BROWN | <no>`. Altbilgi yok.
- Diyalog yalnız `“ ”` ile; `—` diyalog tiresi kullanılmıyor. İtalik sık (telsiz konuşmaları, gemi adları, vurgular, yabancı sözcükler: `dominus`).
- Sahne arası: ayraç simgesi yok, yalnızca boş satır (Kızıl Yükseliş s.122).
- **Bold:** 1–3. kitapta üstbilgi ve bölüm numarası/başlığı bold; 4–5. kitapta üstbilgi düz, 5. kitapta bölüm başlığı büyük ama düz. Gövdede bold nadir (Demir Altın s.470 anons satırı). Karanlık Çağ katmanı düz üstbilgiye `Garamond-Bold` diyor (§3.4 kararını destekler).
- **Bölüm başı:** numara + süs çizgisi (`||||||`) + başlık + drop cap. OCR (2026-12-04): süs çizgisi çöp metin olarak okunuyor (`DOO`, `BERTOCC…`), drop cap kayboluyor (`artiye`, `iğerleriyle`) veya bölünüyor (`K örlüğün`), `1` → `l`; Karanlık Çağ'da `1` hiç okunmuyor. Aşama 2'de çözüldü: süs satırı → `ornament`, drop cap görüntüden okunup birleşiyor, numara psm 7 ile yeniden okunup dizi onarımıyla düzeltiliyor.
- Birleşik özel adlar boşluksuz basılı (`adiRenk`, `FırlatmaTüpü`, `ÇekimKaldıracı`, `BaşVali`).

**Kitap bazında (2026-12-04 ölçümü, psm 4, 300 DPI, OCR + postprocess):**

| Kitap | Tarama | Metin katmanı | OCR CER / WER | Katman CER / WER |
|---|---|---|---|---|
| 1 Kızıl Yükseliş | 150 DPI 8-bit gri | PDF-XChange OCR | %0.27 / %1.79 | %1.89 / %9.40 |
| 2 Altın Oğul | 200 DPI 1-bit, **yatay çift sayfa**, koyu cilt gölgesi | yok | %0.31 / %1.42 | — |
| 3 Sabah Yıldızı | 150 DPI 8-bit gri | ABBYY FineReader 11 | %0.08 / %0.20 | %0.79 / %5.29 |
| 4 Demir Altın | 300 DPI 1-bit | PSPDFKit | %0.03 / %0.21 | %1.27 / %8.37 |
| 5 Karanlık Çağ | 300 DPI 1-bit | PSPDFKit | %0.26 / %1.78 | %1.94 / %11.56 |

- Toplam (10 sayfa): OCR %0.19 CER / %1.06 WER; postprocess'siz %0.54 / %3.55 (kazancın çoğu `'` → `’`).
- 15 sayfa (bölüm başları dahil): OCR %0.35 / %1.22. Artışın kaynağı bölüm başı sayfaları (Altın Oğul s.62R %2.58: süs çizgisi + drop cap).
- Metin katmanlarının hataları: harf aralıklı üstbilgi (`I D E M Î R`), satır sonunda yumuşak tire (U+00AD), `BROYVN`/`BROVVN`, `Darroıv`, `Altmlar`, `Hükümdar’m`, eksik boşluklar. Geçerli kelime oranı yine de %95–99 → %85 eşiği bu katmanları "kullanılabilir" sayıyor.
- Tesseract'ın kalan hataları: büyük harfli `I` → `İ` (`PIERCE` → `PİERCE`, terim sözlüğüyle düzeltiliyor), `.` → `,`, kaybolan kesme (`Tepesi’nde` → `Tepesinde`), satır içi boşluksuz `…`. Altın Oğul'da cilt gölgesi kenarında başıboş `|`, `:` ve `;` (psm 6'da çok daha fazla).
- Kızıl Yükseliş s.122 bombeli tarama: sağ kenar satırları küçülüp kayıyor; CER %0.53 ile en zor sayfa.

**Bölüm tespiti (2026-12-04, tam kitaplar, CLI `--rapor`, ön/arka madde ve boşluk doldurma sonrası):**

| Kitap | Sayfa | Bölüm (numara dizisi) | Kısım | Kalan sorun | Sahne arası |
|---|---|---|---|---|---|
| 1 Kızıl Yükseliş | 432 | 44 (1–44) | 4/4 | — | 95 |
| 2 Altın Oğul | 490 (çift sayfa) | 51 (1 `SAVAŞ LORDLARI` ve 2 `ÇATIŞMA` numarasız, 3–51) | 2 + `KIRILMA` | 2. kısmın `KISIM` satırı çöp okunuyor (yalnız adı `KIRILMA` kalıyor); 3. kısım bulunmuyor | 96 |
| 3 Sabah Yıldızı | 555 | 65 (1–65) | 4/4 | 1. ve 2. kısmın alt başlığı çöp okunuyor (`GEİER LER…`, `HEHE EAH A HM`) | 105 |
| 4 Demir Altın | 670 | 65 (1 numarasız, 2–65) + `TEŞEKKÜRLER` | 3 | — | 106 |
| 5 Karanlık Çağ | 960 | 92 (1–92) + `GİRİŞ` + `TEŞEKKÜRLER` | 4 (`III.` → `111.` okunuyor) | — | 249 |

- Numara okuma en zayıf nokta: 5↔9 (`52`→`92` art arda), 3→2, `36`→`326`, `So`, `sıl`, `Öte`, `C`, `—`; ofset onarımı ham okumadan dizileri boşluksuz kuruyor.
- Ön madde (ilk ~20 sayfa: iç kapak, künye, Dramatis Personae, renk sözlüğü, harita adları) ve arka kapak artık bölüm sayılmıyor; metinleri `Başlangıç` / son bölümde kalıyor (`--sayfalar` ile tamamen dışarıda bırakılabilir).
- Akış kontrolü (15 referans sayfa, tek sayfa akışı): CER %0.25; kalan farklar `…` yerine `...` (OCR), sayfa sınırında yarım kalan tireli kelime, OCR harf hataları.
