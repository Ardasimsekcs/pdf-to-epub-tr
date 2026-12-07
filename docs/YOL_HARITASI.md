# Yol Haritası — Aşama 6 (beta öncesi)

Bu dosya yapılacak işlerin tek kaynağıdır. Her yeni oturumda: "docs/YOL_HARITASI.md'yi oku, ilk tamamlanmamış parçadan devam et."

## Çalışma kuralları

- Alt agent veya swarm kullanma; parçaları sırayla yap.
- Her parçaya plan çıkararak başla, planı onaylat.
- Her parçanın sonunda: tüm testler (`.venv\Scripts\python -m pytest`) → commit → bu dosyada parçanın başına `[x]` koy → kısa rapor → onay bekle.
- Bölüm tespitine veya metin akışına dokunan her değişiklikten sonra 5 örnek kitabın `--rapor` çıktısını `docs/KITAP_NOTLARI.md` içindeki bölüm tablosuyla karşılaştır; gerileme olmamalı.
- Gizli bilgi (betik adresi, anahtar) depoya yazılmaz.

---

## [x] Parça 1 — Bildirilen hatalar: süs çizgisi ve büyük ilk harf

Arkadaşım Altın Oğul 1. bölüm başında iki hata bildirdi. Ekran görüntüsü: `samples/hatalar/altin_ogul_bolum1.jpg`. Bu hatalar `KITAP_NOTLARI.md`'de "Aşama 2'de çözüldü" yazıyor ama hâlâ görülüyor.

1. Süs çizgisi (`||||||`): harf olarak okunup çöp metin üretiyor, bazen bölüm adına ("SAVAŞ LORDLARI") karışıyor.
2. Büyük ilk harf "S": hiç okunmuyor; metin "essizliğim gürlüyordu" diye başlıyor ("Sessizliğim" olmalı).

Yapılacaklar:
- Önce örnek Altın Oğul'da bu sayfayı bul ("essizliğim" / "Sessizliğim") ve hatanın bizde oluşup oluşmadığını, oluşuyorsa Aşama 2 düzeltmesinin neden bu sayfada çalışmadığını açıkla.
- Süs çizgisi tespiti OCR metnine değil geometriye dayansın: aynı yükseklikte, düzenli aralıklı çok sayıda kısa dikey çizgiden oluşan satır = `ornament`. Ornament satırları asla bölüm başlığına veya gövdeye girmesin.
- Büyük ilk harf yedek kuralı: bölümün ilk kelimesi kelime listesinde yoksa, başına tek bir büyük harf (Türkçe harfler dahil) eklendiğinde listede olan tek bir kelime çıkıyorsa ve solda iki satırdan yüksek bir leke varsa, o harfi ekle ve kelimeyi şüpheli işaretle.
- Ekran görüntüsündeki durumu test vakası olarak ekle.

## [x] Parça 2 — Farklı kitaplara genelleme

Program yalnızca aynı yayınevinin 5 kitabıyla test edildi; başka düzende basılmış kitaplarda bölüm ve sayfa ayırma hataları çıkıyor.

1. Bölüm tespitini kitaptan öğrenen hâle getir: sabit kalıplar yerine her kitapta önce aday başlık satırlarının ortak özelliklerini (font yüksekliği, konum, üst boşluk, kalıp: "BÖLÜM", "1", "I.", süs çizgisi) çıkar, en tutarlı kalıbı seç.
2. İçindekiler sayfası varsa bölüm sayısı ve başlıklarıyla tespiti karşılaştır; uyuşmazlıkta "İçindekilerde X bölüm var, Y bulundu" uyarısı göster, eksik/fazla olanları Bölümler listesinde işaretle.
3. Üstbilgi/altbilgi tespiti sayfanın hem üstünde hem altında, tek/çift sayfa farkıyla çalışsın.
4. Hata Bildir: sorunlu sayfanın bir önceki ve bir sonraki sayfa görüntüsünü de ekle; kullanıcı seçerse içindekiler sayfasını da. Log ve `rapor.json` içindeki Windows kullanıcı adını ve kişisel yolları maskele (`C:\Users\<kullanıcı>\...`).
5. `samples/` içinde Kızıl Yükseliş serisi dışında kitap varsa onlarla da dene, bölüm sayılarını raporla ve `KITAP_NOTLARI.md`'ye ekle.

## [x] Parça 2b — Sahte Krallık başlık düzeltmeleri

