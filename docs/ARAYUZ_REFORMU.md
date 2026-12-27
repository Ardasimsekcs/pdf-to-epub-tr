# Arayüz Reformu (hedef 0.7.0)

**Claude Code için başlangıç komutu:** "docs/ARAYUZ_REFORMU.md'yi oku, ilk tamamlanmamış aşamadan devam et."

**Nerede kaldık (2026-12-27):** Aşama 11 bitti; 0.7.0 ön sürüm olarak yayında, PyQt6 arayüzü kaldırıldı, 466 test yeşil. Sıradaki: aşama 12, beta kullanıcısı bir kitabı dönüştürünce 0.7.0'ı herkese açmak. (Bu satır her aşama sonunda güncellenir.)

## 0. Asıl amaç: sadelik
Kullanıcı kararı (2026-12-26). Programı kullanan kişi şimdiki arayüzün karmaşıklığından bıktı; reform bunun için yapılıyor. Başka bir kuralla çelişirse bu bölüm geçerlidir.
- **Her ekranda tek ana iş** vardır ve ilk bakışta bellidir; tek ana (dolu renkli) düğme olur.
- **Az kullanılanlar** panelde ya da menüde durur, ekranda yer kaplamaz.
- **Makette olmayan düğme eklenmeden önce kullanıcıya sorulur.** Bölüm 4'teki "maket yok" satırları ve 4.2'deki öneriler de buna dahildir.
- Özellik kaybolmaz, ama her özellik görünür bir düğme olmak zorunda değildir.

## 1. Çalışma kuralları
- Önce `CLAUDE.md` ve `.agents/rules/` okunur.
- Aynı anda tek aşama. Aşamanın planı bu belgeye kısaca yazılır.
- **Aşamalar onay beklemeden sırayla ilerler** (kullanıcı kararı, 2026-12-26). Sınırları:
  - Yalnız `arayuz-reformu` dalında çalışılır, her parçada commit atılır. `main`'e dokunulmaz; push ve yayın yapılmaz.
  - Kullanıcının gerçek ayarlarına, düzeltme dosyasına ve kitap projelerine yazılmaz; denemeler kopyalarla yapılır.
  - Onaylı bir kararı değiştirmek ya da maketlerde olmayan bir şey eklemek gerekirse sorulur.
  - Testler geçmiyorsa ve iki denemede düzelmiyorsa durulur.
  - **Aşama 5, 6 ve 7'nin sonunda durulur**, kullanıcının elle deneyecekleri listelenir.
- Aşama sonu: testler → commit → bu dosyada `[x]` ve en üstteki "Nerede kaldık" satırı.
- Alt agent / swarm kullanma.
- **Yalnız arayüz değişir.** OCR, metin akışı, EPUB üretimi ve proje dosyası biçimi aynı kalır.
- "Öneri" yazan hiçbir şey onaylanmadan uygulanmaz.

## 2. Kararlar

**Onaylanmış**
- Başlangıç ekranı "A2" düzeni, diğer ekranlar "A1" düzeni.
- Üç renk: Gece mavisi, Mürdüm, Grafit ve turkuaz; her biri açık + koyu; `Ayarlar › Görünüm`'den seçilir.

**Onaylandı (2026-12-26, kullanıcı: "belgeye göre yap")**

| # | Konu | Karar |
|---|---|---|
| K1 | Teknoloji | Web arayüz (`pywebview` + WebView2). Arayüz baştan yazılır, bir kez yeni kurulum paketi gerekir. PyQt6 geçiş bitince (aşama 11) programdan ve paketten tamamen kalkar. Aşama 2 kabulü geçmezse K1'e dönülür |
| K2 | Basit / Gelişmiş mod | Tek arayüz; sayfa listesi ve gelişmiş araçlar açılıp kapanan panel |
| K3 | Kontroller | Bölüm 5'teki tablo |
| K4 | Klasik stil inceleme penceresi | Yeni arayüze taşınmaz |
| K5 | CSS/TS derleme aracı | Yok; düz HTML/CSS/JS |

## 3. Tasarım
- Maketler: `docs/maketler/index.html` (Gece mavisi, açık ve koyu). Diğer renkler yalnız aşağıdaki değerlerle değişir.
- Maketler yerleşimi gösterir, kodu kopyalanmaz. Metin ve sayılar örnektir; gösterilen her özellik programda var mı diye kontrol edilir
  (ör. "7 dakika kaldı", "programı kapatabilirsin, kaldığı yerden devam eder").
- Ortak bileşenler bir kez yazılır: üst başlık + adımlar, ana/ikincil düğme, kart, giriş alanı, onay çubuğu, pencere (dialog), bildirim şeridi, ilerleme.
- Renkler CSS değişkeni (veya QSS şablonu) olarak tek yerde; ekranlarda elle renk kodu yazılmaz.
- Yazı tipleri: Literata (başlık, kitap metni), Nunito Sans (arayüz). İkisi de pakete gömülür, internetten çekilmez.
- Animasyon: yalnız iş görenler (ilerleme, sıradaki işe kaydırma, bırakma alanı, "tamam" işareti), 150–250 ms; Windows'ta animasyon kapalıysa kapalı. En sona bırakılır.

