# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, taranmış veya metin tabanlı Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda rahatça okunabilen **EPUB** kitaplarına dönüştürür.

---

## Hızlı Başlangıç (4 Adımda Kitabınız Hazır)

Program varsayılan olarak **Basit Mod** ile açılır ve sizi üstteki 4 adımlı çubukla yönlendirir:

1. **PDF Seç:** Başlangıç ekranındaki büyük **PDF Seç** düğmesine tıklayın veya roman PDF'inizi doğrudan pencereye **sürükleyip bırakın**. Daha önce üzerinde çalıştığınız son kitap en üstte **Devam Et** kartıyla görünür.
2. **Tara:** **Kitabı Tara** düğmesine basın. Sayfalar okunur; bölüm başlıkları ve italik/kalın yazılar tarama bitince otomatik bulunur. İstediğiniz zaman **Taramayı Durdur** deyip daha sonra kaldığınız yerden devam edebilirsiniz.
3. **Kontrol Et:** Yalnızca dikkat gerektiren konular kart olarak listelenir (*italik onayları*, *şüpheli bölümler*, *şüpheli kelimeler*). **Metni Düzenle** ile kitabı bölüm bölüm, yanında PDF sayfası görünürken doğrudan düzeltebilir ya da hemen **Atla ve Aktar** diyebilirsiniz.
4. **EPUB'a Aktar:** Kitap adı, yazar ve kayıt yerini kontrol edip **EPUB Oluştur** deyin. İşlem bitince **Klasörü Aç** veya **Kindle'a Nasıl Gönderirim?** düğmelerini kullanın.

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

### "Windows bilgisayarınızı korudu" uyarısı çıkarsa

Program büyük bir yazılım şirketi imzası taşımadığı için Windows ilk açılışta mavi bir uyarı gösterebilir. Bu normaldir:

1. Uyarı penceresinde **Ek bilgi** yazısına tıklayın.
2. Altta açılan **Yine de çalıştır** düğmesine basın.

### Antivirüs programı uyarı verirse

Bazı antivirüs programları yeni paketlenmiş masaüstü uygulamalarını yanlışlıkla şüpheli görebilir.

1. Uyarı penceresinde **İzin ver** veya **Dışlamalara ekle** seçeneğini kullanın.
2. Dosya karantinaya alındıysa antivirüsün **Karantina** bölümünden `EPUBArchiver.exe` dosyasını geri yükleyip kurulum klasörünü güvenli olarak ekleyin.

---

## 2. Başlangıç Ekranı ve 4 Adımlı Basit Mod

### Başlangıç ekranı

Programı açtığınızda karşınıza sade bir **Başlangıç Ekranı** çıkar:

