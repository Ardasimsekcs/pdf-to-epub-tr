---
trigger: always_on
description: EPUBArchiver Türkçe dil/OCR kuralları ve Windows ortam tuzakları (§4–5).
---

## 4. Türkçe kuralları (kesin)

- `str.upper()`, `str.lower()`, `str.casefold()`, `str.title()` Türkçe metinde **kullanılmaz**. `turkish.tr_upper`, `tr_lower`, `tr_casefold` kullanılır (i↔İ, ı↔I). Dosya yolu/uzantı gibi ASCII metinlerde `.lower()` serbesttir.
- Tüm metin girişte `unicodedata.normalize("NFC", …)` ile normalize edilir. PDF metin katmanlarında "i̇" (i + birleşik nokta) ve ayrık şapkalı harfler sık görülür.
- OCR karışıklıkları `ocr/postprocess.py` içinde, **kelime listesi doğrulamasıyla** düzeltilir: `ı/i`, `ş/s`, `ğ/g`, `ç/c`, `ö/o`, `ü/u`, `rn/m`, `0/O`, `1/l/I`. Düzeltme yalnızca düzeltilmiş kelime listede varken ve orijinali listede yokken uygulanır; birden çok aday varsa en sık geçen seçilir. (Denenip geri alındı: "20× daha sık aday orijinalin yerine geçer" kuralı gerçek metinde `ölür→olur`, `peş→pes`, `kor→kör` gibi doğru kelimeleri bozdu. Bedeli: listede kirli biçimi bulunan `simdi`, `kizil` gibi okumalar düzelmez.) Roma rakamlarına dokunulmaz; `I`/`l` ile başlayan kelimenin ilk harfi yalnızca aday çok yaygınsa (frekans ≥ 20.000) değişir (`Isparta`, `Ian` korunur, `Için → İçin` düzelir).
- `tr_kelimeler.txt` biçimi: satır başına `kelime<TAB>frekans`, `tr_casefold` edilmiş. Kaynak: hermitdave/FrequencyWords 2018 `tr_full.txt` (CC-BY-SA 4.0), frekans ≥ 2; `tools/build_wordlist.py` ile üretilir, atıf `resources/tr_kelimeler.KAYNAK.md`.
- Kesme işareti: `' ` ´ ’` → `’` (U+2019). Tırnaklar: `" „ ''` → `“ ”`, açılış ve kapanış konuma göre belirlenir.
- Diyalog: satır başındaki `-`, `–`, `--` → `— ` (U+2014 + boşluk).
- `terim_sozlugu.json` biçimi: `{"surum": 1, "otomatik_benzer": true, "terimler": [{"dogru": "Roque", "yanlis": ["Rogue"]}]}` (eski düz `{"yanlis": "dogru"}` de okunur, benzer yazım kapalı). Açık yanlış yazımlar her zaman, ekli hâlleriyle de (`Rogue’un`, `Roguenun`) uygulanır; büyük/küçük harf `tr_*` ile korunur. `otomatik_benzer`: büyük harfle başlayan kelime bir doğru terimden yalnız OCR benzerleriyle (q/g/o/0/c, c/s/e, m/n, n/u, i/l/1, ü/ii) ayrılıyorsa düzeltilir (≤ 4 harfte 1, uzunlarda 2 fark; kalan yalnız ad çekim eki olabilir, `-lı/-sız` gibi türetme eki olamaz). Cümle başında sözlükteki gerçek kelimeye ya da 2 farklı okumaya dokunulmaz (`Sakal` ≠ `Çakal`). Ayrık ek birleştirilir (`Rogue a.` → `Roque’a.`). Tam kitaplarda ~730 düzeltme (`Rogue/Ouinn/Çuinn/Cuinn`), yanlış düzeltme görülmedi.
- Ad sonrası kesme onarımı: `Cassius*a`, `Hükümdar”ın`, `Bellona? yı` → `’`; açık bir tırnak varken `”` korunur (`“Maske”yi`), soru/bağlaç kelimeleri (`Neden? de`) ad sayılmaz.
- İngilizce modelle yeniden okuma (yabancı `q`, tırnak türü) **alınmadı**: `eng` modeli pakete ~15 MB ekler ve motor arayüzüne ikinci dil sokar; örneklerdeki `q` hatalarının hepsi tekrar eden adlarda, sözlük + benzer yazımla çözülüyor. Tırnak hataları örneklerde nadir (OCR CER'de görünmüyor).

## 5. Windows tuzakları

- **Her** dosya açılışında `encoding="utf-8"` açıkça yazılır. Windows'un varsayılanı cp1254'tür; yazılmazsa Türkçe karakterler bozulur.
- Yollar her yerde `pathlib.Path`. Türkçe karakterli ve boşluklu yollarla (`C:\Users\Şükrü\Masaüstü\kitap.pdf`) test edilir. `cv2.imread`/`imwrite` Unicode yollarda bozulur; `cv2.imdecode(np.fromfile(...))` / `cv2.imencode(...).tofile(...)` kullanılır.
- Tesseract alt süreci `CREATE_NO_WINDOW` ile çalıştırılır; pakette her sayfada konsol penceresi açılmaz.
- PyInstaller: `--onedir --windowed`. `--onefile` kullanılmaz (yavaş açılış ve antivirüs yanlış alarmları).
- **Terminal / PowerShell:** Komutları PowerShell profili yüklemeden çalıştır (gerekirse `powershell -NoProfile -Command ...`). Python'u doğrudan `.venv\Scripts\python` ile çağır (ortam aktivasyonu için profil/script yükleme). Uzun sürebilecek komutlara zaman aşımı (`NotificationTimeoutSeconds`) koy.