| Rol (açık / koyu) | Gece mavisi | Mürdüm | Grafit ve turkuaz |
|---|---|---|---|
| Zemin | `#eaedf4` / `#111620` | `#f1ebf1` / `#1c131c` | `#ebedee` / `#141618` |
| Kart / giriş alanı | `#fafafc` / `#1e2537` | `#fcfafc` / `#302030` | `#fafbfb` / `#222629` |
| Kenarlık | `#cad2e3` / `#29344c` | `#ddcddd` / `#432d43` | `#ced2d5` / `#2f3539` |
| Metin | `#1f273a` / `#e0e4ee` | `#332233` / `#ebe1eb` | `#24282b` / `#e2e4e6` |
| Soluk metin | `#4c5f8d` / `#9aa8c9` | `#7b527b` / `#be9ebe` | `#576168` / `#a0a9b0` |
| Vurgu | `#1e519e` / `#87aee8` | `#8d2c70` / `#dd95c8` | `#0e5c64` / `#1dbdce` |
| Vurgu üstü yazı | `#ffffff` / `#141a26` | `#ffffff` / `#211621` | `#ffffff` / `#171a1c` |
| İşaretli metin zemini | `#f4e0b1` / `#5d450d` | `#f5dfb9` / `#62430e` | `#f2e2a2` / `#56480c` |
| Başlangıç kitap bandı | `#354363` | `#5b375b` | `#3b454c` |

## 4. Hiçbir özellik kaybolmasın: eski → yeni yer

"Maket yok" olanlar aynı bileşenlerle tasarlanır; aşama planında gösterilip onaylanır.
Aşama 1'de bu tablo koddan yeniden taranıp eksikler eklenir.

| Şimdi | Yeni yer | Maket |
|---|---|---|
| PDF Aç, Proje Aç, Son Açılanlar, sürükle-bırak (PDF / proje) | Başlangıç | 02 |
| Hızlı Başlangıç penceresi, anonim rapor izni | Karşılama | 01 |
| Tarama, durdurma, kaldığı yerden devam, ilerleme / İptal (`Esc`) | Tarama | 03 |
| Seçili sayfaları tara / yeniden tara, taranmamış sayfa uyarısı | Sayfa listesi paneli (K2) | yok |
| Stil taraması, stil onayı, Bekleyen / Otomatik Onaylı, Tümünü Onayla | Kontrol et | 04 |
| Metin düzenleme, paragraf böl/birleştir, B / I, Bölüm Başlığı Yap, Geri Al / Yinele | Kontrol et | 04 |
| Sahne geçişi ekle / kaldır | Kontrol et | 04 |
| Sahne geçişi gösterimi (kitap başına + varsayılan) | Aktar ve Ayarlar | 09, 12 |
| Sonraki / önceki şüpheli kelime | Kontrol et, bekleyen iş sırası | 04 |
| "Sözlüğe Ekle" önerisi (tüm kitaplar kutusu) | Kontrol et, bildirim şeridi | yok |
| Bölüm ekle / ad / kısım-bölüm / sil, sağ tık menüsü, yeniden bul (`F5`), eksik bölüm uyarısı | Bölümler | 05 |
| Okuma alanı seç / tüm sayfalara uygula / kaldır, paragraf başı, Gözden Geçirildi | Sayfa düzeni | 06 |
| Terim sözlüğü (bu kitap / tüm kitaplar, benzer okunuş), Karakter Adları | Sözlük | 07 |
| Bul / Değiştir | Bul | 08 |
| Kitap bilgileri, Kapak, Ön maddeyi ekle, kayıt yeri, EPUB oluştur, Klasörü Aç, Kindle yardımı | Aktar | 09 (kapak seçimi ve ön madde yok) |
| Bekleyen stil / stil taraması yapılmadı uyarıları | Aktar | 10 (yalnız ilki) |
| EPUB Şablonu (bölüm XHTML, kısım XHTML, CSS, hazır şablonlar, içe/dışa aktar) | Şablon | 11 (sekmeler eksik) |
| Tercihler: Tesseract yolu, eşzamanlı sayfa, güven eşiği, otomatik stil taraması/onayı, güncelleme, rapor izni | Ayarlar | 12 (iki stil kutusu eksik) |
| Hata Bildir, önceki çökme sorusu | Hata bildir | 13 |
| Güncelleme bildirimi, elle paket yükleme (SHA-256), tam kurulum gerekli uyarısı | Güncelleme | 14 (elle yükleme yok) |
| Kullanım İpuçları (`F1`) | Kısayollar | 15 |
| Kullanım Kılavuzu, Günlük Klasörünü Aç, Eğitim Verisi Dışa Aktar (iptal edilebilir) | Yardım menüsü | yok |
| Kaydet, Farklı Kaydet, otomatik kayıt, kapanışta kayıt, bozuk proje dosyası uyarısı | Genel | yok |
| Yanıt vermeme izleyicisi (`watchdog`) ve `crash.log` | Genel | yok |

### 4.1 Koddan eklenen satırlar (aşama 1 taraması, 2026-12-26)

| Şimdi | Yeni yer | Maket |
|---|---|---|
| PDF açılınca otomatik tarama → bölüm analizi → stil taraması zinciri | Tarama | 03 |
| Tek sayfada kelime düzenleme (çift tık, sağ tık) ve kelimeyi "Sözlüğe Ekle…" (sağ tık) | Sayfa düzeni | yok |
| Satır rolü ve düşük güvenli kelime renkleri, üzerine gelince kelime / güven / rol bilgisi | Sayfa düzeni | 06 (kısmen) |
| Şüpheli kelimede "olası ilk harf" ipucu | Kontrol et | yok |
| İçindekiler karşılaştırması: eksik (✗) ve fazla (⚠) bölümler | Bölümler | 05 (fazla olan yok) |
| Taranamayan sayfalar uyarısı ve listede ⚠ | Tarama, sayfa listesi | yok |
| Taranmamış sayfa varken "Tara ve Aktar" / "Yalnız Taranmışları Aktar" | Aktar | yok |
| Aktarım ve bölüm analizi ayrıntılı raporu | Aktar, Bölümler | yok |
| PDF bulunamadı, farklı PDF, PDF değişmiş soruları | Genel | yok |
| Güncelleme açılamadı, önceki sürüme dönüldü uyarısı | Güncelleme | yok |
| Açılışta en fazla 2 pencere kuralı; bekleyen rapor kuyruğu ve haftalık düzeltme gönderimi | Genel | yok |
| Son sayfa, pencere boyutu, son 8 kitap; komut satırından dosya açma | Genel | yok |

