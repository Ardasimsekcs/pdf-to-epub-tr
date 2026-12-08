# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, taranmış veya metin tabanlı Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda rahatça okunabilen **EPUB** kitaplarına dönüştürür.

---

## Hızlı Başlangıç (6 Adımda Kitabınız Hazır)

1. **Kurun:** Size verilen kurulum programına (`EPUBArchiver-Kurulum-….exe`) çift tıklayın ve **İleri** diyerek kurulumu tamamlayın. *(Yönetici şifresi istemez. Mavi Windows uyarısı çıkarsa **Ek bilgi › Yine de çalıştır** deyin.)*
2. **PDF açın:** Programı ilk açtığınızda kısa bir **Hızlı Başlangıç** karşılama penceresi açılır (isterseniz *"Bu pencereyi bir daha gösterme"* ile kapatabilirsiniz). Ardından araç çubuğundan veya **Dosya › PDF Aç…** (`Ctrl+O`) ile roman PDF'inizi seçin.
3. **Tarayın:** **İşlem › Tümünü Tara** (`Ctrl+Shift+T`) deyin. Tarama bitince bölümler ve italik/kalın yazılar otomatik bulunur. İsterseniz yarıda **İptal** (`Esc`) edip daha sonra kaldığınız yerden devam edebilirsiniz.
4. **Kontrol edin:** Sağdaki **Bölümler** listesine göz atın. Gerekirse yanlış kelimeleri **`F3`** ile gezip çift tıklayarak düzeltin.
5. **İtalik ve kalınları onaylayın:** Üst araç çubuğundaki **Stilleri İncele** düğmesine (bekleyen sayı rozetiyle görünür) tıklayıp **Enter** / **Del** / **Boşluk** tuşlarıyla eğik ve kalın yazıları hızla onaylayın.
6. **EPUB oluşturun ve gönderin:** **Dosya › EPUB Dışa Aktar…** (`Ctrl+E`) ile kitabınızı kaydedin (onay bekleyen stil varsa program hatırlatır), ardından **https://www.amazon.com/sendtokindle** sayfasına sürükleyip Kindle'ınıza gönderin.

---

## 1. Kurulum

Bilgisayarınıza başka hiçbir ek program kurmanız gerekmez; gereken her şey paketin içindedir.

### Kurulum programı (önerilen)

1. **`EPUBArchiver-Kurulum-….exe`** dosyasına çift tıklayın.
2. Türkçe kurulum ekranında **İleri** diyerek ilerleyin.
   - Yönetici izni gerektirmez; program kullanıcı klasörünüze kurulur.
   - İsterseniz **Masaüstü simgesi oluştur** kutusunu işaretli bırakın.
3. Kurulum bitince **Başlat** menüsünde **EPUBArchiver** ve **Kullanım Kılavuzu** kısayolları oluşur.
4. Eski sürümün üzerine yeni sürüm kurduğunuzda kayıtlı projeleriniz, ayarlarınız ve sözlükleriniz olduğu gibi korunur.

[Görsel: EPUBArchiver Türkçe kurulum sihirbazı ekranı]

### "Windows bilgisayarınızı korudu" uyarısı çıkarsa

Program büyük bir yazılım şirketi imzası taşımadığı için Windows ilk açılışta mavi bir uyarı gösterebilir. Bu normaldir:

1. Uyarı penceresinde **Ek bilgi** yazısına tıklayın.
2. Altta açılan **Yine de çalıştır** düğmesine basın.

[Görsel: Windows SmartScreen ekranında Ek bilgi ve Yine de çalıştır düğmeleri]

### Antivirüs programı uyarı verirse

Bazı antivirüs programları yeni paketlenmiş masaüstü uygulamalarını yanlışlıkla şüpheli görebilir.

1. Uyarı penceresinde **İzin ver** veya **Dışlamalara ekle** seçeneğini kullanın.
2. Dosya karantinaya alındıysa antivirüsün **Karantina** bölümünden `EPUBArchiver.exe` dosyasını geri yükleyip kurulum klasörünü güvenli olarak ekleyin.

