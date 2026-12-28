# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, taranmış veya metin tabanlı Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda rahatça okunabilen **EPUB** kitaplarına dönüştürür.

---

## Hızlı Başlangıç (4 Adımda Kitabın Hazır)

1. **PDF seç:** Başlangıç ekranında **PDF seç** düğmesine bas ya da PDF dosyasını pencereye sürükleyip bırak.
2. **Tara:** Tarama kendiliğinden başlar. Sayfalar okunur, ardından bölüm başlıkları ile italik ve kalın yazılar bulunur.
3. **Kontrol et:** Program emin olamadığı yerleri sana sorar. **Bekleyen** düğmesiyle ya da `F4` ile sırayla bak; istemezsen bu adımı geçebilirsin.
4. **Aktar:** **EPUB oluştur** düğmesine bas, kitabın kaydedileceği yeri seç. Bu kadar.

---

## 1. Kurulum

Tarama için gereken her şey paketin içindedir.

### Kurulum programı

1. **`EPUBArchiver-Kurulum-….exe`** dosyasına çift tıkla.
2. Türkçe kurulum ekranında **İleri** diyerek ilerle. Yönetici izni gerekmez.
3. Kurulum bitince **Başlat** menüsünde **EPUBArchiver** ve **Kullanım Kılavuzu** kısayolları oluşur.
4. Eski sürümün üzerine kurduğunda projelerin, ayarların ve sözlüklerin korunur.

### "WebView2 bulunamadı" mesajı çıkarsa

Program, pencerelerini göstermek için Microsoft'un ücretsiz **WebView2** parçasını kullanır. Çoğu bilgisayarda hazır gelir; yoksa kurulum programı internetten kurar. O sırada internet yoksa program açılırken bunu söyler ve Microsoft'un indirme sayfasını açmayı önerir; kurduktan sonra programı yeniden aç.

### "Windows bilgisayarınızı korudu" uyarısı çıkarsa

Program büyük bir yazılım şirketinin imzasını taşımadığı için Windows ilk açılışta mavi bir uyarı gösterebilir. **Ek bilgi** yazısına, sonra **Yine de çalıştır** düğmesine bas.

### Antivirüs programı uyarı verirse

Bazı antivirüs programları yeni programları yanlışlıkla şüpheli görebilir. Uyarı penceresinde **İzin ver** seçeneğini kullan. Dosya karantinaya alındıysa antivirüsün **Karantina** bölümünden `EPUBArchiver.exe` dosyasını geri yükle.

---

## 2. Başlangıç Ekranı ve Tarama

### Başlangıç ekranı

- **Yeni bir kitap ekle:** **PDF seç** düğmesine bas ya da dosyayı pencereye bırak. Buradan daha önce kaydettiğin proje dosyasını da açabilirsin.
- **Kitaplığın:** Son açtığın kitaplar, kaç yerin bakmanı beklediğiyle birlikte listelenir. Kitabın düğmesi seni kaldığın adıma götürür. EPUB'ı hazır olan kitapta **Klasörde göster** düğmesi de vardır. Her kitabın sağ üst köşesindeki **⋯** düğmesinden (ya da sağ tıklayarak) iki işlem açılır: **Listeden kaldır** dosyalara dokunmaz, kitabı yeniden açtığında listeye geri gelir; **Proje dosyasını da sil…** tarama ve düzeltmelerini (`.epubproje.json` ve `.bak`) Geri Dönüşüm Kutusu'na gönderir, PDF ve EPUB dosyaların yerinde durur (Geri Dönüşüm Kutusu olmayan ağ klasörü gibi bir yerde Windows kalıcı silmeden önce ayrıca sorar).

![Başlangıç ekranı](docs/img/kilavuz/baslangic.png)

> Program, PDF'in yanına aynı adda bir **proje dosyası** (`.epubproje.json`) oluşturur. Taramaların ve düzeltmelerin burada saklanır; PDF dosyana hiç dokunulmaz. Yatay çift sayfa taramalar kendiliğinden **sol** ve **sağ** sayfa olarak ayrılır.

### Tara

Tarama sırasında ilerlemeyi ve yaklaşık kalan süreyi görürsün. İstediğin zaman durdurabilir ya da programı kapatabilirsin; okunan sayfalar kaydedilir ve sonra kaldığın yerden sürdürürsün. Tarama bitince **Kontrol et** ekranı açılır.

---

## 3. Kontrol Et: Metni Düzeltme

Ortada kitabın bir bölümü, sağda o metnin PDF sayfası, solda bölüm listesi durur.

![Kontrol et ekranı: bölümler, metin ve PDF sayfası](docs/img/kilavuz/kontrol_et.png)