### 4.2 Maketin gösterdiği, programda olmayan veya farklı olan

Yeni düğme, kutu veya alan getiren her satır, yapılmadan önce yeriyle birlikte kullanıcıya sorulur (bölüm 0).

| Maket | Programda bugün | Öneri (ilgili aşamada sorulur) |
|---|---|---|
| 02 "6 kontrol bekliyor" | Yalnız ilk dolu tür yazılıyor ("4 italik onay bekliyor") | **Onaylandı (2026-12-27), yapıldı:** toplam sayı yazılır |
| 02 kartta "Klasörde göster" | Son EPUB'ın yolu saklanmıyor | **Onaylandı (2026-12-27), yapıldı:** "Devam et" de kalır; yol, son açılanlar özetine (ayarlar) eklenir; proje dosyası değişmez |
| 02 | Kılavuz düğmesi makette yok | **Onaylandı (2026-12-27), yapıldı:** Başlangıç'ın üst başlığında |
| 03 okunan sayfanın görüntüsü ve metni | Yalnız sayfa numarası geliyor | **Eklenmeyecek** (kullanıcı kararı, 2026-12-27) |
| 03 tarama sırasında "✓ 7 bölüm bulundu" | Bölümler tarama bittikten sonra bulunuyor | Bu satırlar yalnız tarama sonrası adımlarda görünsün |
| 03 "Yaklaşık 7 dakika kaldı" | Var (`format_eta`) | Aynı |
| 03 "Programı kapatabilirsin; kaldığın yerden devam eder" | Kapatırken soruluyor, taranan sayfalar kaydediliyor; açınca devam için düğmeye basılıyor | Metin "sonra kaldığın yerden sürdürebilirsin" olsun |
| 05 "24 bölüm var, 23 bulundu" | Var; ama kitap yeniden açılınca kayboluyor | **Yapıldı (8):** birkaç ms sürüyor; Bölümler ekranı her seferinde yeniden hesaplar |
| 06 "Büyük ilk harf" rolü | Elle seçilemiyor | **Yapıldı (8):** listede yok |
| 07 | Arama, benzer okunuş kutusu, kitap ↔ genel taşıma, ad düzenleme makette yok | **Yapıldı (9):** kapalı "Diğer" bölümünde; ad düzenleme yerine silinen ad alana geri yazılır |
| 08 sonuç listesi | Liste yok, sırayla geziliyor; eşleşmeleri bulan kod var | **Yapıldı (9)** |
| 09 | Kayıt yeri, kapaksız seçeneği, ön madde kutusu makette yok | Kapalı gelen bir bölümde dursun |
| 11 "Sade / Süslü / Ortalı" | "Varsayılan (Sade)", "Ortalı Süslü Başlık", "Büyük Numara + Alt Başlık" | **Yapıldı (9):** programdaki adlar |
| 11 | Sıfırla, önizleme bölümü seçimi, "yeni projelerde varsayılan" makette yok | **Yapıldı (9):** kapalı "Diğer" bölümünde |
| 12 renk ve tema seçimi | Yok, program hep koyu | **Yapıldı (10):** "Her zaman açık" seçeneği de var |
| 13 komşu sayfa için ayrı kutu | Tek kutu üç sayfayı birden ekliyor; sorun türü, yayınevi ve içindekiler sayfa no alanları makette yok | **Yapıldı (10):** maketteki gibi iki kutu; eksik alanlardan yalnız sorun türü eklendi (kullanıcı kararı) |
| 15 `F4` sırasında sahne geçişi | Olası sahne geçişleri arasında kitap boyu gezinme yok, stil için geri gitme yok | **Yapıldı (6c):** `EditorSession.items` / `step`, iki yönde |

**Eski arayüzde bulunan eksik:** Basit Mod'da Aktar, taranmamış sayfa varsa uyarmıyor; Gelişmiş Mod uyarıyor. Yeni arayüzde tek aktarma yolu olur ve her zaman uyarır.

### 4.3 `ui/` dışına taşınacak mantık (aşama 3, onaylandı 2026-12-26)

