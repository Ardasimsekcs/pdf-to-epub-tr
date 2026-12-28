# EPUBArchiver Kullanım Kılavuzu

**EPUBArchiver**, Türkçe roman PDF'lerini Kindle, telefon ve bilgisayarda okunabilen **EPUB** kitabına çevirir.

---

## Kısaca

1. **PDF seç** düğmesine bas.
2. Programın sayfaları okumasını bekle.
3. **Kontrol et** ekranında sorulan yerlere bak. İstersen geç.
4. **Aktar** ekranında **EPUB oluştur** düğmesine bas.

---

## 1. Kurulum

1. `EPUBArchiver-Kurulum-….exe` dosyasına çift tıkla.
2. **İleri** diyerek kur. Yönetici izni gerekmez.
3. Eski sürümün üstüne kurarsan kitapların ve ayarların korunur.

### Uyarı çıkarsa

- **"Windows bilgisayarınızı korudu":** Önce **Ek bilgi**, sonra **Yine de çalıştır** de.
- **Antivirüs uyarısı:** **İzin ver** seç. Dosya silindiyse antivirüsün **Karantina** bölümünden `EPUBArchiver.exe` dosyasını geri yükle.
- **"WebView2 bulunamadı":** Kurulumda internet yoksa açılışta bu mesaj çıkar. Önerilen Microsoft sayfasından **WebView2** indirip kur, sonra programı yeniden aç.

---

## 2. Kitabı Ekle ve Tara

1. Başlangıç ekranında **PDF seç** düğmesine bas ya da PDF'i pencereye bırak.
2. Tarama kendiliğinden başlar; sayfalar, bölümler, italik ve kalın yazılar bulunur.
3. İstersen durdurup kapat; sonra açtığında kaldığın yerden sürdürürsün.
4. Tarama bitince **Kontrol et** açılır.

![Başlangıç ekranı](docs/img/kilavuz/baslangic.png)

> Program, PDF'in yanına bir **proje dosyası** kaydeder. Taramaların ve düzeltmelerin burada durur; PDF dosyana hiç dokunulmaz. Çift sayfalı taramalar kendiliğinden sol ve sağ sayfa olarak ayrılır.

---

## 3. Kontrol Et

Solda bölümler, ortada metin, sağda o sayfanın PDF görüntüsü durur.

![Kontrol et ekranı](docs/img/kilavuz/kontrol_et.png)

### İşaretlenen yerlere bak

İtalik ve kalın yazılar, şüpheli kelimeler ve olası sahne geçişleri tek sırada bekler.

1. **`F4`** ile sıradakine git.
2. Doğruysa **`Ctrl+Enter`** ile onayla, yanlışsa **`Ctrl+Shift+Enter`** ile reddet. Onaylanmayan italik ve kalın yazı düz çıkar.
3. Yanlış kelimenin üstüne doğrusunu yaz.
4. Hepsini birden onaylamak için **Tümünü onayla** düğmesine bas.

### Metni düzelt

- Metne tıklayıp doğrudan yaz; sağdaki PDF sayfası orayı gösterir.
- Seçili yazıyı **`Ctrl+I`** ile italik, **`Ctrl+B`** ile kalın yap.
- Yanlış bir şey yaparsan **`Ctrl+Z`** ile geri al.
- Gövdede kalmış başlık satırına tıkla, **Bölüm başlığı yap** de.
- Bütün kısayollar için **`F1`** tuşuna bas.

### Sahne geçişini değiştir

1. Metindeki sahne geçişi işaretine tıkla ya da **Menü › Sahne geçişi** aç.
2. `* * *`, `⁂`, **Boşluk** ya da **Yazı** seçeneğinden kendi işaretini belirle.
3. **Uygula** de. Kitaptaki bütün sahne geçişleri değişir; **`Ctrl+Z`** geri alır.

![Sahne geçişi penceresi](docs/img/kilavuz/sahne_gecisi.png)

---

## 4. EPUB Yap, Kindle'a ve Telefona Gönder

### EPUB oluştur

1. **Aktar** adımına geç ya da **EPUB oluştur** düğmesine bas.
2. **Kitap adı**, **Yazar** ve kapağı kontrol et. Başka sayfa için **Kapağı değiştir** de.
3. **EPUB oluştur** düğmesine basıp kayıt yerini seç.
4. Dosyayı görmek için **Klasörde göster** de.

**Diğer seçenekler** altında kapağı kaldırabilir ya da ilk bölümden önceki sayfaları ekleyebilirsin.

![Aktar ekranı](docs/img/kilavuz/aktar.png)

### Kindle'a gönder

1. Tarayıcıda **https://www.amazon.com/sendtokindle** adresini aç ve Amazon hesabına gir.
2. `.epub` dosyanı sayfaya sürükleyip bırak.
3. Kitap adı ve yazarı kontrol et.
4. **Send** düğmesine bas. Birkaç dakika içinde kitabın Kindle'da görünür.