1. `match_banner_name` sıradan kelimeleri (`İŞİN`, `PEKİ`, `GERİ`, `KARA`, `İŞTE`, `FAKAT`, `YENİ`, `YİNE`, `SESİ`, `MAVİ`, `ÇETE` vb.) başlık kabul etmesin; yalnızca karakter adları + kitapta sık geçen özel adlarla eşleşsin; güvenli eşleşme yoksa `"Bölüm N ?"` olarak işaretlensin.
2. Eşleşen adlar karakter listesindeki yazımla (`"Matthias"` gibi) kullanılsın.
3. `"KİSİM"` → `"KISIM"` düzeltmesi.
4. Eksik `1. KISIM` (s.17) ve `6. KISIM` (s.519) tespiti.
5. s.579/580 tek sayfalık bölüm kontrolü.
6. Şüpheli banner'ların gerçek başlıkla karşılaştırma tablosu (her iki kitap için).

## [x] Parça 3 — Kullanıcı düzeltmelerinden öğrenme

1. Her elle kelime düzeltmesini kaydet: OCR metni, düzeltilmiş metin, kitap, sayfa, kelime kimliği, tarih → `%LOCALAPPDATA%\EPUBArchiver\duzeltmeler.jsonl`.
2. Aynı (OCR → düzeltme) çifti 3 kez ve en az 2 farklı sayfada tekrarlanırsa terim sözlüğüne eklemeyi öner (otomatik ekleme yok). Ekli hâlleri (’un, ’a) kök üzerinden say.
3. Yardım → Eğitim Verisi Dışa Aktar: "gözden geçirildi" işaretli sayfalardaki satırlar için tesstrain biçiminde satır görüntüsü (`.png`) + doğru metin (`.gt.txt`) zip'i. PDF'in kendisi eklenmez.
4. `docs/MODEL_EGITIMI.md`: bu veriyle `tur` modelinin tesstrain ile (WSL üzerinden) nasıl ince ayarlanacağı, `measure_accuracy.py` ile eski/yeni model karşılaştırması, yeni modelin `resources/tessdata`'ya eklenmesi.

## [x] Parça 4 — Kullanıcılardan otomatik rapor toplama (Google Apps Script)

1. `tools/rapor_toplama/Code.gs`: `doPost` ile zip (base64) + JSON özet al; zip'i Drive'daki "EPUBArchiver Raporlar" klasörüne kaydet, özeti bir E-Tablo'ya satır olarak ekle (zaman, tür: hata/çökme/düzeltme, sürüm, Windows sürümü, kurulum kimliği, PDF türü: tarama/dijital, yayınevi, sorun türü, açıklama, zip bağlantısı). Doğrulama: paylaşılan anahtar, 20 MB sınırı, zip yapısı kontrolü, kurulum kimliği başına günlük 20 gönderim.
2. `tools/rapor_toplama/KURULUM.md`: betiği benim Google hesabımda yayınlama adımları.
3. İlk açılışta izin penceresi: ne toplandığı sade Türkçeyle; ayarlardan değiştirilebilir. İzin yoksa hiçbir şey gönderilmez.
4. Hata Bildir → "Gönder": sayfa görüntülerini ekleme onayı ayrıca sorulsun; internet yoksa sıraya al, sonra tekrar dene.
5. Çökme sonrası açılışta `crash.log` varsa "Rapor gönderilsin mi?" diye sor.
6. `duzeltmeler.jsonl` haftada bir toplu gönderilsin (izin varsa).
7. Gönderimlerde kullanıcı adı ve kişisel yollar maskelensin; rastgele kurulum kimliği kullanılsın. Betik adresi ve anahtar build sırasında depo dışındaki bir yapılandırma dosyasından alınsın.

## [x] Parça 5 — Kolay kurulum ve otomatik güncelleme

1. Inno Setup ile `EPUBArchiver-Kurulum-X.Y.Z.exe`: Türkçe kurulum ekranı, kullanıcı klasörüne kurulum (yönetici izni gerektirmesin), masaüstü ve Başlat menüsü kısayolu, kaldırıcı. Eski sürümün üzerine kurulumda `%LOCALAPPDATA%`'daki projeler ve ayarlar korunsun. `build.bat` bunu da üretsin.
2. Otomatik güncelleme: açılışta (günde en fazla bir kez; internet yoksa sessizce geç) GitHub Releases'tan son sürümü kontrol et. Yeni `app-X.Y.Z.zip` varsa "Yeni sürüm var: [notlar]. Güncellensin mi?" diye sor; indir, SHA256 doğrula, mevcut Güncelleme Yükle akışıyla kur. Çalışma ortamı uyuşmazsa kurulum programının indirme bağlantısını göster. Ayarlardan kapatılabilsin.
3. Not: otomatik güncelleme için GitHub deposu public olmalı. Depo private ise özelliği yaz ama kapalı gelsin ve bunu raporla.