| Mantık | Şimdiki yer | Not |
|---|---|---|
| Geri al yığını ve komutlar (14 komut) | `undo_commands.py`, `QUndoStack` | Komutların yalnız taban sınıfı Qt'ye bağlı; küçük bir Python yığını gerekir |
| İş yürütme: ilerleme, iptal, hata, tek ağır iş kuralı | `workers.py` | Asıl iş zaten `converter` vb. içinde. Seyrek donma (`start_job`) burada; `QThread` yerine `threading` geldi: `jobs.py` (3.5) |
| Tarama → analiz → stil → aktarma zinciri | `main_window.py` `_on_job_done` ve bayrakları | En çok dikkat isteyen parça |
| Proje açma, kaydetme, otomatik kayıt, bozuk / taşınmış PDF kararları | `main_window.py` | Sorular arayüzde, kararlar mantıkta |
| Kontrol sayıları, son açılanlar özeti, aktarma öncesi denetim | `main_window.py` | Tek aktarma denetimi |
| Şüpheli kelime listesi ve ilk harf ipucu | `main_window.py`, `text_editor_view.py` | İki yerde ayrı yazılmış; biri kalır |
| Bul / değiştir | `find_replace_dialog.py` | Fonksiyonlar zaten Qt'siz |
| Bölüm ekle / ad / seviye / sil, okuma alanı (tek, tüm sayfalar), rol, paragraf başı | `main_window.py` | |
| Terim önerisi, düzeltme kaydı, sözlük birleştirme ve taşıma | `main_window.py`, `terms_dialog.py`, `names_dialog.py` | |
| Metin düzenleme, stil kararı, cümle tamamlama, sıradaki iş | `text_editor_view.py` | Bölüm modeli zaten `text_editor_sync.py` içinde. İmlece bağlı kısımlar "paragraf no + kelime no" alacak biçime çevrilir |
| Toplu ve tekil stil kararı | `style_review_dialog.py` | `collect_pending_style_boxes` ve `apply_style_decision` taşınır, pencere taşınmaz |
| Sayfa görüntüsü yükleme ve ön yükleme | `page_images.py` (3.5) | |
| Satır / kelime bulma (`line_at`, `word_at`) | `page_view.py` | |
| Ayarlar | `settings.py` `QSettings` | Eski sürümün ayarları okunabilmeli, yoksa son açılanlar ve izinler kaybolur |
| Açılış sırası (geri dönüş, çökme, izin, karşılama), donma izleyicisi | `main_window.py`, `watchdog.py` | |
| Hata raporundaki sürüm bilgisi ve görüntü dönüştürme | `bug_report.py` | `ui/` dışında ama PyQt6 kullanıyor |

## 5. Kontroller (onaylı, K3)

| İş | Şimdi | Yeni |
|---|---|---|
| Sıradaki / önceki bekleyen iş | stil `F4` (geri yok), şüpheli `F3` / `Shift+F3` | stil + şüpheli + olası sahne geçişi tek sırada `F4` / `Shift+F4`; `F3` de çalışır |
| Onayla | `Ctrl+Enter` | aynı |
| Reddet | `Ctrl+Del` | `Ctrl+Shift+Enter` (`Ctrl+Del` yine "sonraki kelimeyi sil") |
| Cümlenin tamamı | yalnız düğme | `Alt+Enter` |
| Önceki / sonraki bölüm | yalnız ◀ ▶ | `Alt+PgUp` / `Alt+PgDn` |
| Önceki / sonraki PDF sayfası | `PgUp` / `PgDn` | düzenleyicide `Ctrl+PgUp/PgDn`; `PgUp/PgDn` metni kaydırır |
| Okuma alanı seçme | sayfada sürükle | "Alan seç" düğmesi; sürükle her yerde kaydırır |
| Paragraf başlangıcı | `Ctrl+tık` | `Ctrl+tık` + sağ tık menüsü |

Aynı kalanlar: `Ctrl+O`, `Ctrl+Shift+O`, `Ctrl+S`, `Ctrl+Shift+S`, `Ctrl+E`, `Ctrl+Q`, `Ctrl+F`/`H`, `Ctrl+Z`/`Y`, `Ctrl+B`/`I`, `Ctrl+G`, `Ctrl+R`, `Ctrl+T`, `Ctrl+Shift+T`, `Ctrl+0`/`9`, `Ctrl +/-`, `F5`, `Esc`.

- Türkçe klavyede `Ctrl+Alt` = `AltGr`; `Ctrl+Alt` kısayolu verilmez.
- Web arayüzünde tarayıcının `F5`, `Ctrl+F`, `Ctrl+R`, `Ctrl+P`, `Ctrl+tekerlek` davranışları engellenir.
- `Ctrl+Del` değişirse sürüm notuna yazılır.

## 6. Aşamalar

- [x] **0. Hazırlık:** 0.6.2 commit edildi, maketler `docs/maketler/` altında.
- [x] **1. Karar ve envanter.** (Sonuç: bölüm 2 ve 4.1–4.3.) K1–K5 sorulur. Bölüm 4 koddan doğrulanır. `ui/` içindeki iş mantığı listelenir (`main_window.py` ~3000, `text_editor_view.py` ~2100 satır). Kod yazılmaz.
  *Kabul:* kararlar yazılı, taşınacak mantık listesi onaylı.
- [x] **2. Deneme.** (Plan onaylandı 2026-12-26.) `deneme/` klasöründe küçük pywebview penceresi: PDF sayfası göster, Türkçe yollu dosya aç, ayrı deneme paketi derle (`build.bat` değişmez), temiz bilgisayarda aç.
  *Kabul:* düğme ve sürükleme ile Türkçe yol açılıyor; hazırlanmış komşu sayfa en çok 150 ms, 50 geçişte takılma yok; bellek şimdiki programla karşılaştırıldı; tarayıcı tuşları sayfayı bozmuyor; yük altında 200 arka plan işi takılmadan bitiyor; WebView2 yokken Türkçe mesaj çıkıyor; paketli sürüm açılıyor. Değilse K1'e dönülür.
  *WebView2'siz bilgisayar nasıl denenir:* `WEBVIEW2_BROWSER_EXECUTABLE_FOLDER` boş bir klasörü gösterir; Microsoft'un yükleyicisi çalışma ortamını bulamaz. Hem kaynak koddan hem paketten denenir: mesaj çıkmalı, pencere ve eski Internet Explorer motoru açılmamalı. Ayrıca kayıt defteri "yok" derse pywebview'in hangi motora düştüğüne bakılır. İstenirse gerçek deneme Windows Korumalı Alan'da yapılır (bu bilgisayarda kapalı).
  *Sonuç (2026-12-26): geçti, K1 (web arayüz) kesinleşti.*
  - Kullanıcının denedikleri: paket derlendi; düğmeyle ve sürükleyerek açma, tarayıcı tuşları, WebView2'siz deneme ve arkadaşının bilgisayarı geçti.
  - Hazır komşu sayfa en çok 28 ms; ilk kez açılan 50 sayfa ortanca 194 ms (PyQt6 programı 311 ms); yük altında 1000 arka plan işi takılmadı.
  - Bellek, 7 kitap üçer kez art arda (özel bellek, bütün süreçler): boşken ~880 MB, kitaplarla ~1,4–1,9 GB. Python ~725 MB'ta sabit; ekran kartı süreci 610–990 MB arasında dalgalanıyor, sürekli artmıyor; görüntü süreci turdan tura yavaşça büyüyor (84 → 139 → 171 MB). PyQt6 programı aynı sırada kitap başına ~100 MB büyüyüp 13 açılışta 2,2 GB'a çıktı.
  *Öğrenilenler (sonraki aşamalar için kural):* sayfa görüntüsü köprüden base64 geçirilmez, dosya adresi verilir (yoksa sayfa başına ~2 MB sızar). pywebview, WebView2'yi kayıt defterinde bulamazsa `gui="edgechromium"` denmesine rağmen eski motora düşer; açılışta kendimiz denetleriz. Kitap kapanınca `pymupdf.TOOLS.store_shrink(100)` çağrılır, yoksa MuPDF deposu bellekte kalır. Adında `%20` gibi dizi geçen dosyanın sürükleme yolu bozuk gelir; mesajla "PDF seç"e yönlendirilir.
  `deneme/` aşama 4'te silinir; `pywebview` o aşamada `requirements.txt`'e eklenir. WebView2 kurulum paketine eklensin mi sorusu: evet (kullanıcı kararı, 2026-12-27; 11.3).
