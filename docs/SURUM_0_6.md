# Sürüm 0.6.0 — Yapılacaklar

Yeni oturumda: "docs/SURUM_0_6.md'yi oku ve sırayla uygula." Alt agent/swarm kullanma. Her parçanın sonunda: testler → commit → bu dosyada parçayı `[x]` yap → kısa rapor → onay bekle.

## [x] Parça 0 — Durum kontrolü

Önceki oturum (0.5.2 stil analizi) yarıda takılıp kaldı.

- `git status` ve `git log -5` göster. Commit edilmemiş değişiklik varsa ne olduklarını raporla ve sor; kendiliğinden silme ya da commit etme.
- Son yayınlanan sürüm 0.5.1. 0.5.2 hiç yayınlanmadı; aşağıdaki her şey 0.6.0'a girer.

## [x] Parça 0b — KRİTİK: Basit modda tarama başlamıyor

Kullanıcı bildirimi (0.5.1): basit modda PDF seçtikten sonra tarama başlamıyor; taramayı başlatmak için gelişmiş moda geçmek zorunda kalıyor. Beklentisi: "PDF'i seçince tarama başlasın."

1. Önce hatayı yeniden üreten bir test yaz: başlangıç ekranından (düğme ve sürükle-bırak) PDF seçimi → Tara adımı → tarama gerçekten başlıyor mu? Yeni PDF, var olan projeli PDF ve "Devam et" kartı ayrı ayrı.
2. Nedenini bul ve düzelt (sinyal bağlantısı, adım durumu, BulkWorker başlatma, proje açılışının bitmesini beklemeden tarama vb.).
3. Yeni PDF seçilince tarama otomatik başlasın (ilerleme çubuğu ve İptal görünür). Daha önce taranmış bir projede tarama yeniden başlamasın, doğru adıma (Kontrol Et) gidilsin.
4. Basit modun bütün akışını (PDF Seç → Tara → Kontrol Et → Aktar) baştan sona yürüyen bir uçtan uca arayüz testi ekle; bu test bir daha kırılırsa yakalasın.

Bu parça bittiğinde, diğer parçalar uzayacaksa yalnızca bu düzeltmeyle 0.5.2 çıkarmayı öner.

## [x] Parça 1 — Stil incelemesi tek yerde: metin düzenleyici

0.5.1'de stil onayı hâlâ eski ayrı pencerede açılıyor (ekran: "Stil İnceleme — İtalik/Kalın Doğrulama", 1/677, ilk öğe "Az-" Kalın).

1. Stil incelemeyi açan TÜM giriş noktalarını bul (araç çubuğu "Stilleri İncele", İşlem menüsü, Kontrol Et kartı, dışa aktarma uyarısındaki "Şimdi incele", kısayollar). İki modda da hepsi metin düzenleyiciyi ilk bekleyen stilde açsın. Eski pencere yalnızca Gelişmiş modda "Klasik stil inceleme penceresi" menü öğesiyle açılsın. Her giriş noktası için test.
2. Eski penceredeki kırpıntı ters renkli (siyah zemin, beyaz yazı): orijinal sayfa görüntüsünden kırp.

## [x] Parça 2 — Stil adaylarını azalt (677 çok fazla)

Yarım kalan analizde görülenler: adayların hepsi 1. sayfa (kapak/arka kapak: "Pierce Rrown'ın", "PEGASUS", "twitter, facebook", "bDb0oOÜu") ve hepsinin `score` değeri 0.00.

1. `score` neden hep 0.00? Puan hesaplanmıyor mu, kaydedilmiyor mu? Düzelt, puan dağılımını (histogram) göster.
2. Kapak, iç kapak, künye, arka kapak gibi ön/arka madde sayfaları ve düşük güvenli OCR çöpü satırlar (sözlükte olmayan anlamsız kelimeler) stil adayı olmasın.
3. "Az-" gibi satır sonu tire parçaları ve tek harfli/çok kısa parçalar tek başına aday olmasın; tireli kelimenin iki parçası birlikte değerlendirilsin.
4. Yüksek güvenli tespitler otomatik onaylansın (ayarla kapatılabilir); yalnızca kararsızlar sorulsun. Hedef: bir romanda 20–50 soru.
5. Önce/sonra tablosu: bekleyen sayısı (ön madde / gövde / arka madde ayrımıyla) ve `samples/dogru` referanslarına göre isabet/kapsama. Gerileme olmasın.

