Python, PyQt6, PyMuPDF (fitz), OpenCV ve Tesseract OCR kullanarak taranmış veya metin tabanlı PDF dosyalarını yüksek doğrulukla EPUB 2.0.1 formatına dönüştüren, gelişmiş bir masaüstü uygulaması geliştirmeni istiyorum.

Uygulama mimarisi, modüller ve özellikler aşağıdaki gereksinimlere birebir uymalıdır:

### 1. Proje Mimarisi
Uygulama en az iki ana modülden oluşmalıdır:
- `epub_uretici.py`: Proje durumu yönetimi, metin/paragraf birleştirme, bölüm tespiti ve EPUB paketleme motoru.
- `EPUBArchiverApp.py`: PyQt6 tabanlı ana arayüz, görüntü işleme, OCR motoru, toplu işlem işçileri ve stil doğrulama penceresi.

### 2. EPUB Üretim ve Proje Yönetimi (`epub_uretici.py`)
- **Proje Dosyası (`.epubproje.json`):** Her sayfanın işlenmiş metnini, geometrik özetini, onaylanmış stil bilgilerini ve kitap meta verilerini JSON formatında kaydetmeli ve kaldığı yerden yükleyebilmelidir.
- **Otomatik Bölüm ve Başlık Tespiti:** OCR satırları üzerinde anahtar kelimeler, sıra sayıları ve geometrik kriterlere (yazı boyutu, konum, boşluk) göre bölüm başlıklarını otomatik tanımalı ve işaretlemelidir.
- **Akıllı Paragraf Birleştirme:** Sayfalar arasında bölünen paragrafları, satır sonu tirelemelerini ve cümle akışını analiz ederek sonraki sayfayla kesintisiz birleştirmelidir.
- **EPUB 2.0.1 Paketleme:** XHTML 1.1 standartlarına uygun içerik dosyaları, `toc.ncx`, `content.opf` ve temel CSS stil şablonlarını oluşturarak geçerli bir `.epub` arşivi üretmelidir.

### 3. Ana Arayüz, Görüntü İşleme ve OCR (`EPUBArchiverApp.py`)
- **Arayüz ve Tema:** PyQt6 üzerinde `Fusion` stili ve özel koyu renk paleti (dark mode) kullanılmalıdır. Son açılan PDF dosyası ve kalınan sayfa oturumlar arasında hatırlanmalıdır.
- **Görüntü İşleme ve Eğiklik Düzeltme:** PyMuPDF ile PDF sayfaları yüksek çözünürlükte render edilmeli; OpenCV ile parlaklık/kontrast optimizasyonu ve yatay izdüşüm (horizontal projection) yöntemiyle otomatik eğiklik düzeltme (deskew) yapılmalıdır.
- **Gelişmiş OCR ve Satır Bölütleme:** Tesseract OCR entegrasyonu ile satırlar hassas biçimde bölütlenmeli, düşük güven skorlu (zayıf) satırlar farklı ölçeklerde yeniden okunmalı, yabancı karakter ve tırnak işareti hataları otomatik düzeltilmelidir.
- **Terim Sözlüğü (`terim_sozlugu.json`):** Özel adların ve sık yanlış okunan kelimelerin otomatik düzeltilmesi için harici bir JSON sözlük desteği bulunmalıdır.
- **İnteraktif Düzenleme:** Kullanıcı, sayfa üzerinde sabit okuma alanı (crop/ROI) tanımlayabilmeli ve fare kısayollarıyla (örneğin Ctrl+Tık veya sürükleme) paragraf başlarını manuel olarak ekleyip kaldırabilmelidir.
- **Toplu İşlem (`BulkWorker`):** Çoklu sayfalar `QThread` tabanlı arka plan iş parçacığı ile arayüzü dondurmadan taranıp projeye aktarılabilmelidir.

### 4. İtalik ve Kalın (Bold) Stil Doğrulama Sistemi (`StyleReviewDialog`)
- **Toplu Stil Taraması (`Global Style Scan`):** Tüm sayfalar tarandıktan sonra kitap genelinde `detect_styles()` ile tespit edilen tüm italik ve kalın metin blokları (`StyleBox`), sayfa numarası, koordinat ve PDF görsel kırpıntısı ile bir onay kuyruğuna alınmalıdır.
- **Doğrulama Penceresi Arayüzü:** Ayrı bir `QDialog` penceresi açılmalıdır:
  - **Sol Panel:** İlgili kelimenin/satırın orijinal PDF üzerindeki yüksek çözünürlüklü görsel kırpıntısı (crop) gösterilmelidir.
  - **Sağ Panel:** Algılanan metin parçası, tespit edilen stil türü (İtalik / Kalın), bağlam cümlesi ve kullanıcı aksiyon butonları (**Onayla**, **Reddet**, **Atla**, **Tümünü Onayla**) bulunmalıdır.
- **XHTML Entegrasyonu:** Kullanıcı "Onayla" dediğinde ilgili metin parçası proje verisinde ve nihai XHTML çıktısında otomatik olarak `<i>...</i>` veya `<b>...</b>` etiketleriyle sarmalanmalıdır. Reddedilenler düz metin olarak bırakılmalıdır.

### 5. Kodlama Standartları
- Kodlar temiz, modüler ve nesne yönelimli (OOP) olmalıdır.
- Gereksiz satır içi yorumlar (inline comments) kullanılmamalıdır.
- Eksik veya placeholder (yer tutucu) fonksiyon bırakılmadan, doğrudan çalıştırılabilir eksiksiz kod üretilmelidir.