- [x] **3. Mantığı arayüzden ayır.** İş mantığı `ui/` dışına, PyQt'siz modüllere taşınır. Eski arayüz aynı modülleri kullanır.
  *Kabul:* davranış değişmedi, bütün testler yeşil.
  Çalışma `arayuz-reformu` dalında yürür; `main` 0.6.2 düzeltmeleri için temiz kalır. Parçalar (1–4 ve 5–7 onaylandı 2026-12-26):
  - [x] 3.1 Güvenlik ağı: `tests/test_tasima_guvenlik.py` sabit düzenlemeleri gerçek pencerede oynatır; proje ve EPUB, taşımadan önceki kayıtla birebir aynı olmalı. Testler artık kullanıcının gerçek veri klasörüne yazmaz.
  - [x] 3.2 Geri al yığını ve 14 komut: `undo_commands.py`.
  - [x] 3.3 Küçük mantık: `search.py`, `book_edits.py`, `review.py`; sözlük, ad ve öneri kuralları `postprocess.py`, `names.py`, `learning.py` içinde.
  - [x] 3.4 Ayarlar: `settings.py`. Eski sürümle aynı kayıt yeri ve aynı biçim; iki yönde de okunur.
  - [x] 3.5 Arka plan işleri: `jobs.py`, `page_images.py`; pencereye haber `ui/post.py` ile. Seyrek donma eski kodda da üretilemedi (yük altında yaklaşık 20.000 iş); yeni kodda yük altında 1000 işte görülmedi. "Düzeldi" denemez. Ek düzeltme: tarama sürerken kapatılınca program, taranan sayfalar kaydedilmeden sonlanmaz.
  - [x] 3.6 Tarama → analiz → stil → aktarma zinciri: `workflow.py`; proje açma ve kaydetme kararları: `book_opening.py`; açılıştaki sorular: `startup.py`. Sıralar `tests/data/zincir_beklenen.json` ile korunuyor (kayıt taşımadan önce alındı).
  - [x] 3.7 Metin düzenleyicinin mantığı: `editor_session.py` (paragraf no + kelime no); üç "sonraki" araması tek işlev. Eski ve yeni düzenleyici 15.725 rastgele adımda birebir aynı sonucu verdi.
  - [x] Eski hata düzeltildi (ayrı commit): "Bölüm ekle" ve "Bölüm başlığı yap" geri alınınca eklenen bölüm artık kalmıyor, yinelenince iki tane olmuyor.
  - *Elle deneme:* 3.5–3.7 kod ve testlerle doğrulandı; kullanıcının elle denemesi aşama 5'in sonundaki listeye eklenecek (aşamalar artık onay beklemeden ilerliyor).
  - *Bilinen küçük eski hata, dokunulmadı:* düzenleyicide "Bölüm başlığı yap" geri alındıktan sonra çok seyrek olarak bölüm adı değiştirme hata verebiliyor (rastgele denemede 15.725 adımda 1); bölüm listesi yalnız sayıya bakarak tazeleniyordu (`EditorSession.refresh`). *Aşama 6'da düzeltildi.*