---

## 2. İlk Kitabınızı Çevirme

### PDF dosyasını açma

1. Üst menüden **Dosya › PDF Aç…** (`Ctrl+O`) seçin ve roman PDF'inizi açın.
2. Program, PDF'in yanına aynı adda bir **proje dosyası** oluşturur. Tüm taramalarınız ve düzeltmeleriniz burada saklanır; orijinal PDF dosyanıza hiç dokunulmaz.
3. Yatay ve çift sayfa taranmış kitaplar kendiliğinden **sol** ve **sağ** sayfa diye ikiye ayrılır.

![EPUBArchiver ana penceresi: solda Sayfalar listesi, ortada sayfa görüntüsü, sağda metin önizlemesi ve Bölümler listesi](docs/img/kilavuz/ana_pencere.png)

### Kitabı tarama ve ilerlemeyi izleme

1. Kitabın tamamını taramak için **İşlem › Tümünü Tara** (`Ctrl+Shift+T`) seçin.
2. Önce birkaç sayfa denemek isterseniz soldaki **Sayfalar** listesinden sayfaları seçip **İşlem › Seçili Sayfaları Tara** (`Ctrl+T`) deyin.
3. Alt çubukta kaç sayfanın tarandığını görebilirsiniz. Tarama sırasında program donmaz.
4. Tarama bitince bölüm başlıkları otomatik bulunur ve sağdaki **Bölümler** listesine eklenir.

### Taramayı durdurma (iptal)

1. Sağ alttaki **İptal** düğmesine veya **`Esc`** tuşuna basın.
2. O ana kadar taranan tüm sayfalar otomatik kaydedilir.
3. Daha sonra tekrar **İşlem › Tümünü Tara** (`Ctrl+Shift+T`) dediğinizde yalnızca taranmamış sayfalar okunur.

### Kaydetme ve kaldığınız yerden açma

- Program çalışırken 2 dakikada bir otomatik kayıt yapar.
- İstediğiniz zaman **Dosya › Kaydet** (`Ctrl+S`) ile kaydedebilirsiniz.
- Programı kapatıp yeniden açtığınızda son çalıştığınız kitap kaldığınız sayfadan kendiliğinden açılır. Başka bir projeyi **Dosya › Proje Aç…** (`Ctrl+Shift+O`) veya **Dosya › Son Açılanlar** üzerinden açabilirsiniz.

---

## 3. Okuma Alanı Seçimi

Bazı taranmış kitaplarda sayfa kenarlarında koyu gölgeler, parmak izleri veya metne karışan üstbilgiler olabilir. Yalnızca temiz metin bölgesini okutmak için okuma alanı çizebilirsiniz:

1. Ortadaki sayfa görüntüsünde metnin etrafını fareyle **sürükleyip bırakarak** mavi bir dikdörtgen çizin.
2. Çizdiğiniz alanı kitabın aynı türdeki tüm sayfalarına (örneğin tüm sol sayfalara veya tüm tek sayfalara) yaymak için **İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula** seçin.
3. Etkilenen sayfaları **İşlem › Seçili Sayfaları Yeniden Tara** ile yeniden tarayın.
4. Okuma alanını kaldırmak için **İşlem › Okuma Alanını Kaldır** seçin.

---

## 4. Elle Düzeltmeler

Program kitabın neredeyse tamamını kendiliğinden doğru okur; kalan ufak pürüzleri aşağıdaki araçlarla hızla düzeltebilirsiniz.

### Bölüm başlıklarını düzenleme

- **Sayfa üzerinde:** Bir satıra **sağ tıklayıp** doğru rolü seçin (**Bölüm Başlığı**, **Gövde**, **Üstbilgi**, **Altbilgi**, **Sayfa Numarası**, **Sahne Ayracı**, **Büyük İlk Harf**).
  - Rolünü elle değiştirdiğiniz sayfa otomatik olarak **★ Gözden Geçirildi** işaretlenir; sonraki analizler sizin düzeltmenizi bozmaz.
  - Değişiklikten sonra **Kitap › Bölümleri Yeniden Bul** (`F5`) ile listeyi yenileyin.