## [x] Parça 3 — Sahne geçişi boşlukları

Kullanıcı, sayfa ortasında boş satırla yapılan sahne geçişinin EPUB'da görünmediğini bildirdi (Kızıl Yükseliş serisi; örnek: Victra–Kısrak konuşmasından sonra "Ben hâlâ Victra'nın sözlerini düşünürken…" paragrafı).

1. Önce o sayfada boşluğun `scene_break` olarak tespit edilip edilmediğini ve EPUB XHTML'de nasıl çıktığını kontrol et.
2. EPUB'da sahne geçişi tüm okuyucularda görünür olsun: boş paragraf yerine görünür bir ayırıcı öğe ve yeterli boşluk; Kindle'ın boş paragrafları yok saydığını hesaba kat.
3. Ayar: sahne geçişi gösterimi "Boşluk" / "* * *" / "⁂" (varsayılan "* * *", çünkü boşluk ekran sonuna denk gelince kaybolur).
4. Sayfa en üstüne/en altına denk gelen olası sahne geçişlerini metin düzenleyicide "olası sahne geçişi" olarak işaretle; kullanıcı tek tıkla eklesin/kaldırsın.

## [x] Parça 4 — İstek listesi

`docs/ISTEK_LISTESI.md`: tarih, kimden, istek, durum (bekliyor/planlandı/yapıldı), sürüm. Bu dosyadaki her parçayı ve Parça 5'i oraya işle. Bundan sonraki her kullanıcı isteği önce oraya eklenecek.

## [x] Parça 5 — Özel bölüm şablonu (Gelişmiş mod)

Kullanıcı isteği: "Kendi XHTML kodumuzu ekleyelim, EPUB ona göre yapılsın; bölüm sayısı ve adı kodda seçtiğimiz yere gelsin."

1. Kitap → EPUB Şablonu: bölüm XHTML şablonu ve CSS'i düzenlenebilen pencere. Yer tutucular: `{{bolum_no}}`, `{{bolum_no_yazi}}` (ör. "BİRİNCİ"), `{{bolum_adi}}`, `{{kisim_adi}}`, `{{icerik}}` (zorunlu), `{{kitap_adi}}`, `{{yazar}}`.
2. Varsayılan şablon bugünkü çıktıyla birebir aynı (geriye uyumluluk testi).
3. Kaydederken doğrulama: geçerli XHTML 1.1, zorunlu yer tutucular; `<script>`, dış bağlantı ve uzaktan kaynak yasak. Hata varsa satır numarasıyla göster.
4. Canlı önizleme: seçili bölüm şablonla nasıl görünüyor.
5. Şablon projeye kaydedilsin; dosyaya aktar/içe al. Birkaç hazır şablon: sade, ortalı süslü başlık, büyük numara + alt başlık.
6. Testler: varsayılan şablonla çıktı değişmiyor; özel şablonla üretilen EPUB epubcheck'ten geçiyor (komutu bana ver); kötü şablon reddediliyor.
7. KULLANIM.md'ye "Gelişmiş: kendi bölüm şablonunuz" bölümü.

## [ ] Parça 6 — Küçük işler ve kapanış

1. `test_text_editor_perf.py` ve örnek kitaplara dayanan diğer testler, `samples/` yoksa başarısız olmak yerine atlansın (GitHub'dan alan başka bilgisayarlar için).
2. Sürüm 0.6.0 (RUNTIME_VERSION değişmiyorsa yalnızca app zip), CHANGELOG (kullanıcı dilinde), KULLANIM.md/KULLANIM.pdf, `05-durum.md`.
3. Bana epubcheck, `build.bat --app-only` ve `gh release create v0.6.0 ...` komutlarını ver (`--notes` ile, `--notes-from-tag` kullanma).