### Bekleyen yerler

Üç şey tek sırada bekler: italik ve kalın yazılar, iyi okunamamış kelimeler, olası sahne geçişleri. Metnin üstündeki çubuk ne sorulduğunu söyler.

- **`F4`** sıradakine, **`Shift+F4`** öncekine gider.
- **`Ctrl+Enter`** onaylar, **`Ctrl+Shift+Enter`** reddeder. Onaylanmayan italik ve kalın yazı EPUB'da düz çıkar.
- **`Alt+Enter`**, bir kısmı italik ya da kalın olan cümlenin tamamını aynı yapar.
- Yanlış okunan kelimede doğrusunu üstüne yaz. Kelimenin başında harf eksik görünüyorsa program olası kelimeleri de yazar.
- **Tümünü onayla**, kitapta bekleyen bütün italik ve kalın yazıları onaylar.
- **Otomatik onaylı**, programın emin olup kendiliğinden onayladıklarına sırayla bakmanı sağlar.

### Yazma ve düzenleme

- Metne tıkla ve yaz. Tıkladığın yerin PDF sayfası sağda açılır; PDF'te bir kelimeye tıklarsan metinde o yere gidilir.
- **`Enter`** paragrafı böler; paragrafın başında **`Backspace`** onu öncekiyle birleştirir.
- Yazıyı seçip **`Ctrl+I`** ile italik, **`Ctrl+B`** ile kalın yap.
- Gövdede kalmış bir başlık için imleci o satıra koyup **Bölüm başlığı yap** düğmesine bas.
- Sahne geçişinin yanındaki düğmeyle geçişi ekle ya da kaldır.
- **`Ctrl+Z`** geri alır, **`Ctrl+Y`** yineler.
- Aynı kelimeyi birkaç kez düzelttiğinde program onu **sözlüğe eklemeyi** önerir.

### Sahne geçişi

Metindeki bir sahne geçişi işaretine tıkla ya da **Menü › Sahne geçişi** aç. Hazır seçeneklerden (**`* * *`**, **`⁂`**, **Boşluk**), **Yazı** ya da **Kod** sekmesinden istediğini seçip **Uygula** de; kitaptaki bütün sahne geçişleri değişir ve **`Ctrl+Z`** ile tek adımda geri alınır. Bazı simgelerde çıkan Kindle uyarısı uygulamayı engellemez. **Kod** için izinli etiketler `p`, `div`, `span`, `br`, `hr`, `b`, `i`, `em`, `strong`, `small`, `sup`, `sub` (yalnız `class` ve `style` nitelikleriyle); örneğin: `<p class="sahne">~ ~ ~</p>`.

### PDF sayfası

Tekerlek sayfayı kaydırır, sayfanın sonunda bir kez daha çevrilince sonraki sayfa açılır. **`Ctrl+Tekerlek`** ya da **+** ve **−** yakınlaştırır, sürüklemek sayfayı gezdirir, **`Ctrl+PgUp`** ve **`Ctrl+PgDn`** sayfa değiştirir. Bütün kısayollar için **`F1`** tuşuna bas.

---

## 4. EPUB Oluşturma, Telefona ve Kindle'a Aktarma

### Aktar

1. Kitap adını, yazarı ve kapağı kontrol et. Kapak için PDF'in başka bir sayfasını **Kapağı değiştir** ile seçebilirsin.
2. **EPUB oluştur** düğmesine bas ve kayıt yerini seç. Bakılmamış yer kaldıysa program söyler; istersen böyle de oluşturabilirsin.
3. **Klasörde göster** dosyanın bulunduğu klasörü açar.

**Diğer seçenekler** bölümünde kapağı kaldırabilir ve ilk bölümden önceki sayfaları (ön madde) kitaba ekleyebilirsin.

![Aktar ekranı](docs/img/kilavuz/aktar.png)

### Telefona aktarma

- `.epub` dosyasını telefonuna USB kablosu, e-posta, WhatsApp/Telegram veya bulut klasörüyle gönder.
- **iPhone / iPad:** Dosyaya dokunup **Paylaş › Kitaplar** seç.
- **Android:** **Google Play Kitaplar**, **ReadEra**, **Moon+ Reader** veya **Lithium** ile aç.

### Kindle'a "Send to Kindle" ile gönderme

1. Tarayıcında **https://www.amazon.com/sendtokindle** sayfasını açıp Amazon hesabına giriş yap.
2. `.epub` dosyanı sayfaya sürükleyip bırak.
3. Kitap adı ve yazarı kontrol edip **Send** düğmesine bas.
4. Birkaç dakika içinde kitabın Kindle'ında ve telefonundaki Kindle uygulamasında görünür.