- **Devam Et kartı (en üstte):** Daha önce açtığınız son kitap varsa adı, kaldığınız adım (*Tara*, *Kontrol Et* veya *EPUB'a Aktar*) ve bekleyen iş özetiyle görünür. Tek tıkla doğrudan kaldığınız adıma dönersiniz.
- **PDF Seç ve sürükle-bırak:** Yeni bir roman için **PDF Seç** düğmesine tıklayın veya `.pdf` dosyasını pencerenin herhangi bir yerine sürükleyip bırakın.
- **Son Açılan Kitaplar:** Alttaki listeden önceki projelerinize tek tıkla ulaşabilirsiniz.

![EPUBArchiver Başlangıç Ekranı](docs/img/kilavuz/baslangic_ekrani.png)

> Program, PDF'in yanına aynı adda bir **proje dosyası** (`.epubproje.json`) oluşturur. Tüm taramalarınız ve düzeltmeleriniz burada saklanır; orijinal PDF dosyanıza hiç dokunulmaz. Yatay çift sayfa taramalar kendiliğinden **sol** ve **sağ** sayfa olarak ayrılır.

### Adım 2: Tara

1. **Kitabı Tara** düğmesine basın (kısmen taranmış bir kitapta **Taramaya Devam Et** yazar).
2. Ekranda ilerleme çubuğunu ve **tahmini kalan süreyi** görebilirsiniz.
3. Tarama bitince **bölüm tespiti** ve **italik/kalın taraması** kendiliğinden çalışır, ardından otomatik olarak **Kontrol Et** adımına geçilir.
4. İstediğiniz zaman **Taramayı Durdur** diyebilirsiniz; o ana kadar taranan sayfalar kaydedilir.

### Adım 3: Kontrol Et

Bu ekranda yalnızca yapılacak bir iş varsa ilgili kart görünür:

- **İtalik / kalın onayları:** **İncele** düğmesi **Metin Düzenleyici**yi ilk bekleyen stilde açar; **`Ctrl+Enter`** (onayla), **`Ctrl+Del`** (reddet) ve **`F4`** (sonraki bekleyen) tuşlarıyla metin içinde hızla onaylayın.
- **Bölümler:** Bulunan bölüm sayısını ve varsa şüpheli başlıkları gösterir; **Bölümlere Bak** sizi doğrudan ilgili bölüme götürür.
- **Şüpheli kelimeler:** Programın emin olamadığı kelimeleri **Kontrol Et** ile tek tek inceleyin.
- **Metni Düzenle:** Her zaman görünür; kitabı bölüm bölüm doğrudan düzenlemek için **Metin Düzenleyici**yi açar.
- Hiç kontrol etmek istemiyorsanız alttaki **Atla ve Aktar** düğmesine basarak doğrudan EPUB oluşturabilirsiniz.

![Basit Mod: Tarama ve Kontrol Et adımları](docs/img/kilavuz/basit_mod.png)

---

## 3. Metin Düzenleyici

**Metin Düzenleyici**, kitabınızı EPUB'da çıkacağı hâliyle bölüm bölüm görmenizi ve doğrudan yazarak düzeltmenizi sağlar.

- **Etkileşimli PDF önizlemesi:** Sol tarafta imleciniz hangi kelimedeyse sağ tarafta o kelimenin bulunduğu gerçek PDF sayfası açılır ve kelime sarı çerçeveyle vurgulanır. PDF üzerinde fare tekerleğiyle kaydırabilir (sayfa sonunda bir tekerlek adımı daha verince sonraki sayfaya geçer), **`Ctrl+Tekerlek`** veya köşedeki **`+` / `−` / `Sığdır`** düğmeleriyle yakınlaştırabilir, sürükleyerek kaydırabilir, çift tıkla genişliğe sığdırabilir ve PDF'te bir kelimeye tıklayarak metin imlecini o kelimeye götürebilirsiniz.
- **Yazım düzeltme:** Yanlış okunan kelimeyi doğrudan yazarak düzeltin. Yaptığınız düzeltmeler otomatik olarak öğrenme günlüğüne kaydedilir; sık tekrar eden hatalar için program size tek tıkla sözlüğe ekleme önerir.
- **İtalik, kalın ve kalın-italik:** Kelime veya cümleyi seçip **`Ctrl+I`** (italik) ve/veya **`Ctrl+B`** (kalın) tuşlarına (ya da üstteki **I** / **B** düğmelerine) basın; ikisi birlikte uygulanarak kalın-italik yapılabilir.
- **Metin içinde stil onayı:** Onay bekleyen italik/kalın/kalın-italik stiller kesik alt çizgi ve renkli zeminle, otomatik onaylananlar hafif noktalı alt çizgiyle işaretlenir. Öbeğe atladığınızda ilgili cümle veya replik bütün hâlde seçilir ve sağdaki PDF sayfasında tüm satırları birlikte vurgulanır. Üstteki onay çubuğundan **`Ctrl+Enter`** ile onaylayabilir, **`Ctrl+Del`** ile reddedebilir, **`F4`** ile sonraki bekleyene atlayabilir veya üstteki **Tümünü Onayla** düğmesini kullanabilirsiniz. Aynı cümlede yalnızca bir kısım kelime stilliyse **Cümlenin Tamamını … Yap ve Onayla** düğmesiyle bütün cümleyi tek tıkla tamamlayabilirsiniz.
- **Paragraf bölme ve birleştirme:**
  - Yeni paragraf başlatmak için istediğiniz yerde **`Enter`** tuşuna basın (bekleyen stilli kelimelerde de düz `Enter` paragraf böler).
  - Yanlışlıkla bölünmüş bir paragrafı öncekiyle birleştirmek için paragrafın en başında **`Backspace`** tuşuna basın.
- **Bölüm başlığı ekleme ve ad düzeltme:**
  - Bölüm başlığını düzeltmek için üstteki başlık kutusuna tıklayıp yeni adı yazın.
  - Gövde içinde kaçmış bir başlık satırını bölüm yapmak için imleci o satıra koyup **Bölüm Başlığı Yap** düğmesine basın.
- **Şüpheli kelimeler ve Geri Al:** **`F3`** (veya **Sonraki Şüpheli**) ile düşük güvenli kelimelere atlayın (karakter adları, sözlük terimleri ve kitapta cümle ortasında sık geçen özel adlar kırmızı işaretlenmez). Metin düzenleme ve stil onay/ret kararlarının tümünü **`Ctrl+Z`** / **↶ Geri Al** ile geri alın, **`Ctrl+Y`** / **↷ Yinele** ile yineleyin.

![Metin Düzenleyici: solda düzenlenebilir bölüm metni, sağda vurgulu PDF sayfası](docs/img/kilavuz/metin_duzenleyici.png)

---

## 4. EPUB Oluşturma, Telefona ve Kindle'a Aktarma

### Adım 4: EPUB'a Aktar

1. Kitap adı, yazar ve kayıt yerini kontrol edip **EPUB Oluştur** düğmesine basın. *(Onay bekleyen italik/kalın stiller varsa EPUB'da düz çıkmasını önlemek için önce inceleme hatırlatması gösterilir.)*
2. İşlem tamamlanınca **Kitabınız Hazır!** ekranı açılır:
   - **Klasörü Aç:** Oluşan `.epub` dosyasını Windows Dosya Gezgini'nde doğrudan seçili olarak gösterir.
   - **Kindle'a Nasıl Gönderirim?:** İki adımlık Send to Kindle rehberini ve web bağlantısını açar.

![EPUB aktarımı tamamlandı ekranı](docs/img/kilavuz/aktarim_tamam.png)

### Telefona aktarma

- Oluşan `.epub` dosyasını telefonunuza USB kablosu, e-posta, WhatsApp/Telegram veya bulut klasörüyle gönderin.
- **iPhone / iPad:** Dosyaya dokunup **Paylaş › Kitaplar** seçin.
- **Android:** **Google Play Kitaplar**, **ReadEra**, **Moon+ Reader** veya **Lithium** uygulamasıyla açın.

### Kindle'a "Send to Kindle" ile gönderme

1. Tarayıcınızda **https://www.amazon.com/sendtokindle** sayfasını açıp Amazon hesabınıza giriş yapın.
2. `.epub` dosyanızı sayfaya sürükleyip bırakın.
3. Kitap adı ve yazarı kontrol edip **Send** düğmesine basın.
4. Birkaç dakika içinde kitabınız Kindle'ınızda ve telefonunuzdaki Kindle uygulamasında görünür.

---

## 5. İtalik ve Kalın Yazıları Onaylama

Taranmış romanlarda eğik (italik) ve kalın yazılar, tarama bitince otomatik olarak taranır ve sizin onayınızla kitaba eklenir:

1. **Basit Mod'da (önerilen):** **Kontrol Et** ekranındaki **İncele** düğmesine tıklayın; **Metin Düzenleyici** ilk bekleyen stilde açılır. Üstteki onay çubuğundan **`Ctrl+Enter`** ile onaylayın, **`Ctrl+Del`** ile reddedin, **`F4`** ile sonraki bekleyene atlayın veya **Tümünü Onayla** deyin.
2. **Gelişmiş Mod'da:** Üst araç çubuğundaki **Stilleri İncele** düğmesiyle ayrı onay penceresini de kullanabilirsiniz (solda 2× kırpıntı, sağda metin):
   - **`Enter`:** Onayla (EPUB'da italik/kalın görünür)
   - **`Del`:** Reddet (düz metin kalır)
   - **`Boşluk`:** Atla (sonra karar ver)
   - **Tümünü Onayla:** Kalanların hepsini onaylar.

![Stilleri İncele penceresi](docs/img/kilavuz/stilleri_incele.png)

---

## 6. Gelişmiş Mod

Daha ayrıntılı sayfa düzeyi kontrol isterseniz, sağ üst köşedeki **Gelişmiş ↗** bağlantısıyla veya **Görünüm › Gelişmiş Mod** menüsüyle **Gelişmiş Mod**'a geçebilirsiniz. Seçiminiz hatırlanır; istediğiniz zaman **Görünüm › Gelişmiş Mod** işaretini kaldırarak Basit Mod'a dönebilirsiniz. *(Gelişmiş Mod'da program yeniden açıldığında son çalıştığınız proje otomatik açılır.)*

![Gelişmiş Mod ana penceresi: Sayfalar, sayfa görüntüsü, metin önizlemesi ve Bölümler](docs/img/kilavuz/ana_pencere.png)

### Okuma alanı (ROI) seçimi

Sayfa kenarlarında koyu gölgeler veya metne karışan üstbilgiler varsa:
1. Sayfa görüntüsünde metnin etrafını fareyle **sürükleyip bırakarak** mavi dikdörtgen çizin.
2. **İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula** ile aynı türdeki tüm sayfalara yayın.
3. Etkilenen sayfaları **İşlem › Seçili Sayfaları Yeniden Tara** ile yeniden tarayın.

### Satır rolleri, paragraf başı ve bölüm listesi

- **Satır rolü değiştirme:** Sayfada bir satıra **sağ tıklayıp** doğru rolü (*Bölüm Başlığı*, *Gövde*, *Üstbilgi*, *Altbilgi*, *Sayfa Numarası*, *Sahne Ayracı*, *Büyük İlk Harf*) seçin. Sayfa otomatik olarak **★ Gözden Geçirildi** işaretlenir. Ardından **Kitap › Bölümleri Yeniden Bul** (`F5`) ile listeyi yenileyin.
- **Paragraf başı (`Ctrl+Tık`):** Sayfada bir satıra `Ctrl` basılı tutarak tıklayın (*Otomatik → Yeni paragraf → Öncekiyle birleştir*).
- **Bölümler paneli:** **+ Ekle**, **Ad**, **Kısım/Bölüm**, **Sil** düğmeleri ve içindekiler karşılaştırma işaretleri (`⚠` fazla, `?` belirsiz, `✗ [Eksik]`).

### Bul/Değiştir, Terim Sözlüğü ve Karakter Adları

- **Bul ve Değiştir (`Ctrl+F` / `Ctrl+H`):** Tek tek veya **Tümünü Değiştir** ile tüm kitapta değiştirme.
- **İki Katmanlı Terim Sözlüğü (`Kitap › Terim Sözlüğü…`):** **Bu kitap** (yalnızca açık kitap) ve **Tüm kitaplar** (genel) sekmeleri; **Kaydet ve Uygula** yeniden taramadan tüm kitaba anında uygular.
- **Karakter Adları (`Kitap › Karakter Adları…`):** Ön maddeden karakter adlarını çıkarıp tek harfli OCR hatalarını düzeltir.

![Bul ve Değiştir penceresi](docs/img/kilavuz/bul_degistir.png)

![İki sekmeli Terim Sözlüğü penceresi](docs/img/kilavuz/terim_sozlugu.png)

---

## 7. Sorun Olunca: Hata Bildir

Bir sayfada metin bozuk çıkıyorsa, bölüm yanlış bulunmuşsa veya program hata veriyorsa:

1. **Yardım › Hata Bildir…** seçin.
2. **Sorun türü** seçin, isterseniz **Yayınevi** yazın ve sorunu kısaca anlatın.
3. **Gönder** düğmesine tıklayın (internet yoksa rapor sıraya alınır ve bağlantı gelince kendiliğinden gönderilir) veya **Rapor Paketi Kaydet…** ile elle kaydedin.

![Hata Bildir penceresi](docs/img/kilavuz/hata_bildir.png)

> **Gizlilik:** PDF dosyanızın kendisi hiçbir zaman gönderilmez.

---

## 8. Güncellemeler

- **Otomatik güncelleme:** Program açıldığında günde en fazla bir kez yeni sürüm kontrol eder. Yeni sürüm varsa alt çubukta bildirilir; tek tıkla indirilir, dijital imzası doğrulanır ve kurulur. Elle güncelleme için **Yardım › Güncelleme Yükle…** kullanabilirsiniz.
- **Önceki sürümde açılmış projeleri güncelleme:** Güncellemeden sonra eski bir `.epubproje.json` projesini açtığınızda yeni kalın/italik tespitlerini almak için **İşlem › İtalik ve Kalınları Tara (Stil Taraması)…** (önceden onayladığınız veya reddettiğiniz kararlar korunur), silinmiş kısa satırlar ile bölüm/anlatıcı başlıklarını ve sahne boşluklarını yenilemek için **Kitap › Bölümleri Yeniden Bul** (`F5`) çalıştırın (`★ Gözden Geçirildi` işaretli sayfalara dokunulmaz).

![Güncelleme Yükle penceresi](docs/img/kilavuz/guncelleme_yukle.png)

---

## 9. Hangi Veriler Toplanıyor ve Nasıl Kapatılır?

- **Anonim rapor izni:** İlk açılışta sade Türkçe bir izin penceresi görünür (varsayılan: **Hayır, Gönderme**). İstediğiniz zaman **Ayarlar › Tercihler…** içinden açıp kapatabilirsiniz.

![İlk açılış anonim rapor izin penceresi](docs/img/kilavuz/izin_penceresi.png)

![Ayarlar › Tercihler penceresi](docs/img/kilavuz/tercihler.png)

---

## 10. Sık Sorulan Sorular

- **Tarama yavaş ilerliyor:** Taranmış sayfa başına ortalama 1–3 saniye sürer. Bilgisayar zorlanıyorsa **Ayarlar › Tercihler…** içinden *Aynı anda taranan sayfa* sayısını azaltın (`2`). İstediğiniz zaman durdurup daha sonra kaldığınız yerden devam edebilirsiniz.
- **Türkçe harf veya özel ad hataları çıkıyor:** **Metin Düzenleyici**'de **`F3`** ile şüpheli kelimeleri gezip doğrudan yazarak düzeltin. Tekrar eden adları 3 kez düzelttiğinizde program alt çubukta sözlüğe ekleme önerisi gösterir.
- **Program açılmıyor:** Başlat menüsünden veya masaüstü kısayolundan açın, antivirüs karantinasını kontrol edin. Gerekirse **Yardım › Günlük Klasörünü Aç** (`%LOCALAPPDATA%\EPUBArchiver\logs`) içindeki günlükleri paylaşın.

---

## Gelişmiş: kendi bölüm şablonunuz

Gelişmiş Mod'da (**Kitap › EPUB Şablonu…**) veya Basit Mod'daki **EPUB Oluştur** adımındaki **EPUB görünümünü özelleştir (gelişmiş)** bağlantısından bölümlerin ve kısım sayfalarının XHTML yapısını ve CSS stillerini özelleştirebilirsiniz.

- **Hazır şablonlar:** *Varsayılan (Sade)*, *Ortalı Süslü Başlık* ve *Büyük Numara + Alt Başlık* şablonlarından birini seçip doğrudan kullanabilir veya başlangıç noktası yapabilirsiniz.
- **Yer tutucular:**
  - `{{bolum_no}}` — bölüm numarası (ör. `3`)
  - `{{bolum_no_yazi}}` — Türkçe sıra sayısı (ör. `ÜÇÜNCÜ`)
  - `{{bolum_adi}}` — bölüm adı
  - `{{kisim_adi}}` — bağlı olduğu üst kısım adı (varsa)
  - `{{icerik}}` — bölüm metni *(zorunlu)*
  - `{{kitap_adi}}`, `{{yazar}}` — kitap adı ve yazar
- **Kısım sayfaları (`Kısım XHTML`):** Kısım (`level=1`) sayfaları için ayrı şablon tanımlanabilir; boş bırakılırsa varsayılan kısım çıktısı kullanılır.
- **Doğrulama ve canlı önizleme:** Kaydetmeden önce XHTML 1.1 geçerliliği ve güvenlik kuralları (`<script>`, olay nitelikleri ve dış/uzaktan kaynaklar yasaktır) denetlenir; hata varsa satır numarasıyla bildirilir. Sağdaki önizleme yaklaşıktır, Kindle'da görünüm farklı olabilir.
- **Saklama ve paylaşım:** Şablon aktif projeye kaydedilir; isterseniz *Bu şablonu yeni projelerde varsayılan yap* kutusunu işaretleyebilir veya **Dışa Aktar / İçe Al** ile `.json` dosyası olarak paylaşabilirsiniz. Mevcut projenin şablonu her zaman uygulama varsayılanının önüne geçer.

---

## Ek: Teknik Bilgiler

- **Proje ve veri dosyaları:** Proje dosyaları `.epubproje.json` (UTF-8, şema v3) biçiminde PDF'in yanına kaydedilir ve her kayıtta `.bak` yedeği alınır. Metin hiçbir zaman düz metin olarak saklanmaz; Metin Düzenleyici değişiklikleri kelime token'larına geri işler.
- **Güncelleme güvenliği:** Güncelleme paketleri (`app-X.Y.Z.zip`) `SHA-256` ve **Ed25519 dijital imzası** (`.sig`) doğrulanarak kurulur.
- **Eğitim verisi dışa aktarma (Gelişmiş Mod):** **Yardım › Eğitim Verisi Dışa Aktar…**, `★ Gözden Geçirildi` işaretli sayfaları `tesstrain` biçiminde (`.png` + `.gt.txt`) dışa aktarır.
- **Hedef format:** EPUB 2.0.1 / XHTML 1.1 (`xml:lang="tr"`, gömülü fontsuz, Kindle gece modu uyumlu).
