# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, taranmış veya dijital Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda rahatça okunabilen **EPUB** kitaplarına çevirir.

Bu kılavuzda programın kurulumundan kitabınızı Kindle'a veya telefonunuza göndermeye kadar tüm adımlar sade bir dille anlatılır.

---

## 1. Kurulum

Program için bilgisayarınıza Python, Tesseract veya başka bir ek yazılım kurmanız gerekmez. Gerekli her şey kurulum paketinin içindedir.

### Kolay kurulum (önerilen)

1. Size gönderilen **`EPUBArchiver-Kurulum-X.Y.Z.exe`** dosyasına çift tıklayın.
2. Türkçe kurulum ekranında **İleri** diyerek ilerleyin.
   - Yönetici izni (şifre) gerektirmez; program kullanıcı klasörünüze kurulur.
   - İsterseniz **Masaüstü simgesi oluştur** seçeneğini işaretli bırakın.
3. Kurulum bitince **Başlat** menüsünde **EPUBArchiver** ve **Kullanım Kılavuzu** kısayolları oluşur.
4. Eski bir sürümün üzerine kurduğunuzda kayıtlı projeleriniz, ayarlarınız ve terim sözlüğünüz olduğu gibi korunur.

### Taşınabilir klasör (`.zip`) ile çalıştırma

Kurulum programı yerine `.zip` paketi aldıysanız:

1. `EPUBArchiver-X.Y.Z-windows.zip` dosyasına sağ tıklayıp **Tümünü Ayıkla…** deyin.
2. Çıkan **`EPUBArchiver`** klasörünü kalıcı bir yere (örneğin `Belgeler` veya `Masaüstü`) taşıyın. Programı doğrudan `.zip` içinden açmayın.
3. Klasördeki **`EPUBArchiver.exe`** dosyasına çift tıklayın.

[Görsel: EPUBArchiver kurulum ekranı ve EPUBArchiver.exe kısayolu]

### "Windows bilgisayarınızı korudu" uyarısı çıkarsa

Program ticari bir şirket imzası taşımadığı için Windows ilk açılışta mavi bir güvenlik uyarısı gösterebilir. Bu normaldir:

1. Uyarı penceresinde sol taraftaki **Ek bilgi** yazısına tıklayın.
2. Altta açılan **Yine de çalıştır** düğmesine basın.

[Görsel: Windows SmartScreen ekranında Ek bilgi ve Yine de çalıştır düğmeleri]

### Antivirüs programı uyarı verirse

Bazı antivirüs programları (Windows Defender, Avast, Kaspersky vb.) yeni paketlenmiş masaüstü programlarını yanlışlıkla şüpheli görebilir.

1. Antivirüs uyarısında **İzin ver** veya **Dışlamalara ekle** seçeneğini kullanın.
2. Dosya karantinaya alındıysa antivirüsün **Karantina** bölümünden `EPUBArchiver.exe` dosyasını geri yükleyin ve `EPUBArchiver` klasörünü güvenli klasör olarak ekleyin.

---

## 2. İlk Kitabınızı Çevirme

### PDF dosyasını açma

1. Üst menüden **Dosya › PDF Aç…** (`Ctrl+O`) seçin.
2. Çevirmek istediğiniz roman PDF'ini seçip **Aç** deyin.
3. Program, PDF'in bulunduğu klasöre aynı adda bir **`.epubproje.json`** dosyası oluşturur.
   - Tüm taramalarınız ve düzeltmeleriniz bu proje dosyasına kaydedilir.
   - Orijinal PDF dosyanız hiçbir zaman değiştirilmez.
   - Çift sayfa taranmış (yatay) PDF'ler otomatik olarak **sol** ve **sağ** sayfa diye ikiye ayrılır.

[Görsel: Ana pencere — solda Sayfalar listesi, ortada PDF görüntüsü, sağda okunan metin ve Bölümler listesi]