---

## 5. Bölümler

**Kontrol et** ekranında **Bölümler** başlığına basınca ya da **Menü › Bölümler** ile açılır.

- Bir bölümün adını değiştir, türünü seç (**Bölüm** ya da **Kısım**) ve **Kaydet**.
- Kaçmış bir bölüm için PDF'te başladığı sayfaya git ve **Bu sayfaya bölüm ekle** düğmesine bas.
- Bölüm olmayan bir satırı **Bölümü sil** ile listeden çıkar; metni kitapta kalır.
- Kitabın içindekiler sayfası varsa program iki listeyi karşılaştırır ve eksik olanı gösterir.
- **`F5`** bölümleri baştan bulur. Elle verdiğin adlar gideceği için önce sorar.

![Bölümler ekranı](docs/img/kilavuz/bolumler.png)

---

## 6. Sayfa Düzeni

Sayfa numarası, üstbilgi ya da kenar gölgesi metne karıştıysa buradan düzeltilir. **Kontrol et** ekranında **Sayfa … / …** yazısına basınca ya da **Menü › Sayfa düzeni** ile açılır.

![Sayfa düzeni ekranı](docs/img/kilavuz/sayfa_duzeni.png)

### Satırlar

- Bir satıra tıkla ve ne olduğunu seç: **Gövde**, **Bölüm başlığı**, **Üstbilgi / sayfa numarası** (kitaba girmez) ya da **Sahne ayracı**.
- **`Ctrl+Tık`** satırın paragraf başlangıcını değiştirir: program belirlesin, yeni paragraf, öncekiyle birleşsin.
- Kelimeye çift tıklayınca düzeltebilirsin. Sağ tık, kelimeyi sözlüğe ekleme seçeneğini de gösterir.
- **Sayfa tamam** dediğin sayfaya program bir daha dokunmaz.

### Okuma Alanı

Sayfanın yalnız bir kısmı okunsun istiyorsan **Alan seç** düğmesine bas ve metnin çevresini fareyle çiz. **Alanı tüm sayfalara uygula** aynı alanı aynı türdeki sayfalara yayar. Okunmuş sayfalar ancak **Yeniden tara** ile değişir.

### Sayfa listesi

**Sayfalar** bölümünü aç (`Ctrl+G`). Birden çok sayfa seçmek için `Ctrl` ya da `Shift` tuşunu basılı tut. **`Ctrl+T`** seçtiğin okunmamış sayfaları, **`Ctrl+Shift+T`** okunmamış bütün sayfaları tarar.

---

## 7. Sözlük, Karakter Adları ve Bul

### İki Katmanlı Terim Sözlüğü

Hep yanlış okunan bir kelimeyi bir kez sözlüğe yaz; program bütün kitapta düzeltir, yeniden taramak gerekmez.

- **Bu kitap** yalnız açık kitapta, **Tüm kitaplar** her kitapta geçerlidir.
- **Doğru yazım** ve **Yanlış okunuşu** alanlarını doldurup ekle. Yanlış okunuş birden çoksa araya virgül koy.
- **Karakter adları** listesindeki adların tek harflik okuma hataları kendiliğinden düzeltilir. **Kişi listesinden çıkar**, kitabın başındaki kişi listesini okur.

![Sözlük ve karakter adları](docs/img/kilavuz/sozluk.png)

### Bul ve değiştir

**`Ctrl+F`** ile açılır. Sonuçlar cümleleriyle birlikte listelenir; bir sonuca basınca metinde o yer açılır. Tek tek ya da **Hepsini değiştir** ile değiştirebilirsin; **`Ctrl+Z`** geri alır. Arama tek kelimeyle yapılır.

![Bul ve değiştir](docs/img/kilavuz/bul.png)

---

## 8. Ayarlar ve Güncelleme

**Menü › Ayarlar** ekranında rengi, açık ya da koyu görünümü ve taramayla ilgili seçenekleri değiştirebilirsin. Buradaki sahne geçişi seçimi yalnız yeni kitapların başlangıç değeridir; açık bir kitabın sahne geçişini **Kontrol et** ekranından değiştirirsin. Değişiklikler **Kaydet** deyince geçerli olur.

![Ayarlar ekranı](docs/img/kilavuz/ayarlar.png)

- Program günde en fazla bir kez yeni sürüm olup olmadığına bakar. Varsa Başlangıç ekranında bir kart çıkar: **Bak**, sonra kur. Güncelleme dijital imzası doğrulanarak kurulur; kitapların ve ayarların korunur.
- Kendin bakmak için **Menü › Yardım › Güncelleme**.
- Bazı büyük sürümler kurulum programının yeniden indirilmesini ister; program bunu söyler ve sayfayı açar.