- **Bölümler listesinde:**
  - Bir bölüme tıklayınca o sayfaya gider; **çift tıklayarak** veya **Ad** düğmesiyle bölüm adını doğrudan değiştirebilirsiniz.
  - **+ Ekle** o an açık sayfaya yeni bölüm ekler, **Kısım/Bölüm** düzeyini değiştirir, **Sil** bölümü listeden çıkarır.
  - Başında **`?`** olan satırlar (örneğin `? Bölüm 12 ?`) resimli/süslü başlıklarda adın okunamadığını gösterir; çift tıklayıp adını yazabilirsiniz.
- **İçindekiler uyarısı:** Kitapta içindekiler sayfası varsa program bulduğu bölümleri içindekilerle karşılaştırır. Uyuşmazlık varsa **`⚠`** (fazla bulunmuş olabilir) veya **`✗ [Eksik]`** (bulunamadı) işaretiyle gösterir.

### Paragraf başlarını düzeltme (`Ctrl+Tık`)

- İki paragraf yanlışlıkla birleşmişse veya tek bir paragraf ortadan bölünmüşse, ortadaki sayfa görüntüsünde ilgili satıra **`Ctrl` tuşunu basılı tutarak tıklayın**.
- Her tıklama satırı şu üç durum arasında değiştirir: **Otomatik → Yeni paragraf başlat → Önceki paragrafla birleştir**.

### Yanlış okunan tekil kelimeleri düzeltme

- **`F3`** (sonraki) ve **`Shift+F3`** (önceki) tuşlarıyla programın emin olamadığı kırmızı çerçeveli kelimeler arasında hızla gezinin.
- Hatalı kelimenin üzerine **çift tıklayın** (veya sağ tık › **Kelimeyi Düzenle…**), doğru hâlini yazıp **Tamam** deyin.

### Kitap boyu tekrar eden hataları düzeltme

- **Bul ve Değiştir (`Ctrl+F` / `Ctrl+H`):** **Düzen › Bul ve Değiştir…** ile bir kelimeyi tek tek veya **Tümünü Değiştir** diyerek tüm kitapta bir kerede düzeltebilirsiniz.

![Bul ve Değiştir penceresi](docs/img/kilavuz/bul_degistir.png)

- **İki Katmanlı Terim Sözlüğü (`Kitap › Terim Sözlüğü…`):**
  - Sözlük iki sekmeden oluşur: **Bu kitap** (yalnızca açık kitaba özel kayıtlar) ve **Tüm kitaplar** (her kitapta geçerli genel kayıtlar).
  - Önce **Bu kitap** sözlüğü, sonra **Tüm kitaplar** sözlüğü uygulanır; çakışmada **Bu kitap** kazanır.
  - Sayfada yanlış okunan bir kelimeye **sağ tık › Sözlüğe Ekle…** dediğinizde varsayılan olarak **Bu kitap** sekmesine eklenir (özellikle büyük harfle başlayan karakter/yer adları başka kitapları bozmaması için). Tüm kitaplarda geçerli olmasını isterseniz alttaki kutuyu işaretleyebilirsiniz.
  - Kayıtları **Tüm kitaplara taşı →** ve **← Bu kitaba taşı** düğmeleriyle sekmeler arasında taşıyabilirsiniz. Genel sözlükte özel ad gibi görünen kayıtlar varsa üstte bunları bu kitaba taşımanız için tek tık öneri görünür.
  - **Kaydet ve Uygula** dediğinizde kitabın taranmış tüm sayfalarına yeniden tarama gerekmeden anında uygulanır.

![İki sekmeli Terim Sözlüğü penceresi ve özel ad taşıma önerisi](docs/img/kilavuz/terim_sozlugu.png)