### Kitabı tarama ve ilerlemeyi izleme

1. Kitabın tamamını taramak için **İşlem › Tümünü Tara** (`Ctrl+Shift+T`) seçin.
2. Yalnızca denemek için birkaç sayfa taramak isterseniz, soldaki **Sayfalar** listesinden sayfaları seçip **İşlem › Seçili Sayfaları Tara** (`Ctrl+T`) deyin.
3. Alt çubukta kaç sayfanın tarandığını görebilirsiniz (örneğin `45/432`).
4. Tarama bitince program bölüm başlıklarını kendiliğinden bulur ve sağdaki **Bölümler** listesine ekler.

### Taramayı durdurma (iptal)

Uzun bir kitabı tek seferde bitirmek zorunda değilsiniz:

1. Sağ alttaki **İptal** düğmesine basın veya klavyeden **`Esc`** tuşuna basın.
2. O ana kadar taranan tüm sayfalar otomatik kaydedilir.
3. Daha sonra tekrar **İşlem › Tümünü Tara** (`Ctrl+Shift+T`) dediğinizde yalnızca taranmamış sayfalar taranır.

### Kaydetme ve kaldığınız yerden devam etme

- Program çalışırken 2 dakikada bir otomatik kayıt yapar.
- İstediğiniz zaman **Dosya › Kaydet** (`Ctrl+S`) ile elle kaydedebilirsiniz.
- Farklı bir adla yedek almak için **Dosya › Farklı Kaydet…** (`Ctrl+Shift+S`) kullanın.
- Programı kapatıp yeniden açtığınızda son çalıştığınız kitap kendiliğinden açılır.
- Başka bir yarım kalmış kitaba geçmek için **Dosya › Proje Aç…** (`Ctrl+Shift+O`) veya **Dosya › Son Açılanlar** menüsünü kullanın.

### Sayfalar arasında hızlı gezinme

- **`PgUp` / `PgDown`:** Önceki / sonraki sayfa
- **`Ctrl+G`:** Sayfa numarası yazıp doğrudan o sayfaya gitme
- **`Ctrl + fare tekerleği`:** Yakınlaştırma / uzaklaştırma
- **`Ctrl+0`:** Sayfaya sığdır · **`Ctrl+9`:** Genişliğe sığdır
- **Sayfa listesindeki işaretler:** `○` taranmadı · `●` tarandı · `★` gözden geçirildi (`Ctrl+R`) · `⚠` taranamadı

---

## 3. Okuma Alanı (ROI)

Bazı taranmış kitaplarda sayfa kenarlarında siyah gölgeler, parmak izleri, cilt kıvrımları veya gereksiz kenar yazıları bulunur. **Okuma alanı**, programa *"yalnızca bu çerçevenin içini oku, dışını yok say"* demenin yoludur.

### Okuma alanı çizme

1. Ortadaki sayfa görüntüsünün üzerinde, metnin başladığı köşeden fareyle **basılı tutup sürükleyerek** metni kapsayan bir çerçeve çizin.
2. Çerçevenin içinde yalnızca kitap metni kalmalıdır; kenar gölgeleri dışarıda bırakılır.

[Görsel: Sayfa üzerinde kesikli çizgiyle çizilmiş okuma alanı çerçevesi]

### Tüm sayfalara uygulama ve kaldırma

1. Çizdiğiniz çerçeveyi kitabın aynı türdeki (tek sayfa, sol sayfa veya sağ sayfa) tüm sayfalarına uygulamak için **İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula** seçin.
2. Çift sayfa taranmış kitaplarda bir **sol** sayfa için, bir de **sağ** sayfa için çerçeve çizip her ikisini ayrı ayrı uygulamanız yeterlidir.
3. Bir sayfadaki çerçeveyi kaldırmak için **İşlem › Okuma Alanını Kaldır** seçin.
4. Önceden taranmış sayfaları yeni okuma alanıyla tekrar okutmak için o sayfaları seçip **İşlem › Seçili Sayfaları Yeniden Tara** deyin.

