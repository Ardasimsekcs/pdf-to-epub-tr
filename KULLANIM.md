# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, taranmış veya metin tabanlı Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda rahatça okunabilen **EPUB** kitaplarına dönüştürür.

---

## 1. Kurulumsuz Çalıştırma

Program için Python, Tesseract veya başka bir ek yazılım kurmanız gerekmez; her şey paketin içindedir.

1. Size verilen `EPUBArchiver` klasörünü bilgisayarınızda kalıcı bir yere (örneğin `Belgeler` veya `Masaüstü`) kopyalayın.
2. Klasörün içindeki **`EPUBArchiver.exe`** dosyasına çift tıklayın.
3. İlk açılışta Windows güvenlik uyarısı çıkarsa **Ek bilgi → Yine de çalıştır** seçeneğini kullanabilirsiniz.

---

## 2. PDF veya Proje Açma

- **Yeni bir kitap başlatmak için:** `Dosya › PDF Aç…` (`Ctrl+O`) ile roman PDF'ini seçin.
  - Program PDF'in yanına otomatik olarak aynı adda bir **`.epubproje.json`** dosyası oluşturur. Yaptığınız tüm düzeltmeler bu dosyaya kaydedilir; orijinal PDF'iniz değişmez.
  - Çift sayfa taranmış (yatay) PDF'ler otomatik olarak **sol** ve **sağ** sayfa şeklinde ikiye bölünür.
- **Yarım bıraktığınız kitaba devam etmek için:** `Dosya › Proje Aç…` (`Ctrl+Shift+O`) veya `Dosya › Son Açılanlar` menüsünü kullanın. Program her açılışta son çalıştığınız projeyi kendiliğinden yükler.
- **Sayfalar arasında gezinme:**
  - `PgUp` / `PgDown`: önceki / sonraki sayfa
  - `Ctrl+G`: sayfa numarası yazarak doğrudan o sayfaya gitme
  - `Ctrl + fare tekerleği`: yakınlaştırma / uzaklaştırma
  - `Ctrl+0`: sayfaya sığdır · `Ctrl+9`: genişliğe sığdır
- **Sayfa listesindeki işaretler:**
  - `○` Taranmadı · `●` Tarandı · `★` Gözden geçirildi (`Ctrl+R`) · `⚠` Taranamadı

---

## 3. Okuma Alanı (ROI) Belirleme

Taranmış sayfalarda kenar gölgeleri, yırtıklar veya metin dışı fazlalıklar varsa programın yalnızca metin alanını okumasını sağlayabilirsiniz:

1. Sayfa görüntüsünün üzerinde **fareyle sürükleyerek** metni kapsayan bir çerçeve çizin.
2. Aynı çerçeveyi kitabın aynı türdeki (tek, sol veya sağ) tüm sayfalarına uygulamak için:
   `İşlem › Okuma Alanını Aynı Türdeki Tüm Sayfalara Uygula`
3. Çerçeveyi kaldırmak isterseniz: `İşlem › Okuma Alanını Kaldır`

> Not: Önceden taranmış sayfaların yeni okuma alanıyla güncellenmesi için `İşlem › Seçili Sayfaları Yeniden Tara` kullanın. `★` gözden geçirildi işaretli sayfalara dokunulmaz.

---

## 4. Tarama ve İptal

- **Tek veya seçili sayfaları tarama:** Sol listeden bir veya birkaç sayfa seçip `İşlem › Seçili Sayfaları Tara` (`Ctrl+T`) deyin.
- **Tüm kitabı tarama:** `İşlem › Tümünü Tara` (`Ctrl+Shift+T`). Tarama bitince bölüm başlıkları kendiliğinden bulunur ve sağdaki **Bölümler** panelinde listelenir.
- **Tarama sırasında iptal:** Uzun bir taramayı istediğiniz an sağ alttaki **İptal** düğmesiyle veya `Esc` tuşuyla durdurabilirsiniz. O ana kadar taranan sayfalar kaydedilir; daha sonra `Tümünü Tara` dediğinizde yalnızca kalan sayfalar taranır.

---

## 5. Paragraf Düzeltme (`Ctrl+Tık`)

Sayfa görüntüsünde bir satırın paragraf başı yanlış algılandıysa o satıra **`Ctrl + sol tık`** yapın. Her tıklama üç durum arasında döner:

1. **Otomatik:** Program girintiye göre karar verir.
2. **Yeni paragraf (`¶`):** Bu satır her zaman yeni paragraf başlatır.
3. **Öncekiyle birleştir (`↤`):** Bu satır önceki satırın devamı sayılır.

---

## 6. Satır Rolü ve Tek Kelime Düzeltme (Sağ Tık)