- **Otomatik sözlük önerisi:** Aynı kelime hatasını en az 3 kez ve 2 farklı sayfada elle düzelttiğinizde pencerenin alt durum çubuğunda sizi bölmeyen küçük bir öneri belirir. Tek tıkla **Sözlüğe Ekle** diyerek kitap sözlüğüne ekleyebilir, isterseniz **Tüm kitaplarda geçerli** kutusunu işaretleyebilir veya **`×`** ile kapatabilirsiniz.
- **Karakter Adları (`Kitap › Karakter Adları…`):** Kitaptaki karakter adlarını otomatik çıkarıp tek seferde düzeltebilirsiniz.

### Geri alma ve yineleme

- Yaptığınız tüm kelime, paragraf, bölüm ve okuma alanı değişikliklerini **`Ctrl+Z`** ile geri alabilir, **`Ctrl+Y`** ile yineleyebilirsiniz.

---

## 5. İtalik ve Kalın Yazıları Onaylama

Taranmış romanlarda eğik (italik) ve kalın yazılar, kitap taraması bitince **otomatik olarak** taranır (isterseniz **Ayarlar › Tercihler…** içinden kapatabilirsiniz) ve sizin onayınızla kitaba eklenir:

1. Üst araç çubuğundaki **Stilleri İncele (X)** düğmesine tıklayın (veya istediğiniz zaman **İşlem › İtalik ve Kalınları Tara (Stil Taraması)…** ile yeniden tarayın).
2. **Stilleri İncele** penceresinde solda 2 kat büyütülmüş gerçek sayfa kırpıntısını, sağda metni görürsünüz. Klavyeyle çok hızlı ilerleyebilirsiniz:
   - **`Enter`:** Onayla (EPUB'da italik/kalın görünür)
   - **`Del`:** Reddet (düz metin kalır)
   - **`Boşluk`:** Atla (sonra karar ver)
   - **Tümünü Onayla:** Kalanların hepsini onaylar.
3. Onay bekleyen stiller varken **EPUB Dışa Aktar** derseniz program unutmamanız için önce inceleme seçeneğini sunar.

![Stilleri İncele penceresi](docs/img/kilavuz/stilleri_incele.png)

---

## 6. EPUB Oluşturma, Telefona ve Kindle'a Aktarma

### EPUB dosyası oluşturma

1. İsterseniz **Kitap › Kitap Bilgileri…** ile başlık ve yazar adını, **Kitap › Kapak Sayfası…** ile kapak sayfasını kontrol edin.
2. **Dosya › EPUB Olarak Dışa Aktar…** (`Ctrl+E`) seçin ve kayıt yerini belirleyin.
3. Taranmamış sayfa varsa program önce eksik sayfaları taramak mı yoksa yalnız taranmışları aktarmak mı istediğinizi sorar.
4. İşlem bitince **Klasörü Aç** düğmesiyle oluşan `.epub` dosyasına hemen ulaşabilirsiniz.

### Telefona aktarma

- Oluşan `.epub` dosyasını telefonunuza USB kablosu, e-posta, WhatsApp/Telegram veya bulut klasörüyle gönderin.
- **iPhone / iPad:** Dosyaya dokunup **Paylaş › Kitaplar** seçin.
- **Android:** **Google Play Kitaplar**, **ReadEra**, **Moon+ Reader** veya **Lithium** uygulamasıyla açın.

### Kindle'a "Send to Kindle" ile gönderme

1. Tarayıcınızda **https://www.amazon.com/sendtokindle** sayfasını açıp Amazon hesabınıza giriş yapın.
2. `.epub` dosyanızı sayfaya sürükleyip bırakın.
3. Kitap adı ve yazarı kontrol edip **Send** düğmesine basın.
4. Birkaç dakika içinde kitabınız Kindle'ınızda ve telefonunuzdaki Kindle uygulamasında görünür.

[Görsel: Amazon Send to Kindle web sayfası]

---

## 7. Sorun Olunca: Hata Bildir

Bir sayfada metin bozuk çıkıyorsa, bölüm yanlış bulunmuşsa veya program hata veriyorsa:

1. Sorunun yaşandığı **sayfayı ekranda açık** bırakın.
2. **Yardım › Hata Bildir…** seçin.
3. **Sorun türü** seçin, isterseniz **Yayınevi** yazın ve sorunu kısaca anlatın.
4. **Gönder** düğmesine tıklayın:
   - Sayfa görüntüleri seçiliyse göndermeden önce ayrıca onayınız istenir (*Hayır* derseniz yalnız açıklama ve günlükler gönderilir).
   - İnternet bağlantınız yoksa rapor sıraya alınır ve bağlantı geldiğinde arka planda kendiliğinden gönderilir.
5. İsterseniz **Rapor Paketi Kaydet…** diyerek raporu dosya olarak kaydedip elle de paylaşabilirsiniz.

![Hata Bildir penceresi](docs/img/kilavuz/hata_bildir.png)

> **Gizlilik:** PDF dosyanızın kendisi hiçbir zaman gönderilmez.

---

## 8. Güncellemeler

### Otomatik güncelleme

- Program açıldığında günde en fazla bir kez yeni sürüm olup olmadığını kendiliğinden kontrol eder (internet yoksa sessizce geçer).
- Yeni bir sürüm varsa değişiklik notlarıyla birlikte **"Yeni sürüm var… Güncellensin mi?"** sorusu açılır.
- **Güncelle** dediğinizde güncelleme otomatik indirilir, güvenlik doğrulamasından geçirilir, kurulur ve program yeni sürümle yeniden başlar.
- Büyük bir sürümde yeni kurulum programı gerekiyorsa doğrudan indirme sayfası bağlantısı gösterilir.
- Otomatik kontrolü **Ayarlar › Tercihler…** içinden istediğiniz zaman kapatabilirsiniz.

### Elle güncelleme

İnternetsiz ortamda veya size doğrudan güncelleme dosyaları gönderildiğinde:

1. Size gönderilen **tüm güncelleme dosyalarını aynı klasörde** tutun.
2. **Yardım › Güncelleme Yükle…** seçin.
3. **Gözat…** ile güncelleme dosyasını seçin; program paketi otomatik olarak doğrular ve yenilikleri gösterir.
4. **Yükle ve Yeniden Başlat** düğmesine basın.

![Güncelleme Yükle penceresi](docs/img/kilavuz/guncelleme_yukle.png)

> Yeni sürümde beklenmeyen bir açılış sorunu olursa program kendiliğinden bir önceki çalışan sürüme geri döner. Projeleriniz, ayarlarınız ve sözlükleriniz korunur.

---

## 9. Hangi Veriler Toplanıyor ve Nasıl Kapatılır?

Programı ilk kez açtığınızda sade Türkçe bir **izin penceresi** görünür. Varsayılan seçenek **Hayır, Gönderme**'dir; siz açıkça **İzin Ver** demedikçe hiçbir veri gönderilmez.

![İlk açılış anonim rapor izin penceresi](docs/img/kilavuz/izin_penceresi.png)

- **İzin verirseniz ne gönderilir?**
  - Sizin gönderdiğiniz hata raporları ve onayladığınız çökme günlükleri.
  - Haftada bir, Türkçe metin okuma doğruluğunu iyileştirmek için elle düzelttiğiniz kelime çiftleri.
  - Uygulama sürümü, Windows sürümü ve kişisel bilgi içermeyen rastgele bir kurulum kimliği.
- **Asla gönderilmeyenler:** PDF dosyalarınız, Windows kullanıcı adınız ve kişisel klasör yollarınız hiçbir zaman gönderilmez.
- **Nasıl kapatılır?** İstediğiniz zaman **Ayarlar › Tercihler…** penceresindeki **Anonim hata, çökme ve kelime düzeltme raporu gönderimine izin ver** kutusunun işaretini kaldırabilirsiniz.

![Ayarlar › Tercihler penceresi](docs/img/kilavuz/tercihler.png)

---

## 10. Sık Sorulan Sorular

### Bölüm sayısı yanlış veya bazı bölümler eksik
1. Sağdaki **Bölümler** listesinde eksik veya fazladan eklenmiş satırları bulun.
2. O sayfada başlık satırına **sağ tıklayıp** doğru rolü (**Bölüm Başlığı** veya **Gövde**) seçin veya **Bölümler** panelindeki **+ Ekle / Ad / Sil** düğmelerini kullanın.
3. **Kitap › Bölümleri Yeniden Bul** (`F5`) ile listeyi güncelleyin.

### Üstbilgi veya sayfa numarası metne karışmış
1. İlgili sayfada o satıra **sağ tıklayıp** **Üstbilgi** veya **Sayfa Numarası** seçin.
2. Sorun birçok sayfada tekrar ediyorsa metin bölgesine **Okuma Alanı** çizip **İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula** deyin ve etkilenen sayfaları yeniden tarayın.

### Türkçe harf veya özel ad hataları çıkıyor
- Tekil hatalar için **`F3`** ile şüpheli kelimeleri gezip çift tıklayarak düzeltin.
- Tekrar eden adlar için kelimeye **sağ tık › Sözlüğe Ekle…** veya **Kitap › Karakter Adları…** kullanın.

### Tarama yavaş ilerliyor
- Taranmış bir sayfanın okunması bilgisayarın hızına göre sayfa başına yaklaşık **1–3 saniye** sürer.
- Bilgisayarınız çok zorlanıyorsa **Ayarlar › Tercihler…** içinden **Aynı anda taranan sayfa** sayısını azaltabilirsiniz (örneğin `2`).
- İstediğiniz zaman **`Esc`** ile durdurup daha sonra kaldığınız yerden devam edebilirsiniz.

### Program açılmıyor
1. Programı sıkıştırılmış dosyanın içinden değil, kurulum sonrası **Başlat** menüsünden veya masaüstü kısayolundan açın.
2. Antivirüs karantinasında `EPUBArchiver.exe` olup olmadığını kontrol edin.
3. Açılıp hemen kapanıyorsa **Yardım › Günlük Klasörünü Aç** (veya Dosya Gezgini'nde `%LOCALAPPDATA%\EPUBArchiver\logs`) içindeki günlük dosyalarını geliştiriciye iletin.

---

## Ek: Teknik Bilgiler

Bu bölüm ileri düzey kullanıcılar ve geliştiriciler içindir:

- **Proje ve veri dosyaları:** Proje dosyaları `.epubproje.json` (UTF-8, şema v3) biçiminde PDF'in yanına kaydedilir ve her kayıtta `.bak` yedeği alınır. Kullanıcı ayarları, genel terim sözlüğü (`terim_sozlugu.json`), elle düzeltme günlüğü (`duzeltmeler.jsonl`), günlükler (`logs\app.log`, `logs\crash.log`) ve çevrimdışı rapor kuyruğu (`rapor_kuyrugu\`) `%LOCALAPPDATA%\EPUBArchiver\` altında saklanır.
- **Güncelleme güvenliği:** Küçük güncelleme paketleri (`app-X.Y.Z.zip`) hem `SHA-256` (`.sha256`) hem de programa gömülü açık anahtarla **Ed25519 dijital imzası** (`.sig`) doğrulanarak kurulur; imzasız veya değiştirilmiş paketler reddedilir. Elle güncellemede bu üç dosyanın aynı klasörde bulunması gerekir.
- **Eğitim verisi dışa aktarma:** **Yardım › Eğitim Verisi Dışa Aktar…** menüsü, `★ Gözden Geçirildi` işaretli sayfalardaki satırları `tesstrain` biçiminde (`.png` + `.gt.txt`) dışa aktarır (PDF eklenmez).
- **Hedef format:** EPUB 2.0.1 / XHTML 1.1 (`xml:lang="tr"`, gömülü fontsuz, Kindle gece modu uyumlu).