> **Not:** `★` (Gözden Geçirildi) işaretli sayfalara yeniden taramada dokunulmaz.

---

## 4. Elle Düzeltmeler

Program metni büyük ölçüde doğru okur; ancak bazı sayfalarda bölüm başlığı kaçabilir, paragraf bölünebilir veya bir kelime yanlış okunabilir. Bu bölümdeki araçlarla bunları kolayca düzeltebilirsiniz.

### 4.1. Bölüm başlıklarını düzeltme

Tarama bitince bulunan tüm bölümler sağdaki **Bölümler** panelinde listelenir. Bir bölüme tıkladığınızda doğrudan o sayfaya gidersiniz.

Kitabın başında veya sonunda bir **İçindekiler** sayfası varsa program bulduğu bölümleri otomatik olarak içindekilerle karşılaştırır. Sayılar uyuşmazsa alt çubukta *"İçindekilerde X bölüm var, Y bulundu"* uyarısı görünür ve **Bölümler** listesinde:
- **`⚠`** işareti: İçindekilerde görünmeyen (fazla bulunmuş olabilecek) bölümü,
- **`✗ [Eksik]`** satırı: İçindekilerde olup kitapta bulunamayan bölümü gösterir.

**Eksik bir bölüm başlığı eklemek veya yanlış başlığı düzeltmek için:**

1. Sayfa görüntüsünde ilgili satırın üzerine **sağ tıklayın**.
2. Açılan menüden satırın doğru rolünü seçin:
   - **Bölüm Başlığı** (yeni bölüm başlatır)
   - **Gövde** (yanlışlıkla başlık sanılmış normal metin satırı)
   - **Üstbilgi / Altbilgi / Sayfa Numarası** (metne girmemesi gereken kenar yazıları)
   - **Sahne Ayracı** (`* * *` gibi sahne geçişleri)
   - **Büyük İlk Harf** (bölüm başındaki büyük süslü harf)
   - **Süs Çizgisi** (bölüm başındaki dekoratif çizgilerin yanlış okunmuş izleri)
3. Rolü elle değiştirdiğiniz sayfa otomatik olarak `★` **Gözden Geçirildi** işaretlenir; otomatik analiz daha sonra bu sayfadaki seçiminizi bozmaz.
4. Sağdaki **Bölümler** listesini güncellemek için **Kitap › Bölümleri Yeniden Bul** (`F5`) seçin.

[Görsel: Sayfada bir satıra sağ tıklandığında açılan rol seçme menüsü]

### 4.2. Paragraf başlarını düzeltme (`Ctrl+Tık`)

İki paragraf birbirine yapışmışsa veya tek bir paragraf yanlışlıkla ikiye bölünmüşse:

1. Sayfa görüntüsünde ilgili satırın üzerine **`Ctrl` tuşuna basılı tutarak sol tıklayın**.
2. Her tıklama üç durum arasında sırayla geçer:
   - **Otomatik:** Program satır başı girintisine göre kendisi karar verir.
   - **Yeni paragraf (`¶`):** Bu satır her zaman yeni paragraf başlatır.
   - **Öncekiyle birleştir (`↤`):** Bu satır önceki satırın devamı sayılır.

[Görsel: Ctrl+Tık ile ¶ ve ↤ işaretlenmiş satırlar]

### 4.3. Yanlış okunan tek kelimeleri bulma ve düzeltme

Program emin olamadığı kelimeleri sayfada **kırmızı çerçeve** ile gösterir.