- **Satır rolünü değiştirme:** Sayfada bir satıra **sağ tıklayıp** rolünü seçin (Gövde, Bölüm Başlığı, Üstbilgi, Altbilgi, Sayfa Numarası, Sahne Ayracı, Büyük İlk Harf, Süs Çizgisi).
  - Rolü elle değiştirilen sayfa otomatik olarak `★` **Gözden Geçirildi** işaretlenir; otomatik analiz bu sayfayı bozmaz.
  - Bölüm listesini yenilemek için `Kitap › Bölümleri Yeniden Bul` (`F5`) çalıştırın.
- **Tek kelime düzeltme:** Sayfada yanlış okunmuş kelimenin üzerine **çift tıklayın** veya **sağ tık › Kelimeyi Düzenle…** seçin.
- **Sözlüğe hızlı ekleme:** Sürekli yanlış okunan bir kelimeye **sağ tık › Sözlüğe Ekle** diyerek doğrudan terim sözlüğüne ekleyebilirsiniz.

---

## 7. Terim Sözlüğü ve Karakter Adları

- **Terim Sözlüğü (`Kitap › Terim Sözlüğü…`):**
  - Kitapta tekrar tekrar yanlış okunan özel adları veya terimleri (ör. `Rogue → Roque`) tanımlayın.
  - **Benzer okunuşları da düzelt** açıkken benzer yazımlar ve ekli hâller (`Rogue’un → Roque’un`) de kendiliğinden düzelir.
  - **Kaydet ve Uygula** dediğinizde yeniden tarama gerekmeden kitabın tüm taranmış sayfalarına hemen uygulanır. Sözlüğünüz bilgisayarınızda saklanır, program güncellenince silinmez.
- **Karakter Adları (`Kitap › Karakter Adları…`):**
  - Kitabın başındaki *Dramatis Personae* / karakter listesi sayfalarından **Ön Maddeden Otomatik Çıkar** düğmesiyle özel adları otomatik toplayabilir veya listeye elle ad ekleyebilirsiniz.
  - **Kaydet ve Kitaba Uygula** tek harf farkıyla yanlış okunan karakter adlarını düzeltir ve gözünüzden kaçmaması için bunları şüpheli (kırmızı çerçeveli) olarak işaretler.

---

## 8. İtalik ve Kalın Stil Doğrulama

Taranmış PDF'lerde italik ve kalın ifadeleri kitaba aktarmak için:

1. `İşlem › Global Style Scan (Stil Taraması)…` ile kitaptaki olası italik/kalın ifadeleri tarayın.
2. `İşlem › Stilleri İncele…` ile doğrulama penceresini açın.
   - Solda ilgili ifadenin **2× büyütülmüş** sayfa kırpıntısı, sağda metin, stil türü ve bağlam cümlesi görünür.