- [x] **4. Köprü ve iskelet.** Python ↔ arayüz çağrıları, uzun işlerde ilerleme ve iptal, renk/tema, ortak bileşenler. Eski arayüz varsayılan kalır, yenisi bir başlatma seçeneğiyle açılır.
  Plan (kod `epubarchiver/web/` altında, açma: `EPUBArchiverApp.py --yeni-arayuz`):
  - [x] 4.1 Ortak parçalar: donma izleyicisi `watchdog.py` (Qt'siz), yazı tipleri `web/static/fonts/` (Türkçe için yeterli harfler, lisanslarıyla).
  - [x] 4.2 İskelet: `loop.py` (kitabı değiştiren her şey tek iş parçacığında, sırayla), `shell.py` (soru, bildirim, dosya seçme, tek ağır iş, kapanış; pencere olmadan denenebilir), `app.py` (pencere, WebView2 denetimi), `static/` (renkler tek yerde, ortak bileşenler, tarayıcı tuşları kapalı). `pywebview` `requirements.txt`'e girer, `deneme/` silinir.
  - Kural: Python durumu bütün olarak gönderir (`ui.show(durum)`), arayüz yalnız gösterir; karar arayüzde verilmez.
- [x] **5. Karşılama, Başlangıç, Tarama.** *Kabul:* yeni arayüzde PDF açılıp taranıyor, kapatıp devam edilebiliyor.
  Plan: `web/book.py` eski pencerenin açma → tarama → bölüm → stil akışını `workflow.py`, `book_opening.py`, `startup.py` ile yürütür. Ekranlar maket 01–03. Makette olmayan ya da 4.2'de "öneri" olan hiçbir şey eklenmez; aşama sonunda topluca sorulur.
  *Sonuç (2026-12-27):* gerçek pencerede kopya kitapla denendi: açma, tarama, tarama sürerken kapatma, "Sürdür" ile kaldığı yerden devam, durdurup sürdürme. Eski arayüzden iki fark: tarama sürerken kapatılınca pencere, okunan sayfalar diske yazılana kadar (en çok 30 sn) açık kalır; zincir bitince kitap kendiliğinden kaydedilir.
  *Sonraya kalan:* güncelleme bildirimi ve "güncelleme açılamadı" sorusundaki "Hata bildir" düğmesi, pencere boyutunun saklanması, renk seçimi (aşama 10); `epubarchiver.spec`'e `web/static` ve pywebview (aşama 11).
  *Kullanıcı kararları (2026-12-27):* elle denemeler geçti (3.5–3.7 dahil). 4.2'nin 02 ve 03 satırları yanıtlandı. Açık kitapta üst başlığın solunda küçük "Başlangıç" düğmesi var. "PDF seç" penceresi proje dosyalarını da gösterir, ayrı "Proje aç" düğmesi yok.
- [x] **6a. Kontrol et: okuma ve PDF eşleşmesi.** Bölüm metni, sayfa görünümü, yakınlaştırma, vurgular.
  Plan (6a–6c ortak): `web/check.py` ekranın durumunu ve komutlarını tutar, düzenleme kuralları `editor_session.py`'de kalır; sayfa tarafı `static/check.js`. Sayfa yalnız yazılmakta olan metni tutar; ekranda görünen metin her zaman kitaptan gelir ve yalnız değişen paragraflar gönderilir. Çağrılar sırayla gider (pywebview her çağrıyı ayrı iş parçacığında yürütür). Sayfa görüntüsü önbelleğe `…_ekran.jpg` olarak yazılıp dosya adresiyle gösterilir.
  *Sonuç:* sayfadaki kelimeye tıklayınca metinde o yere gidilir; sayfa kenarında tekerlek bir kez daha çevrilince komşu sayfa açılır (eskisi gibi). 960 sayfalık kitapta bölüm değiştirme ~130 ms, `F4` ~150 ms, sayfa geçişi ~75 ms.
- [x] **6b. Kontrol et: düzenleme.** Yazma, paragraf böl/birleştir, B/I, geri al. *Kabul:* aynı düzenleme eski ve yeni arayüzde aynı EPUB'u üretiyor.
  *Sonuç:* kabul geçti. `tests/test_web_check.py` 4 × 120 rastgele düzenlemeyi eski ve yeni düzenleyicide yan yana oynatır; her adımda kitap aynı, sonda EPUB'a giden metin aynı. Gerçek pencerede gerçek tuşlarla da denendi; yazarken kapatınca son harfler de kaydediliyor.
  *Eski arayüzden bilinen farklar:* paragraflar arası seçim silinebiliyor ve tek adımda geri alınıyor; bütün metni silinen paragraf gerçekten siliniyor; onay bekleyen yazıda `Ctrl+B`/`Ctrl+I` reddetme sayılıyor; başka bölümdeki değişiklik geri alınınca o bölüm açılıyor.
  *Yol üstünde bulunan ve ortak kodda düzeltilen iki eski hata (0.6.2'de de var):* aynı sayfada birkaç düzenleme geri alınınca sonrakilerden bazıları geri geliyordu; paragrafın ortasından satır silinince EPUB'da sahte sahne geçişi çıkıyordu. `tests/data/tasima_beklenen.json` bu yüzden yeniden kaydedildi: yalnız geri al / yinele adımları değişti, EPUB kaydı aynı.
  *Bilinen küçük sınır, dokunulmadı:* bir sayfadan çok satır silinince metin akışının sayfa geneli paragraf tahmini seyrek olarak o sayfadaki başka paragrafları da farklı bölebiliyor (metin akışı bu reformda değişmez).
- [x] **6c. Kontrol et: onay akışı.** Stil, şüpheli kelime, sahne geçişi, tek sıra, kontroller.
  *Sonuç:* bölüm 5'teki düzenleyici kontrolleri çalışıyor. "Bekleyen", bölüm listesindeki sayılar ve kitap kartı aynı sıradan sayılır. Bölüm 0 gereği aynı anda tek dolu renkli düğme var: önce "Onayla", soru yoksa "Bekleyen", bekleyen kalmayınca "EPUB oluştur" (makette üçü birden doluydu).
  *Sonraya kalan:* "EPUB oluştur" kapalı durur (aşama 7); "Kısayollar F1" (aşama 10); Farklı Kaydet (aşama 10).
  *Kullanıcı kararı (2026-12-27):* (1) ve (2) yapıldı, (3) "olası ilk harf" ipucu sonraya kaldı. (1) Şüpheli kelimede "Onayla" (`Ctrl+Enter`) kelimeyi sıradan çıkarır: güveni 100 olur, "elle yazıldı" sayılmaz, çünkü o işaret bütün sayfayı sözlük düzeltmesine kapatır. (2) Tekrar tekrar düzeltilen kelime için "Sözlüğe ekle" şeridi ("Tüm kitaplarda geçerli" kutusu, "×" bir daha gösterme). Sözlük kitaba arka planda uygulanır (555 sayfada ~9 sn), o sırada yazılanlar korunur; eskisinden farklı olarak tek `Ctrl+Z` ile geri alınır (genel sözlük dosyasındaki kayıt kalır).
- [x] **7. Aktar ve uyarılar.** *Kabul:* yeni arayüzde bir kitap baştan sona EPUB oluyor.
  *Sonuç:* kabul geçti (`tests/test_web.py`; ayrıca gerçek pencerede Windows'un kendi kayıt penceresiyle). `web/export.py` + `static/export.js`: maket 09, kapak seçimi, maket 10 uyarısı, stil taraması yapılmadı ve taranmamış sayfa soruları ("Tara ve aktar" sonunda EPUB kendiliğinden çıkar). EPUB'ı eskisiyle aynı iş (`ExportWorker`) yazar. 555 sayfada ~6,5 sn. Başlıktaki "Kontrol et" ve "Aktar" adımlarına basılabilir; geri dönüş yolu budur.
  *Makette olmayan, işin gerektirdiği:* "Kapağı değiştir" penceresinin içi (sayfa seçme); dosya yeri, Windows'un kayıt penceresinde sorulur.
  *Kullanıcı onayladı, yapıldı (2026-12-27):* (1) kapalı gelen "Diğer seçenekler" bölümü: Kapak olmasın, Ön maddeyi ekle, Sahne geçişi gösterimi; (2) EPUB çıkınca Aktar ekranında da "Klasörde göster".
  *Şimdilik yok:* ayrıntılı aktarım raporu ekranda gösterilmez, günlüğe yazılır; Kindle yardım penceresi yerine maketteki açıklama satırı var.
- [x] **8. Bölümler, Sayfa düzeni, sayfa listesi.**
  *Sonuç:* `web/chapters.py`, `web/layout.py`, `static/chapters.js`, `static/layout.js`; PDF sayfası görüntüleyicisi `static/page.js` içinde ortak. Testler: `tests/test_web_pages.py`. 960 sayfalık kitapta düzenleme ve seçim adımları 0,3 sn'nin altında, uzak bir sayfanın görüntüsü en çok ~0,8 sn.
  *Yeni düğme eklenmeden girilir:* Kontrol et ekranında "Bölümler" başlığına basınca Bölümler, "Sayfa N / M" yazısına basınca Sayfa düzeni açılır; dönüş "Kontrol et" adımı ya da `Esc`. "Tara" adımı da basılabilir; durdurulmuş taramada "Kontrol et"e basılıp okunan kısma bakılabilir.
  *Bölümler:* yazılıp kaydedilmeyen ad, başka bir şeye basınca, Başlangıç'a dönünce ve kapanırken kaydedilir. `F5` sorarak yeniden bulur. Eskideki sağ tık menüsünün işlerini düğmeler karşılar.
  *Sayfa düzeni:* satır türü maketteki dört seçenektir; altbilgi, sayfa numarası ve süs de "Üstbilgi / sayfa numarası" sayılır (hiçbiri kitaba girmez). Sayfa listesi kapalı gelen "Sayfalar" bölümüdür (`Ctrl+G`); birden çok sayfa seçilip "Yeniden tara" denebilir.
  *Yeniden tarama ve `F5`* geri alma geçmişini siler, çünkü eski adımlar artık olmayan satırlara ve bölüm numaralarına bağlıdır; ikisi de önce sorar.
  *Sonraya kalan:* sağ tıkla "Sözlüğe ekle…" (aşama 9).
- [x] **9. Sözlük, Bul, Şablon.** 522 test yeşil (2026-12-27; `epubcheck` hariç).
  *Kullanıcı kararı (2026-12-27):* dört soruya da evet. Bölümler ve Sayfa düzeni Menü'den de açılsın; tıklanabilen "Bölümler" başlığı ve "Sayfa N / M" yazısı tıklanabilir olduğunu belli etsin.
  - [x] *Menü ve tıklanabilirlik.* Bu sırada bulunan hata: "Kontrol et"teki sayfa düğmesinin yazısı aşama 8'den beri boş kalıyordu, düzeltildi. Ekranı yazılan her madde `ui.js` içindeki `places` listesine eklenir.
  *Onaylanan öneriler:* (1) maketlerde Sözlük, Bul, Şablon, Ayarlar, Hata bildir ve Yardım'ın nereden açılacağı yok; öneri: üst başlıkta tek "Menü" düğmesi. (2) Sözlük: arama kutusu, "Benzer okunuşları da düzelt" kutusu ve "Bu kitaba taşı" kapalı gelen "Diğer" bölümünde. (3) Bul: makette olmayan "Önceki" ve tek tek "Değiştir". (4) Şablon: kısım şablonu, sıfırlama, önizleme bölümü seçimi ve "yeni kitaplarda varsayılan" kapalı gelen "Diğer" bölümünde.
  *Yapıldı:* `web/terms.py`, `find.py`, `template.py`. Menüden açılan ekranlarda (`TOOLS`) maketteki adımlar yerine "‹ Geri" var (`Esc` de olur): açıldığı ekrana döner. Sözlükte bir şey eklenince kitap hemen düzeltilir; kitap sözlüğündeki her değişiklik ve ad düzeltmesi `Ctrl+Z` ile geri alınır. Genel sözlük dosyası okunamıyorsa üstüne yazılmaz. Şablon geçerli olduğu anda kitaba işlenir, hatalıyken önceki kullanılır. Sayfa düzeninde sağ tık › "Sözlüğe ekle…". `Ctrl+F` / `Ctrl+H` her kitap ekranından Bul'u açar.
  *Bilinen sınır (eskisiyle aynı):* Bul tek tek kelimelere bakar; satır sonunda bölünmüş kelimeyi (`Alexan-` / `dar`) ve kelime öbeğini bulmaz.
- [x] **10. Ayarlar, Hata bildir, Güncelleme, Yardım.** 532 test yeşil (2026-12-27; `epubcheck` hariç).
  *Yapıldı:* `web/settings.py`, `report.py`, `update.py`; kitap açık değilken de açılırlar (`BookShell.tools`). "‹ Geri" açılan ekranları sırayla geri izler. Ayarlar yalnız "Kaydet" ile yazılır; renk ve tema seçilirken hemen görünür. Güncelleme açılışta günde bir kez aranır, Başlangıç'ta "Bak" kartı çıkar; kurulumdan önce kitap için kayıt sorulur, sonra program kitapla yeniden açılır. Yardım, Menü'nün içinde ikinci menüdür: Kısayollar (`F1`), kılavuz, Güncelleme, günlük klasörü, eğitim verisi (`Esc` durdurur). Pencere boyutu ve kitabın son sayfası hatırlanır; `Ctrl+Shift+S` farklı kaydeder.
  *Kullanıcı kararı (2026-12-27):* Hata bildir'e "Sorun türü" seçimi eklendi, göndermek için seçilmesi gerekir. Yayınevi ve içindekiler sayfa no alanları yok; içindekiler sayfasını program bulur.
  *Denenmedi:* gerçek sunucuya rapor gönderme, gerçek güncelleme ve yeniden açılma, paketli sürüm (aşama 11).
- [x] **11. Geçiş.** Bölüm 4 satır satır kontrol; klavye kullanımı, kontrast, %125/%150 ölçek; 1000 sayfalık kitapta hız; kılavuz görselleri; yeni kurulum paketi (`RUNTIME_VERSION` artar) ve eski sürümden güncelleme denemesi; eski arayüz kaldırılır.
  Plan:
  - [x] 11.1 Bölüm 4 ve 5 satır satır kontrol. Eksik çıkan ve tamamlanan: `Ctrl+T` (Sayfa düzeni'nde seçili okunmamış sayfaları tara), `Ctrl+Shift+T` (okunmamış bütün sayfaları tara), şüpheli kelimede "Başında harf eksik olabilir" ipucu. Yeni düğme eklenmedi.
  - [x] 11.2 Klavye, kontrast, ölçek, hız. %125, %150 (1366×768 ekran) ve en küçük pencerede dokuz ekranda taşma yok; bütün denetimlerin adı var ve `Tab` ile ulaşılıyor. Yazı kontrastı altı görünümde en az 5,4 (gereken 4,5). 960 sayfalık kitap: açılış 3,8 sn, `F4` ortanca 32 ms (en çok 125 ms), ekran geçişleri en çok 190 ms. Düğme ve giriş alanı kenarlıkları zemine göre soluk (2,0–2,9; önerilen 3): renkler onaylı olduğu için değiştirilmedi.
  - [x] 11.3 Paket: yeni arayüz varsayılan açılır, sürüm 0.7.0 (yayınlanmadı), `RUNTIME_VERSION` 3, pakette PyQt6 yok. Kurulum, eski sürümün `_internal` klasörünü siler. Derlemeden denendi: 0.6.2 yeni paketi görünce "tam paket gerekli" diyor; başlatıcı eski sürümü atlayıp yenisini açıyor. Kurulum programında Microsoft'un imzalı WebView2 yükleyicisi (2 MB) var; yalnız WebView2 yoksa çalışır, internet ister. `tests/data/runtime_3_modules.txt` ilk derlemeden üretildi.
  - [x] 11.4 Kılavuz ve görselleri: `KULLANIM.md` yeni arayüze göre yazıldı, 10 görsel gerçek pencereden (`build_scripts/capture_manual_screenshots.py`). `KULLANIM.pdf`'i `build.bat` üretir.
    Bu sırada bulunan ve düzeltilen hata: kısmı olmayan kitapta bölümler "kısım" diye yazılıyor, eklenen bölüm içindekilerde öncekinin altına giriyordu.
  - [x] 11.5 Paketli deneme: kullanıcı 0.7.0'ı derledi, ön sürüm olarak yayınladı, kurulumu denedi ve onayladı.
  - [x] 11.6 Eski arayüz (`epubarchiver/ui/`), `--eski-arayuz` ve PyQt6 kaldırıldı. Yalnız eski pencereyi deneyen testler silindi; mantık deneyenler penceresiz yazıldı. Eski düzenleyicinin ve `QSettings`'in sonuçları silinmeden önce kaydedildi (`tests/data/duzenleyici_0_6.json`, `ayarlar_0_6.json`), yeni kod bunlarla karşılaştırılıyor.
- [ ] **12. 0.7.0 yayını** (beta kullanıcısı bir kitabı dönüştürdükten sonra).

## 7. Riskler
- **Metin düzenleyici** en büyük iş: imleç, geri al, PDF eşleşmesi. Bu yüzden 6a–6c ayrı.
- **Testler:** 19 test dosyası `ui/` içe aktarıyor. Silinmeden önce her biri yeni modüle taşınır veya yeni karşılığı yazılır.
- **Güncelleme:** `RUNTIME_VERSION=2` kurulumları yeni arayüzü app zip ile alamaz; tam kurulum uyarısı denenmeli.
- **Türkçe:** büyük/küçük harf işlemleri Python `turkish.tr_*` ile yapılır, JavaScript'te yeniden yazılmaz (CSS `text-transform` için `lang="tr"`).
- **Güvenlik:** OCR metni ve dosya adları HTML'e kaçışsız yazılmaz.