1. Kitaptaki şüpheli kelimeler arasında sırayla gezmek için **`F3`** (menü: **Düzen › Sonraki Şüpheli Kelime**) tuşuna basın.
2. Bir önceki şüpheli kelimeye dönmek için **`Shift+F3`** (menü: **Düzen › Önceki Şüpheli Kelime**) tuşuna basın.
3. Seçili kelime sarı çerçeveyle vurgulanır ve ekran o kelimeye odaklanır.
4. Düzeltmek için kelimenin üzerine **çift tıklayın** (veya **sağ tık › Kelimeyi Düzenle…** seçin).
5. Açılan kutuya doğru yazımı yazıp **Tamam** deyin.
   - Elle düzelttiğiniz kelimeler bir daha `F3` listesine takılmaz.

[Görsel: F3 ile sarı çerçeveli seçili kelime ve Kelimeyi Düzenle penceresi]

### 4.4. Kitap boyu tekrar eden hataları tek seferde düzeltme

Aynı hata kitabın birçok yerinde geçiyorsa üç aracınız vardır:

#### A) Bul / Değiştir (`Ctrl+F` veya `Ctrl+H`)

1. **Düzen › Bul / Değiştir…** (`Ctrl+F` veya `Ctrl+H`) penceresini açın.
2. **Ara** kutusuna yanlış kelimeyi, **Değiştir** kutusuna doğrusunu yazın.
3. Tek tek bakarak değiştirmek için **Sonrakini Bul** → **Değiştir**, kitabın tamamında değiştirmek için **Tümünü Değiştir** düğmesine basın.
4. Türkçe `ı/İ` harfleri doğru eşleşir. Yalnızca tam kelimeleri eşleştirmek için **Tam kelime** kutusunu işaretleyin.

[Görsel: Bul / Değiştir penceresi]

#### B) Terim Sözlüğü (tüm kitaplarınızda geçerli)

Bir özel ad veya yabancı kelime sürekli yanlış okunuyorsa (örneğin `Rogue` yerine `Roque`):

1. **Hızlı yol:** Sayfada yanlış okunan kelimenin üzerine **sağ tıklayın** ve **“… Sözlüğe Ekle…”** seçin.
2. **Tam liste:** Üst menüden **Kitap › Terim Sözlüğü…** penceresini açın.
3. **Doğru yazım** ve **Yanlış okunuşlar** sütunlarını doldurun.
4. **Benzer okunuşları da düzelt** seçeneği açıkken, benzer harf karışıklıkları ve kesmeli ekler (`Rogue’un → Roque’un`) de kendiliğinden düzelir.
5. **Kaydet ve Uygula** dediğinizde yeniden tarama gerekmeden kitabın tüm taranmış sayfaları güncellenir.
   - Sözlüğünüz bilgisayarınızda saklanır; program güncellense bile silinmez.

#### C) Karakter Adları Listesi (yalnızca bu kitaba özel)

Kitapta çok sayıda yabancı karakter veya yer adı varsa:

1. **Kitap › Karakter Adları…** penceresini açın.
2. Kitabın başında bir karakter listesi (*Dramatis Personae* / *Karakterler*) varsa **Ön Maddeden Otomatik Çıkar** düğmesine basın; program adları kendiliğinden toplar.
3. Listeye **Yeni Ad** ile kendi adlarınızı da ekleyebilir, yanlış olanları silebilirsiniz.
4. **Kaydet ve Kitaba Uygula** deyin. Program arka planda tüm kitabı tarar; listedeki bir addan tek harf farklı olan yanlış okumaları düzeltir ve gözünüzle kontrol edebilmeniz için onları şüpheli (kırmızı çerçeveli) işaretler.

[Görsel: Karakter Adları penceresi ve Ön Maddeden Otomatik Çıkar düğmesi]

### 4.5. Geri Alma ve Yineleme

Yanlış bir düzenleme yaptığınızda:

- **Geri Al:** **`Ctrl+Z`** (menü: **Düzen › Geri Al**)
- **Yinele:** **`Ctrl+Y`** veya **`Ctrl+Shift+Z`** (menü: **Düzen › Yinele**)