3. Kısayollarla hızla karar verin:
   - `Enter`: **Onayla** (EPUB'da italik/kalın olur)
   - `Del`: **Reddet** (EPUB'da düz metin kalır)
   - `Space`: **Atla** (sonra karar vermek için)
   - **Tümünü Onayla**: kalan adayların hepsini onaylar

> Yalnızca onayladığınız stiller EPUB dosyasına italik (`<i>`) veya kalın (`<b>`) olarak aktarılır.

---

## 9. Bul / Değiştir, Geri Al / Yinele ve Şüpheli Kelimeler (`F3`)

- **Bul / Değiştir (`Düzen › Bul / Değiştir…`, `Ctrl+F` veya `Ctrl+H`):**
  - Kitap genelinde kelime veya ifade arayın; Türkçe `İ/ı` harfleri doğru eşleştirilir.
  - İsterseniz tek tek (**Değiştir**) veya tek tıkla (**Tümünü Değiştir**) değiştirin.
- **Geri Al / Yinele (`Ctrl+Z` / `Ctrl+Y` veya `Ctrl+Shift+Z`):**
  - Kelime düzeltme, toplu değiştirme, paragraf başı, satır rolü, okuma alanı ve gözden geçirildi işlemlerini istediğiniz zaman geri alabilirsiniz.
- **Şüpheli Kelimeler Arasında Gezinme (`F3` / `Shift+F3`):**
  - `Düzen › Sonraki Şüpheli Kelime` (`F3`) ve `Önceki Şüpheli Kelime` (`Shift+F3`) kırmızı çerçeveli düşük güvenli kelimelere (ve otomatik düzeltilen karakter adlarına) sırayla atlayıp ekranda vurgular.

---

## 10. EPUB Dışa Aktarma ve Kindle'a Gönderme

1. Dışa aktarmadan önce `Kitap` menüsünden şu ayarları kontrol edin:
   - `Kitap › Kitap Bilgileri…`: kitap adı ve yazar adı
   - `Kitap › Kapak…`: kapak olarak kullanılacak PDF sayfası (veya kapak olmasın)
   - `Kitap › Ön Maddeyi EPUB'a Ekle`: ilk bölümden önceki iç kapak/künye/ithaf sayfalarının EPUB'a girip girmeyeceği (varsayılan kapalıdır)
2. `Dosya › EPUB Dışa Aktar…` (`Ctrl+E`) ile `.epub` dosyasını kaydedin.
   - Taranmamış sayfalar varsa program size **Tara ve Aktar** seçeneğini sunar.
3. **Kindle'a Gönderme ("Send to Kindle"):**
   - Tarayıcınızda **amazon.com/sendtokindle** adresini açın (veya Send to Kindle masaüstü/mobil uygulamasını kullanın).
   - Oluşturduğunuz `.epub` dosyasını sürükleyip bırakın ve **Send** (Gönder) düğmesine basın.
   - Birkaç dakika içinde kitabınız Kindle'ınızda, telefonunuzda ve Kindle uygulamanızda görünür. Kitap sabit yazı tipi/renk içermediği için Kindle'ın gece modu ve yazı boyutu ayarlarıyla sorunsuz çalışır.

---

## 11. Güncelleme Yükleme

Yeni bir sürüm çıktığında tüm programı yeniden indirmeniz gerekmez; küçük güncelleme paketi yeterlidir:

1. Size gönderilen `app-X.Y.Z.zip` dosyasını (varsa yanındaki `.sha256` dosyasıyla birlikte) bilgisayarınıza kaydedin.
2. Programda `Yardım › Güncelleme Yükle…` menüsünü açın.
3. İndirdiğiniz `.zip` dosyasını seçin, yeni sürümde neler değiştiğini okuyun ve **Yükle ve Yeniden Başlat** düğmesine tıklayın.
4. Güncelleme daha yeni bir çalışma ortamı gerektiriyorsa program sizi **"Tam paket gerekli"** diyerek uyarır. Güncelleme sırasında bir sorun oluşursa program kendiliğinden bir önceki çalışan sürüme döner.

---

## 12. Hata Bildirme

Programda bir hata veya beklenmeyen bir davranışla karşılaşırsanız:

1. `Yardım › Hata Bildir…` menüsünü açın.
2. Ne yaparken sorun yaşadığınızı kısa ve açık biçimde yazın.
3. İsterseniz **"Mevcut sayfa görüntüsünü ekle"** seçeneğini işaretli bırakın (görsel hataları çözmekte çok yardımcı olur).
4. **Rapor Paketi Kaydet…** düğmesine tıklayıp oluşan `.zip` dosyasını kaydedin ve geliştiriciye gönderin.

> **Gizlilik:** **PDF dosyasının kendisi pakete asla eklenmez.** Pakete yalnızca uygulama/Windows sürümü, günlük kayıtları, açık PDF'in adı, sayfa özeti, açıklamanız ve onaylarsanız o an ekrandaki sayfanın görüntüsü girer.

---

## Hızlı Kısayol Tablosu

| Kısayol | İşlev |
| --- | --- |
| `Ctrl+O` / `Ctrl+Shift+O` | PDF Aç / Proje Aç |
| `Ctrl+S` / `Ctrl+Shift+S` | Kaydet / Farklı Kaydet |
| `Ctrl+E` | EPUB Dışa Aktar |
| `Ctrl+T` / `Ctrl+Shift+T` | Seçili Sayfaları Tara / Tümünü Tara |
| `Esc` | Süren taramayı iptal et |
| `Ctrl+Z` / `Ctrl+Y` | Geri Al / Yinele |
| `Ctrl+F` / `Ctrl+H` | Bul / Değiştir |
| `F3` / `Shift+F3` | Sonraki / Önceki Şüpheli Kelime |
| `Ctrl+Tık` (satırda) | Paragraf başı döngüsü |
| `Çift tık` (kelimede) | Kelimeyi düzenle |
| `Sağ tık` (satırda) | Satır rolü / Kelimeyi düzenle / Sözlüğe ekle |
| `Ctrl+R` | Sayfayı gözden geçirildi (`★`) işaretle |
| `F5` | Bölümleri Yeniden Bul |
| `Ctrl+G` | Sayfaya Git |
| `PgUp` / `PgDown` | Önceki / Sonraki Sayfa |
| `Ctrl+0` / `Ctrl+9` | Sayfaya Sığdır / Genişliğe Sığdır |
| `F1` | Kullanım İpuçları |
