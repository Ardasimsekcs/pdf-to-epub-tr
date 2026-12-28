# Değişiklik Günlüğü

Bu projedeki tüm önemli değişiklikler bu dosyada belgelenir.

Biçim [Keep a Changelog](https://keepachangelog.com/tr/1.1.0/) kurallarına ve
[Anlamsal Sürümleme](https://semver.org/lang/tr/) düzenine uygundur.

## [0.8.0] - Yayınlanmadı

### Eklenenler
- **Kitaba özel sahne geçişi:** **Kontrol et** ekranında metindeki sahne geçişi işaretine tıklayınca ya da **Menü › Sahne geçişi** ile açılan pencereden hazır seçenekler (`* * *`, `⁂`, **Boşluk**), özel **Yazı** ya da izinli XHTML **Kod** seçilebilir. Değişiklik o kitaptaki bütün sahne geçişlerine uygulanır, kitabın şablon CSS'iyle canlı önizlenir ve `Ctrl+Z` ile tek adımda geri alınır. Bazı Kindle'larda görünmeyebilecek simgeler engellemeden uyarılır.
- **Başlangıç ekranında kitap kaldırma ve silme:** Kitapların sağ üst köşesindeki **⋯** düğmesi (ve sağ tık menüsü) ile **Listeden kaldır** (dosyalara dokunmaz, kitap yeniden açılınca geri gelir) ya da **Proje dosyasını da sil…** (`.epubproje.json` ve `.bak` Geri Dönüşüm Kutusu'na gönderilir, başka kitabın kullanmadığı sayfa görüntüsü önbelleği temizlenir; PDF ve EPUB dosyaların silinmez) seçilebilir.

### Değiştirilenler
- **Aktar** ekranındaki sahne geçişi seçimi kaldırıldı; **Ayarlar** ekranındaki seçim yalnız yeni kitapların başlangıç değeridir.
- Kullanım kılavuzu (`KULLANIM.md` / `KULLANIM.pdf`) çok daha sade ve kısa olacak biçimde baştan yazıldı; ekran görüntüleri yenilendi.

### Eski sürüm notu
- 0.8.0'da özel yazı veya kod tanımlanmış bir kitap **0.7.0** ile açılıp kaydedilirse özel sahne geçişi kaybolur ve eski üçlü seçime (`* * *`, `⁂`, Boşluk) döner.

## [0.7.0] - 2026-12-27 (Beta)

Bu sürüm bir kez **tam kurulum** ister: `EPUBArchiver-Kurulum-0.7.0.exe`. Projelerin, ayarların ve sözlüklerin korunur.

### Yenilikler
- **Yeni arayüz:** Program baştan tasarlandı. Basit / Gelişmiş Mod ayrımı kalktı; her ekranda tek bir ana iş var, az kullanılanlar **Menü**'de ya da kapalı bölümlerde.
- **Görünüm:** Üç renk (Gece mavisi, Mürdüm, Grafit ve turkuaz) ve açık / koyu tema; **Ayarlar**'dan seçilir.
- **Tek sıra:** İtalik / kalın onayları, şüpheli kelimeler ve olası sahne geçişleri tek sırada gezilir (`F4` / `Shift+F4`).
- **Bul:** Bütün sonuçlar liste hâlinde görünür.
- Program açılırken son sayfa ve pencere boyutu hatırlanır.

### Değişenler
- Reddetme kısayolu `Ctrl+Del` yerine `Ctrl+Shift+Enter`; `Ctrl+Del` artık sonraki kelimeyi siler.
- `PgUp` / `PgDn` metni kaydırır; PDF sayfası `Ctrl+PgUp` / `Ctrl+PgDn` ile değişir.
- Okunacak alan **Alan seç** düğmesiyle çizilir; sürüklemek sayfayı kaydırır.
- Klasik stil inceleme penceresi kaldırıldı.
- Program Microsoft WebView2 kullanır; bilgisayarda yoksa kurulum programı onu internetten kurar.

### Düzeltilenler
- Aynı sayfada birkaç düzenleme geri alınınca bazılarının geri gelmesi.
- Paragrafın ortasından satır silinince EPUB'da sahte sahne geçişi çıkması.
- "Bölüm ekle" geri alınınca bölümün listede kalması.

## [0.6.2] - 2026-12-26

### İyileştirilenler
- **Kalın metin ve replik tespiti:** Gövdeden yalnızca biraz daha koyu basılan kalın replikler (ör. *Sabah Yıldızı*'ndaki Ragnar replikleri) artık tek tek kelime yerine cümle/replik bütünü olarak ölçülür, yüksek güvenli olanlar otomatik onaylanır ve EPUB'da kalın (`<b>`) çıkar; koyu basılmış normal sayfalar ve OCR gürültüsü kalın sayılmaz.
- **Onay ekranında bütün cümle:** Metin düzenleyicide bekleyen veya otomatik onaylı stiller artık tek kelime yerine bütün cümle/replik hâlinde seçilir, sağdaki PDF önizlemesinde tüm satırları birlikte vurgulanır ve tek kararla (tek Geri Al adımıyla) onaylanıp reddedilir. Aynı cümlede yalnızca bazı kelimeler stilliyse üst çubukta **Cümlenin Tamamını … Yap ve Onayla** düğmesi görünür.

### Düzeltilenler
- **Silinen kısa satırlar ve anlatıcı adları:** Kısa paragraf sonlarının (`Daxo.`, `“Sevro!”`, `nacaklardı.`) ve başlık boyutundaki anlatıcı adlarının (`LYRIA`, `EPHRAMM`) yanlışlıkla süs sanılıp EPUB'dan silinmesi giderildi.
- **Sahne geçişleri ve menüsü:** İki paragraf arasına sıkışan küçük tarama lekelerinin (`|`, `.`) boş satırlı sahne geçişlerini gizlemesi düzeltildi, küçük alt lekelerde sahte boşluk üretilmesi önlendi ve **Kitap › Sahne Geçişi Gösterimi** menüsündeki hata giderildi.
- **Basit Mod dışa aktarım uyarısı:** Basit Mod'da EPUB oluştururken onay bekleyen stil varsa (veya taranmış sayfalarda stil taraması yapılmamışsa) artık Gelişmiş Mod ile aynı hatırlatma penceresi gösterilir.
- **Eğitim verisi dışa aktarma:** **Yardım › Eğitim Verisi Dışa Aktar…** sırasında oluşan hata düzeltildi ve işlem artık iptal düğmesiyle durdurulabilir.

### Eski projeler için not
- Önceki sürümlerde oluşturulmuş bir `.epubproje.json` dosyasında yeni kalın repliklerin yakalanması için **İşlem › İtalik ve Kalınları Tara (Stil Taraması)…** çalıştırın (önceden onayladığınız/reddettiğiniz stiller korunur).
- Silinmiş kısa satırların ve anlatıcı adlarının geri gelmesi için **Kitap › Bölümleri Yeniden Bul** (`F5`) çalıştırın (`★ Gözden Geçirildi` işaretli sayfalara dokunulmaz). Sahne geçişi düzeltmeleri yeniden analiz veya EPUB aktarımı sırasında otomatik uygulanır.

## [0.6.1] - 2026-12-18

### Düzeltilenler
- **0.6.0 açılış hatası:** Mevcut çalışma ortamında (`RUNTIME_VERSION "2"`) bulunmayan `xml.etree` yerine gömülü `xml.parsers.expat` kullanılarak 0.6.0 güncellemesinin açılışta önceki sürüme dönmesine yol açan hata giderildi.
- **Sürüm geri dönüş bildirimi:** Bir güncelleme başlatılamayıp önceki sürüme dönüldüğünde artık sessiz kalınmaz; kullanıcıya bir kez görünür uyarı gösterilir ve açılış hatası hata raporuna eklenir.

## [0.6.0] - 2026-12-18

### Eklenenler
- **Özel bölüm ve kısım EPUB şablonu (Gelişmiş Mod):** **Kitap › EPUB Şablonu…** menüsünden (veya Basit Mod'daki Aktar adımındaki *EPUB görünümünü özelleştir (gelişmiş)* bağlantısından) bölüm XHTML, kısım XHTML ve CSS kodunu özelleştirebilirsiniz. Hazır şablonlar (*Varsayılan*, *Ortalı Süslü Başlık*, *Büyük Numara + Alt Başlık*), yer tutucular (`{{bolum_no}}`, `{{bolum_no_yazi}}`, `{{bolum_adi}}`, `{{kisim_adi}}`, `{{icerik}}`, `{{kitap_adi}}`, `{{yazar}}`), canlı önizleme, satır numaralı XHTML 1.1 / güvenlik doğrulaması ve `.json` dışa/içe aktarım desteklenir. İsterseniz seçtiğiniz şablonu yeni projeler için varsayılan yapabilirsiniz (mevcut projenin şablonu her zaman önceliklidir).
- **Kullanım kılavuzu güncellemesi:** `KULLANIM.md` ve `KULLANIM.pdf` dosyalarına *"Gelişmiş: kendi bölüm şablonunuz"* bölümü eklendi.

## [0.5.4] - 2026-12-18

### İyileştirilenler
- **Görünür sahne geçişleri (Kindle dahil):** Boş satırla ayrılan sahne geçişleri artık EPUB'da tüm okuyucularda görünür `* * *` ayırıcısıyla çıkar; sayfa veya ekran başına denk geldiğinde kaybolmaz.
- **Sahne geçişi gösterimi ayarı:** Gösterim biçimi (`* * *`, `⁂` veya `Boşluk`) **Ayarlar › Tercihler…** üzerinden yeni kitaplar için varsayılan olarak, **Kitap › Sahne Geçişi Gösterimi** menüsünden ise açık kitap için ayrı ayrı seçilebilir.
- **Sayfa sınırı olası sahne geçişleri:** Sayfa sonuna veya başına denk gelen olası sahne geçişleri metin düzenleyicide işaretlenir ve üst çubuktan tek tıkla eklenebilir ya da kaldırılabilir.

## [0.5.3] - 2026-12-18

### İyileştirilenler
- **Çok daha az stil sorusu:** Sorulan italik/kalın aday sayısı büyük ölçüde azaltıldı; yüksek güvenli tespitler otomatik onaylanır (Ayarlar'dan kapatılabilir), yalnızca kararsız olanlar sorulur.
- **Otomatik onaylanan stillerin görünümü:** Otomatik onaylanan italik/kalın kelimeler metin düzenleyicide hafif noktalı alt çizgiyle görünür; **Otomatik Onaylı** filtresiyle aralarında gezilebilir ve tek tıkla (`Ctrl+Del`) reddedilebilir.
- **Kapak, arka kapak ve gürültü temizliği:** Kapak ve arka kapak sayfaları artık stil taramasının dışında kalır; satır sonu tire parçaları, tek harfli gürültüler ve bozuk OCR parçaları tek başına stil adayı olmaz.

## [0.5.2] - 2026-12-10

### Düzeltilenler
- **Basit modda otomatik tarama:** Basit modda PDF seçince tarama artık otomatik başlıyor; tarama düğmesinin kaybolması düzeltildi.

## [0.5.1] - 2026-12-08

### Eklenenler
- **Metin düzenleyicide stil onayı:** Onay bekleyen italik, kalın ve kalın-italik kelimeler artık metnin içinde kesik alt çizgi ve renkli zeminle işaretlenir; imleç üzerindeyken üstte açılan onay çubuğundan **`Ctrl+Enter`** ile onaylayabilir, **`Ctrl+Del`** ile reddedebilir, **`F4`** ile sonraki bekleyene atlayabilir ve tek tıkla **Tümünü Onayla** diyebilirsiniz. Basit Mod'daki stil kartı doğrudan düzenleyiciyi ilk bekleyen stilde açar (eski ayrı onay penceresi Gelişmiş Mod'da korunur). Düz `Enter` (paragraf bölme) ve `Del` (silme) metin düzenleme tuşları olarak kalır.
- **Etkileşimli PDF önizlemesi:** Metin düzenleyicinin sağındaki PDF sayfasında fare tekerleğiyle kaydırabilir (sayfa sınırında kısa dirençle sonraki/önceki sayfaya geçer), **`Ctrl+Tekerlek`** veya köşedeki **`+`/`−`/`Sığdır`** düğmeleriyle yakınlaştırabilir, sürükleyerek kaydırabilir, çift tıkla genişliğe sığdırabilir ve bir kelimeye tıklayarak metin imlecini doğrudan o kelimeye götürebilirsiniz. Yakınlaştırma seviyesi sayfa değişiminde korunur.
- **Görünür Geri Al / Yinele ve stil geçmişi:** Hem Basit Mod üst çubuğunda hem Metin Düzenleyici araç çubuğunda `Ctrl+Z` / `Ctrl+Y` ipuçlu görünür **Geri Al / Yinele** düğmeleri eklendi; stil onay ve ret kararları (Tümünü Onayla dahil) artık geri alınabilir.

### Düzeltilenler
- **Kalın-İtalik (`bold_italic`) tespiti ve düzenlenmesi:** Gövde satırlarındaki harf uzantısı (descender) farkının kalınlık oranını düşürmesi ve PDF font kısaltmaları (`BoldIt`, `BdIt`) düzeltildi; kalın-italik kelimeler artık tek stile düşmeden `bold_italic` olarak tespit edilip EPUB'da `<b><i>…</i></b>` olarak çıkar. Düzenleyicide **`Ctrl+I`** ve **`Ctrl+B`** birlikte uygulanabilir.
- **Şüpheli kelime filtresi:** Karakter adları, kitap/genel terim sözlüğü ve kitapta cümle ortasında büyük harfle 3+ kez tutarlı geçen özel adlar (ekli ve tamamı büyük harf hâlleri dahil; örn. `HOLIDAY`, `AQUARII`, `MICKEY`) artık şüpheli sayılmaz ve kırmızı işaretlenmez.

## [0.5.0] - 2026-12-08

### Eklenenler
- **Yeni başlangıç ekranı:** Uygulama açıldığında doğrudan PDF sürükleyip bırakabilir, dosya seçebilir veya yarım kalan son kitabınıza tek tıkla kaldığınız adımdan devam edebilirsiniz.
- **Basit Mod (3 adımlı akış):** Kitap dönüştürme süreci **1. Tara → 2. Kontrol Et → 3. EPUB Oluştur** adımlarına ayrıldı; teknik paneller gizlenerek sade ve anlaşılır bir arayüz sunuldu. İsteyen kullanıcılar tek tıkla **Gelişmiş Mod**'a geçebilir.
- **Metin düzenleyici:** Sol tarafta kitap metnini doğrudan bölüm bölüm okuyup düzeltebilir (`Enter` ile paragraf bölme, `Backspace` ile birleştirme, `Ctrl+I` italik, `Ctrl+B` kalın, `Ctrl+Z` geri alma, bölüm başlığı düzenleme), sağ tarafta ise imlecin bulunduğu kelimenin orijinal PDF sayfasındaki yerini eşzamanlı olarak görebilirsiniz.

### İyileştirilenler
- **Metin düzenleyici performansı:** Uzun romanlarda (örn. *Karanlık Çağ*, 960 sayfa) düzenleyici artık yalnızca aktif bölümü tembel ve parça parça yükler; `Enter`/`Backspace` ve yazım değişiklikleri tüm kitabı değil yalnızca etkilenen paragrafları günceller. PDF önizleme sayfaları bellek önbelleğinde tutulup komşu sayfalar arka planda hazırlandığı için sayfa geçişleri ve yazım akıcı hâle getirildi.

## [0.4.1] - 2026-12-08

### Eklenenler
- **Otomatik stil taraması ve araç çubuğu:** Kitap taraması bitince italik ve kalın yazılar kendiliğinden taranır (Ayarlar'dan kapatılabilir). Üst araç çubuğundaki **Stilleri İncele** düğmesi onay bekleyen stil sayısını gösterir; EPUB dışa aktarırken onaylanmamış stiller varsa hatırlatma penceresi açılır.
- **İlk açılış karşılama penceresi:** Hızlı Başlangıç özeti ve Kullanım Kılavuzu kısayolu (bir daha gösterme seçeneğiyle).

### Düzeltilenler
- **Bozuk proje dosyası kurtarma:** Geçersiz veya eksik `.epubproje.json` dosyaları artık eski sürüm sanılıp hata vermez; eski dosyayı `.bak` olarak yedekleyip yeni proje oluşturma seçeneği sunulur.
- **Yanlış çökme uyarısı:** Normal kapanıştan sonra her açılışta çıkan çökme bildirimi düzeltildi; donma kayıtları ayrı dosyaya alınır ve gerçek çökmeler yalnızca bir kez sorulur.
- **Temiz varsayılan terim sözlüğü:** Varsayılan sözlükteki tek kitaba özgü kayıtlar temizlendi; kullanıcıların kendi eklediği veya değiştirdiği kayıtlar korunur.
- **Kullanım Kılavuzu açma:** PDF kılavuzu açılamazsa dosya yolu, **Klasörü Aç** düğmesi ve çevrimiçi kılavuz bağlantısı gösterilir.
- **Türkçe düğmeler ve sade günlük:** Tüm onay/uyarı pencerelerindeki düğmeler Türkçeleştirildi; tarama günlüğü sayfa başına mesaj yerine tek özet satırı yazar.

## [0.4.0] - 2026-12-07

### Eklenenler
- **İki katmanlı terim sözlüğü (şema v3):** Kitaba özel (`Bu kitap`) ve genel (`Tüm kitaplar`) sözlük sekmeleri, sekmeler arası taşıma, çakışmada kitap sözlüğü önceliği ve genel sözlükteki özel adları kitap sözlüğüne taşıma önerisi.
- **Ed25519 dijital imzalı güncellemeler:** Denetlenmiş `cryptography` kütüphanesiyle imzalı `app-X.Y.Z.zip.sig` doğrulaması, HTTPS ve SHA-256 zorunluluğu (imzasız veya değiştirilmiş paketler reddedilir).
- **Kullanıcı düzeltmelerinden öğrenme:** Elle kelime düzeltmeleri `duzeltmeler.jsonl` günlüğüne kaydedilir; 3 kez ve ≥ 2 sayfada tekrarlanan hatalar durum çubuğunda kullanıcıyı bölmeyen öneri olarak sunulur. `Yardım › Eğitim Verisi Dışa Aktar…` ile `tesstrain` biçiminde `.png` + `.gt.txt` arşivi üretilir (`docs/MODEL_EGITIMI.md`).
- **Otomatik rapor toplama (Google Apps Script):** İlk açılış izin penceresi (varsayılan *Hayır, Gönderme*), `Hata Bildir › Gönder` (sayfa görüntüsü ek onayı ve çevrimdışı kuyruk), çökme raporu sorusu ve haftalık anonim düzeltme özeti (`tools/rapor_toplama/Code.gs`, `KURULUM.md`).
- **Sade Türkçe görselli kullanım kılavuzu (`KULLANIM.pdf`):** Tek sayfalık Hızlı Başlangıç, 8 gömülü arayüz ekran görüntüsü ve teknik ayrıntılar eki.

### Düzeltilenler
- **Geometrik süs çizgisi ve büyük ilk harf kurtarma:** Dikey çizgi dizisi (`||||||`) geometriyle `ornament` olarak temizlenir; kaçan büyük ilk harfler Türkçe kelime listesi yedeğiyle onarılır.
- **Resimli bölüm ve koyu zeminli kısım başlıkları:** Ters kontrast banner eşleştirme sıradan kelimeleri reddeder (`Bölüm N ?`), siyah zeminli `1. KISIM` / `6. KISIM` sayfaları okunur ve `KİSİM` → `KISIM` düzeltilir.
- **`epubcheck` zaman aşımı:** `run_epubcheck` çağrısına zaman aşımı eklendi.

## [0.3.0] - 2026-12-07

### Eklenenler
- **Inno Setup Türkçe kurulum programı** (`EPUBArchiver-Kurulum-0.3.0.exe`): yönetici izni gerektirmeden kullanıcı klasörüne kurulum, masaüstü ve Başlat menüsü kısayolları, kaldırıcı ve eski sürüm üzerine kurulumda proje/ayar/sözlük koruması.
- **Otomatik güncelleme kontrolü:** Açılışta günde en fazla bir kez GitHub Releases denetimi (çevrimdışıyken sessizce geçer, `Ayarlar › Tercihler…` üzerinden kapatılabilir), SHA-256 doğrulamalı indirme ve kurulum, çalışma ortamı uyuşmazlığında kurulum paketi indirme bağlantısı.
- **Son kullanıcı kullanım kılavuzu (`KULLANIM.pdf`):** `KULLANIM.md` dosyasından içindekilerli ve yer imli PDF üretimi (`build_scripts/build_manual_pdf.py`), `Yardım › Kullanım Kılavuzu` menü öğesi ve paket içine otomatik ekleme.
- **Farklı kitaplara genelleme:** Kitaptan baskın başlık kalıbını (hizalama, punto oranı, sayı/anahtar kelime) öğrenen bölüm tespiti, üstbilgi/altbilgi için tek/çift sayfa farkı, içindekiler sayfası karşılaştırma uyarısı ve Bölümler listesinde eksik/fazla işaretleme.
- **Geliştirilmiş Hata Bildir:** Sorunlu sayfanın önceki ve sonraki komşu sayfa görüntüleri ile isteğe bağlı içindekiler sayfası görüntüsü otomatik eklenir.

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