### Telefona gönder

`.epub` dosyasını telefonuna kablo, e-posta, WhatsApp veya bulutla at.

- **iPhone / iPad:** Dosyaya dokun, **Paylaş › Kitaplar** seç.
- **Android:** **Google Play Kitaplar**, **ReadEra** veya **Moon+ Reader** ile aç.

---

## 5. İstersen: Bölümler, Sayfa Düzeni, Sözlük ve Bul, Ayarlar

Bu ekranlar **Menü** altındadır; çoğu kitapta gerekmez.

- **Bölümler:** Bölüm adlarını değiştir, **Bu sayfaya bölüm ekle** ya da **Bölümü sil** kullan. Silinen bölümün metni kitapta kalır.
- **Sayfa düzeni:** Metne karışan sayfa numarası veya üstbilgi için satıra tıklayıp **Üstbilgi / sayfa numarası** seç. **Alan seç** yalnız okunacak kısmı çizer, **Sayfa tamam** sayfayı korur.
- **Sözlük:** Hep yanlış okunan kelimeyi bir kez yaz; bütün kitapta düzelir. **Karakter adları** bölümüne kişi adlarını ekleyebilirsin.
- **Bul:** **`Ctrl+F`** ile kelime ara; tek tek ya da **Hepsini değiştir** ile değiştir.
- **Ayarlar:** Renk, açık/koyu tema ve yeni kitapların sahne geçişini buradan seç. Yeni sürüm çıkınca Başlangıç ekranında haber verilir.

---

## 6. Kitabı Listeden Kaldırma ya da Silme

Başlangıç ekranında kitabın sağ üstündeki **⋯** düğmesine bas ya da kitaba sağ tıkla.

- **Listeden kaldır:** Kitabı yalnız listeden çıkarır. Dosyalara dokunulmaz; yeniden açarsan geri gelir.
- **Proje dosyasını da sil…:** Proje dosyasını Geri Dönüşüm Kutusu'na gönderir. Taramaların ve düzeltmelerin gider; PDF ve EPUB dosyaların yerinde durur.

![Kitap menüsü](docs/img/kilavuz/kitap_menusu.png)

> Ağ klasörü gibi Geri Dönüşüm Kutusu olmayan bir yerde Windows kalıcı silmeden önce ayrıca sorar.

---

## 7. Sorun Olursa

### Hata bildir

1. Sorunlu sayfada **Menü › Hata bildir** aç.
2. **Sorun türü** seç, sorunu kısaca anlat.
3. **Sorunlu sayfanın görüntüsünü ekle** ve **Önceki ve sonraki sayfayı da ekle** kutuları işaretli gelir; işaretliyse bu sayfaların görüntüsü rapora eklenir, istemezsen işaretleri kaldır.
4. **Gönder** de. İnternet yoksa rapor bekletilir, sonra gider.

### Gizlilik

İlk açılışta izin sorulur. İzin verirsen hata, çökme bilgileri ve kelime düzeltmelerin kimliğin olmadan kendiliğinden gönderilir. PDF dosyanın tamamı hiçbir zaman gönderilmez; kullanıcı adın ve klasör yolların gizlenir. **Ayarlar** ekranında **Anonim hata raporu gönder** kutusunu kapatırsan yalnız kendiliğinden giden raporlar durur; **Hata bildir** ile gönderdiklerin yine gider.

### Kısa çözümler

- **Tarama yavaş:** **Ayarlar** ekranında **Aynı anda taranan sayfa** sayısını azalt.
- **Sayfa okunamadı:** Kitap yine de oluşur. **Sayfa düzeni** listesinde işaretli sayfayı seçip **Yeniden tara** de.
- **Program açılmıyor:** Antivirüs karantinasına bak; gerekirse kurulumu yeniden çalıştır.

---

## Meraklısına

- **Şablon:** **Menü › Şablon** ile bölüm ve kısım XHTML/CSS yapısını düzenle, `.json` olarak dışa veya içe aktar.
- **Sahne geçişi kodu:** **Sahne geçişi** penceresinde **Kod** seçerek izinli XHTML etiketlerini (`p`, `div`, `span`, `br`, `hr`, `b`, `i`, `em`, `strong`, `small`, `sup`, `sub`) yalnız `class` ve `style` nitelikleriyle kullanabilirsin. Örnek: `<p class="sahne">~ ~ ~</p>`.
- **Dosyalar:** Proje dosyası PDF'in yanında `.epubproje.json` ve `.bak` yedeği olarak durur. Sayfa görüntüsü önbelleği, proje silindiğinde başka kitap kullanmıyorsa temizlenir.
- **Diğer:** Güncellemeler SHA-256 ve dijital imzayla doğrulanır. **Menü › Yardım › Eğitim verisini dışa aktar** ile **Sayfa tamam** sayfalarını OCR eğitimi için çıkarabilirsin.