Kelime düzenleme, toplu değiştirme ("Tümünü Değiştir" tek adımda geri alınır), paragraf işareti, satır rolü ve okuma alanı değişikliklerinin tamamı geri alınabilir.

---

## 5. İtalik ve Kalın Stil Onayı

Taranmış PDF'lerde italik (eğik) ve kalın kelimeler otomatik olarak tanınmaz; bunun için stil taraması çalıştırılır ve son kararı siz verirsiniz.

1. Üst menüden **İşlem › Global Style Scan (Stil Taraması)…** seçin.
2. Program tüm taranmış sayfalardaki olası italik ve kalın öbekleri bulur ve tarama bitince **Stil İnceleme** penceresini açar.
   - Pencereyi daha sonra tekrar açmak için **İşlem › Stilleri İncele…** kullanabilirsiniz.
3. Pencerenin solunda kelimenin **2× büyütülmüş** PDF görüntüsü, sağında ise metin, stil türü ve geçtiği satır görünür.
4. Klavyeyle çok hızlı karar verebilirsiniz:
   - **`Enter`:** **Onayla** (EPUB'da italik veya kalın görünür)
   - **`Del`:** **Reddet** (EPUB'da normal düz metin kalır)
   - **`Boşluk (Space)`:** **Atla** (sonra karar vermek için geçer)
   - **Tümünü Onayla:** Kalan öbeklerin hepsini tek seferde onaylar.

[Görsel: Stil İnceleme penceresi — solda 2× kırpıntı, sağda bağlam ve Onayla/Reddet/Atla düğmeleri]

> **Önemli:** Yalnızca **Onayla** dediğiniz ifadeler EPUB'da italik veya kalın olur. Reddedilenler ve atlananlar düz metin olarak çıkar.

---

## 6. EPUB Dışa Aktarma, Telefon ve Kindle

### Kitap bilgilerini ve kapağı ayarlama (isteğe bağlı)

- **Kitap › Kitap Bilgileri…:** Kitap adı, yazar adı ve dili kontrol edin.
- **Kitap › Kapak…:** PDF'in hangi sayfasının kapak olacağını seçin (genellikle 1. sayfa).
- **Kitap › Ön Maddeyi EPUB'a Ekle:** İlk bölümden önceki sayfalar (iç kapak, künye, ithaf, karakter listesi) varsayılan olarak EPUB'a eklenmez. Bunları da kitapta görmek isterseniz bu seçeneği işaretleyin.

### EPUB dosyası oluşturma

1. **Dosya › EPUB Dışa Aktar…** (`Ctrl+E`) seçin.
2. EPUB dosyasının nereye ve hangi adla kaydedileceğini seçip **Kaydet** deyin.
3. Henüz taranmamış sayfalar varsa program sorar:
   - **Tara ve Aktar:** Önce eksik sayfaları tarar, bitince EPUB'ı kendiliğinden kaydeder.
   - **Yalnız Taranmışları Aktar:** Yalnızca o ana kadar taranmış sayfalardan EPUB üretir.
4. İşlem bitince açılan pencerede **Klasörü Aç** düğmesiyle EPUB dosyanızın bulunduğu klasörü hemen açabilirsiniz.

[Görsel: EPUB hazır penceresi ve Klasörü Aç düğmesi]

### Telefona aktarma

- Oluşan `.epub` dosyasını telefonunuza USB kablosu, e-posta, WhatsApp/Telegram (Kendime Notlar) veya Google Drive/iCloud üzerinden gönderin.
- **iPhone / iPad:** Dosyaya dokunup **Paylaş › Kitaplar (Apple Books)** seçin.
- **Android:** **Google Play Kitaplar**, **ReadEra**, **Moon+ Reader** veya **Lithium** uygulamasıyla açın.

### Kindle'a "Send to Kindle" ile gönderme

EPUBArchiver'ın ürettiği EPUB dosyaları Kindle için özel olarak hazırlanır (gece modu uyumlu, sade biçim, sorunlu karakterler temizlenmiş).

1. Tarayıcınızdan **https://www.amazon.com/sendtokindle** sayfasına gidin ve Amazon hesabınızla giriş yapın.
2. `.epub` dosyanızı sayfadaki alana sürükleyip bırakın (veya **Select files from device** ile seçin).
3. Kitap adı ve yazar bilgisini kontrol edip **Send** düğmesine basın.
4. Birkaç dakika içinde kitabınız Wi-Fi bağlı Kindle cihazınızda ve telefonunuzdaki Kindle uygulamasında görünür.

*(Alternatif olarak Amazon hesabınızdaki **@kindle.com** adresinize `.epub` dosyasını e-posta eki olarak da gönderebilirsiniz.)*

---

## 7. Sorun Olunca: Hata Bildir

Bir sayfada metin bozuk çıkıyorsa, bölüm yanlış bölünüyorsa veya program hata veriyorsa durumu geliştiriciye kolayca bildirebilirsiniz:

1. Mümkünse sorunun yaşandığı **sayfayı ekranda açık** bırakın.
2. Üst menüden **Yardım › Hata Bildir…** seçin.
3. **Hata açıklaması** kutusuna ne yaparken ne olduğunu kısaca yazın (örneğin *"142. sayfada bölüm başlığı görünmüyor"* veya *"EPUB dışa aktarırken hata verdi"*).
4. **Mevcut sayfa ve komşu sayfaların görüntülerini ekle** kutusunu işaretli bırakın (sorunlu sayfanın bir önceki ve bir sonraki sayfası da otomatik eklenir).
5. Bölüm tespitiyle ilgili bir sorun bildiriyorsanız **İçindekiler sayfasını da ekle** kutusunu işaretleyip içindekiler sayfa numarasını kontrol edin.
6. **Rapor Paketi Kaydet…** düğmesine basıp oluşan `EPUBArchiver-hata-raporu-….zip` dosyasını kaydedin.
7. Kaydedilen `.zip` dosyasını geliştiriciye (bana) gönderin.

[Görsel: Hata Bildir penceresi]

> **Gizlilik notu:** PDF dosyanızın kendisi hata paketine **hiçbir zaman** eklenmez. Pakete yalnızca açıklamınız, program günlükleri ve seçtiyseniz sorunlu sayfa ile komşu/içindekiler sayfa görüntüleri girer.

---

## 8. Programı Güncelleme

### Otomatik güncelleme (önerilen)

Program açıldığında günde en fazla bir kez yeni sürüm olup olmadığını kendiliğinden kontrol eder (internet yoksa sessizce geçer, hata göstermez).

1. Yeni bir sürüm bulunduğunda değişiklik notlarıyla birlikte **"Yeni sürüm var… Güncellensin mi?"** penceresi açılır.
2. **Güncelle** dediğinizde program küçük güncelleme paketini indirir, `SHA-256` ile doğrular, kurar ve yeni sürümle yeniden başlar.
3. Yeni sürüm için tam kurulum programı gerekiyorsa doğrudan indirme sayfası bağlantısı sunulur.
4. Otomatik kontrolü kapatmak isterseniz **Ayarlar › Tercihler…** penceresindeki **Açılışta yeni sürüm kontrolü yap** kutusunun işaretini kaldırın.

### Elle güncelleme (`app-X.Y.Z.zip`)

İnternetsiz ortamda veya size doğrudan dosya gönderildiğinde:

1. Size gönderilen **`app-X.Y.Z.zip`** dosyasını (ve varsa yanındaki **`.sha256`** dosyasını) aynı klasöre kaydedin.
2. EPUBArchiver içinde **Yardım › Güncelleme Yükle…** seçin.
3. **Gözat…** düğmesiyle `app-X.Y.Z.zip` dosyasını seçin.
   - Yanında `.sha256` dosyası varsa otomatik olarak okunur ve dosya doğrulanır.
   - Alttaki kutuda yeni sürümde nelerin değiştiğini görebilirsiniz.
4. **Yükle ve Yeniden Başlat** düğmesine basın.
5. Program kapanıp yeni sürümle kendiliğinden açılır.

[Görsel: Güncelleme Yükle penceresi]

> **Güvenlik:** Yeni sürümde beklenmeyen bir açılış hatası olursa program otomatik olarak bir önceki çalışan sürüme geri döner. Projeleriniz, ayarlarınız ve terim sözlüğünüz güncellemelerden etkilenmez.
>
> **Not:** Ekranda *"Bu güncelleme için tam paket gerekli"* uyarısı çıkarsa yeni sürüm büyük bir çalışma ortamı güncellemesi içeriyor demektir; o durumda yeni `EPUBArchiver-Kurulum-X.Y.Z.exe` kurulum programını indirip çalıştırmanız yeterlidir.

---

## 9. Sık Sorulan Sorular

### Bölüm sayısı yanlış veya bazı bölümler eksik
1. Sağdaki **Bölümler** listesine bakıp eksik veya fazladan eklenmiş bölümleri bulun.
2. O sayfaya gidin, başlık satırına **sağ tıklayıp** doğru rolü (**Bölüm Başlığı** veya **Gövde**) seçin.
3. **Kitap › Bölümleri Yeniden Bul** (`F5`) ile listeyi yenileyin.
4. Sorunlu bir örnek varsa o sayfadayken **Yardım › Hata Bildir…** ile rapor gönderin.

### Sayfa üstbilgisi veya sayfa numarası metnin içine karışmış
1. İlgili sayfada üstbilgi satırına **sağ tıklayıp** **Üstbilgi** (veya **Sayfa Numarası**) seçin.
2. Sorun kitabın birçok sayfasında tekrar ediyorsa, üstbilgiyi dışarıda bırakacak şekilde bir **Okuma Alanı (ROI)** çizin, **İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula** deyin ve etkilenen sayfaları yeniden tarayın.

### Türkçe harf veya özel ad hataları çıkıyor
- Tekil hatalar için **`F3`** ile şüpheli kelimeleri gezip çift tıklayarak düzeltin.
- Tekrar eden özel adlar için kelimeye **sağ tık › Sözlüğe Ekle…** veya **Kitap › Karakter Adları…** kullanın.
- Hata çok fazlaysa PDF'in taranma kalitesi düşük olabilir; **Ayarlar › Tercihler…** menüsünden ayarları kontrol edin veya bir örnek sayfa için **Hata Bildir** gönderin.

### Tarama yavaş ilerliyor
- Taranmış bir roman sayfasını okumak bilgisayarın hızına göre sayfa başına yaklaşık **1–3 saniye** sürer (500 sayfalık bir kitap ~10–15 dakika).
- Tarama sırasında diğer işlerinize devam edebilirsiniz; program donmaz.
- Bilgisayarınız çok zorlanıyorsa **Ayarlar › Tercihler…** penceresinden **Paralel iş sayısı** değerini azaltabilirsiniz (örneğin `2`).
- Yarım bırakmak isterseniz **`Esc`** ile iptal edebilirsiniz; taranan sayfalar kaybolmaz.

### Program hiç açılmıyor
1. Programı `.zip` dosyasının içinden değil, klasöre çıkardıktan sonra çalıştırdığınızdan emin olun.
2. Antivirüs programınızın `EPUBArchiver.exe` dosyasını karantinaya alıp almadığını kontrol edin.
3. Program açılıp hemen kapanıyorsa **Dosya Gezgini** adres çubuğuna `%LOCALAPPDATA%\EPUBArchiver\logs` yazıp `Enter`'a basın; içindeki `app.log` ve varsa `crash.log` dosyalarını geliştiriciye gönderin.