---

## 9. Sorun Olunca: Hata Bildir

1. Sorunlu sayfadayken **Menü › Hata bildir** seç.
2. **Sorun türü** seç ve sorunu kısaca anlat.
3. **Gönder** düğmesine bas. İnternet yoksa rapor sıraya alınır ve sonra gönderilir. İstersen **Dosya olarak kaydet** ile kendin paylaş.

![Hata bildir ekranı](docs/img/kilavuz/hata_bildir.png)

> **Gizlilik:** PDF dosyan hiçbir zaman gönderilmez; kullanıcı adın ve klasör yolların gizlenir. Sayfa görüntüsü yalnız kutusu işaretliyse eklenir.

### Hangi veriler toplanıyor?

Program ilk açılışta izin sorar. İzin verirsen hata ve çökme bilgileri ile kelime düzeltmelerin, kimliğin belirtilmeden gönderilir. **Ayarlar** ekranındaki **Anonim hata raporu gönder** kutusuyla istediğin zaman kapatabilirsin.

![İlk açılış ekranı](docs/img/kilavuz/karsilama.png)

---

## 10. Sık Sorulan Sorular

- **Tarama yavaş:** Taranmış bir sayfa ortalama 1–3 saniye sürer. Bilgisayarın zorlanıyorsa **Ayarlar** ekranında *Aynı anda taranan sayfa* sayısını azalt. Taramayı durdurup sonra sürdürebilirsin.
- **Bazı sayfalar okunamadı:** Kitap o sayfalar olmadan da oluşturulur. Sayfa düzeni ekranındaki listede ⚠ ile görünürler; seçip **Yeniden tara** de.
- **Bir ad hep yanlış okunuyor:** Sözlüğe ya da karakter adlarına ekle (bkz. bölüm 7).
- **Eski sürümde başladığım kitap:** Olduğu gibi açılır. Yeni düzeltmelerden yararlanmak için **Bölümler** ekranında **`F5`** tuşuna bas; **Sayfa tamam** dediğin sayfalara dokunulmaz.
- **Program açılmıyor:** Antivirüsün karantinasına bak. Sürerse günlük klasöründeki (`%LOCALAPPDATA%\EPUBArchiver\logs`) dosyaları paylaş.

---

## Gelişmiş: kendi bölüm şablonun

**Menü › Şablon** ile bölümlerin ve kısım sayfalarının XHTML yapısını ve CSS stillerini değiştirebilirsin.

- **Hazır şablonlar:** *Varsayılan (Sade)*, *Ortalı Süslü Başlık* ve *Büyük Numara + Alt Başlık*.
- **Yer tutucular:**
  - `{{bolum_no}}` — bölüm numarası (ör. `3`)
  - `{{bolum_no_yazi}}` — Türkçe sıra sayısı (ör. `ÜÇÜNCÜ`)
  - `{{bolum_adi}}` — bölüm adı
  - `{{kisim_adi}}` — bağlı olduğu üst kısım adı (varsa)
  - `{{icerik}}` — bölüm metni *(zorunlu)*
  - `{{kitap_adi}}`, `{{yazar}}` — kitap adı ve yazar
- **Kısım sayfaları:** **Diğer** bölümünde ayrı şablon yazabilirsin; boşsa kısım sayfaları sade görünür.
- **Denetim:** Hatalı şablon satır numarasıyla bildirilir ve kitapta son geçerli şablon kullanılır. `<script>`, olay nitelikleri ve dış kaynaklar yasaktır. Sağdaki önizleme yaklaşıktır.
- **Paylaşma:** **Dışa aktar** ve **İçe aktar** ile `.json` dosyası olarak sakla. **Yeni kitaplarda varsayılan olsun** kutusu şablonu sonraki kitaplara da uygular.

---

## Ek: Teknik Bilgiler

- **Dosyalar:** Proje dosyası (`.epubproje.json`) PDF'in yanındadır; her kayıtta bir `.bak` yedeği alınır.
- **Güncelleme güvenliği:** Güncelleme paketleri `SHA-256` ve **Ed25519 dijital imzası** ile doğrulanır. Elle yüklemek için Güncelleme ekranında **Dosyadan yükle** bölümünü aç.
- **Eğitim verisi:** **Menü › Yardım › Eğitim verisini dışa aktar**, **Sayfa tamam** dediğin sayfaları `tesstrain` biçiminde (`.png` + `.gt.txt`) kaydeder; `Esc` durdurur.
- **Hedef format:** EPUB 2.0.1 / XHTML 1.1 (`xml:lang="tr"`, gömülü fontsuz, Kindle gece modu uyumlu).