## [x] Parça 5b — İki katmanlı terim sözlüğü

1. Genel sözlük (`%LOCALAPPDATA%\EPUBArchiver\terim_sozlugu.json` + paketteki varsayılan) ve projeye kaydedilen kitap sözlüğü. Uygulama sırası: önce kitap sözlüğü, sonra genel; çakışmada kitap sözlüğü kazanır.
2. Sözlüğe Ekle, terim sözlüğü penceresi ve düzeltme öneri bildirimi varsayılan olarak kitap sözlüğüne ekler; kullanıcı "Tüm kitaplarda geçerli" kutusunu işaretlerse genele ekler. Büyük harfle başlayan (özel ad gibi görünen) kayıtlar için varsayılan her zaman kitap sözlüğü.
3. Terim sözlüğü penceresinde iki sekme: "Bu kitap" ve "Tüm kitaplar"; kayıtları sekmeler arasında taşıma.
4. Mevcut genel sözlükteki özel ad kayıtlarını (ör. `Rogue → Roque`) tespit edip kullanıcıya kitap sözlüğüne taşımayı öner.
5. Proje şema göçü (v2 → v3; eski projeler sorunsuz açılmalı) + testler.

## [x] Parça 6 — Kullanım kılavuzu

`KULLANIM.md`'yi teknik bilgisi olmayan son kullanıcı için baştan düzenle; önceki parçalarda eklenen her şeyi kapsasın. Menü adları ve kısayollar koddan birebir alınsın. Sade Türkçe, kısa cümleler, numaralı adımlar. Ekran görüntüsü gereken yerlere `[Görsel: ...]` yer tutucusu.

1. Kurulum: kurulum programı; "Windows bilgisayarınızı korudu" uyarısında Ek bilgi → Yine de çalıştır; antivirüs yanlış alarmı.
2. İlk kitap: PDF açma, tarama, ilerleme, iptal, kaydetme, kaldığı yerden açma.
3. Okuma alanı (ROI).
4. Elle düzeltmeler (en ayrıntılı bölüm): bölüm başlığı (sağ tık → rol, Bölümler listesi, içindekiler uyarısı), paragraf (Ctrl+Tık), yanlış kelime (F3/Shift+F3, çift tık), kitap boyu tekrar eden hata (Bul/Değiştir, terim sözlüğü, Sözlüğe Ekle, sözlük önerileri), karakter adları listesi, geri alma (Ctrl+Z).
5. İtalik/kalın onayı: Stilleri Tara → Stilleri İncele, Enter/Del/Boşluk.
6. EPUB dışa aktarma; telefona aktarma; Kindle'a "Send to Kindle".
7. Sorun olunca: Hata Bildir (sorunlu sayfadayken) → Gönder.
8. Güncellemeler: otomatik güncelleme ve elle Güncelleme Yükle.
9. Hangi veriler toplanıyor ve nasıl kapatılır.
10. Sık sorulanlar: bölüm sayısı yanlış, üstbilgi metne karışmış, Türkçe harf hataları, tarama yavaş, program açılmıyor.

Ardından `KULLANIM.pdf` üret (okunaklı yazı tipi, içindekiler); `build.bat` bunu `dist\EPUBArchiver\` içine ve kurulum programına koysun; Yardım → Kullanım Kılavuzu PDF'i açsın.

## [x] Parça 7 — Küçük işler ve kapanış

1. `test_epubcheck_reports_no_errors` testine zaman aşımı ekle (Java takılırsa test başarısız olsun, sonsuza dek beklemesin).
2. `import fitz` yerine `import pymupdf` kullan.
3. Sürümü artır (0.3.0), `CHANGELOG.md`'ye yaz, `build.bat` ile paketi ve kurulum programını üret.
4. `/asama-kapat` çalıştır.
5. Son rapor: elle denemem gereken maddeler ve beta paylaşımından önce kontrol listesi.
