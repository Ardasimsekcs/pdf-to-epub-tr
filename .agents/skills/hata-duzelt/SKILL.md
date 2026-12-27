---
name: hata-duzelt
description: Kullanıcıdan gelen EPUBArchiver hata raporu (.zip) paketini inceler, kök nedeni tespit eder, hatayı yeniden üreten başarısız bir birim testi yazar, düzeltir, tüm pytest testlerini doğrular, yama sürümünü artırır ve CHANGELOG.md dosyasını günceller.
---

# Hata Raporundan Düzeltme İş Akışı

Kullanıcıdan gelen EPUBArchiver hata raporu (`.zip`) paketini sistematik olarak inceleyip düzeltmek için aşağıdaki sırayı eksiksiz uygula. Başlamadan önce `.agents/rules/` altındaki proje kurallarını göz önünde bulundur.

## Adımlar

### 1. Hata raporu paketini aç ve incele
- Kullanıcıdan alınan `.zip` dosyasını güvenli bir geçici klasöre çıkar veya Python `zipfile` modülüyle doğrudan oku (path traversal'a dikkat et).
- Paketteki tüm dosyaları incele:
  - `rapor.json`: uygulama sürümü (`app_version`), Windows sürümü (`windows_version`), Python sürümü, tarih/saat, açık PDF'in yalnızca dosya adı (`pdf_filename`), aktif sayfa numarası (`active_page`), sayfa/proje özeti (`page_summary`, `project_summary`) ve son hata izi (`last_traceback`).
  - `aciklama.txt`: kullanıcının kendi sözleriyle yazdığı sorun açıklaması ve yeniden üretme adımları.
  - `logs/app.log`: hata öncesi işlem akışı, uyarılar, donma kayıtları ve tam traceback'ler.
  - `logs/crash.log` (varsa): yerel çökme (`faulthandler` / access violation) yığın izleri.
  - `sayfa.png` (varsa): görsel veya sayfa düzeniyle ilgili sorunlarda görüntüyü doğrudan incele.
- Not: Rapor paketinde PDF dosyasının kendisi bulunmaz; yalnızca tanı verileri ve isteğe bağlı tek sayfa görüntüsü bulunur.

### 2. Kök nedeni tespit et ve başarısız birim testi yaz
- Loglardaki yığın izi, kullanıcı açıklaması ve sayfa/proje özetinden yola çıkarak ilgili kaynak modülleri oku ve **kök nedeni** net biçimde belirle (belirtiyi gizleme).
- Kodu düzeltmeden **önce**, hatayı bire bir yeniden üreten küçük ve kararlı bir **birim testi** (`tests/` altında ilgili test dosyasına) yaz.
- Yeni testi çalıştır ve şu anki kodda **başarısız olduğunu (RED)** doğrula:
  - PowerShell: `.venv\Scripts\python -m pytest -q tests/<test_dosyasi>.py -k <test_adi>`
- Hata mevcut kodda yeniden üretilemiyorsa kullanıcıdan ek bilgi istemeden varsayım yapma; eksik veriyi net biçimde bildir.

### 3. Kök nedeni düzelt
- Yalnızca kök nedeni çözen temiz ve hedefli bir değişiklik yap; ilgisiz dosyaları kurcalama.
- `.agents/rules/` kurallarına mutlaka uy:
  - Metin düz string değil `Project → Page → Line → Word` token modeliyle işlenir; karakter konumu (`offset`) saklanmaz.
  - Türkçe metinde `.upper()`, `.lower()`, `.casefold()`, `.title()` yerine `epubarchiver.turkish` (`tr_upper`, `tr_lower`, `tr_casefold`) kullanılır.
  - Her metin dosyası açılışında `encoding="utf-8"` açıkça belirtilir; dosya yolları `pathlib.Path` ile işlenir; OpenCV okuma/yazmada `cv2.imdecode(np.fromfile(...))` / `cv2.imencode(...).tofile(...)` kullanılır.
  - Arka plan işleri arayüze dokunmaz; sonuçlar `Event` ile `web/loop.py` döngüsüne gelir. `CoreWebView2`'ye yalnız pencerenin iş parçacığında dokunulur.
  - Atomik dosya yazma (`geçici dosya → os.replace`) korunur.

### 4. Tüm testleri çalıştır ve doğrula
- Önce yeni yazdığın testin geçtiğini (GREEN), ardından tüm test takımının yeşil olduğunu doğrula:
  - PowerShell: `.venv\Scripts\python -m pytest -q`
  - (Eğer ortamda Java `epubcheck` erişimi yoksa: `.venv\Scripts\python -m pytest -q -k "not test_epubcheck_reports_no_errors"`)
- Başarısız tek bir test bile kalmamalıdır.

### 5. Yama sürümünü artır (`X.Y.Z → X.Y.(Z+1)`)
- Sürüm kaynağı olarak öncelikle `epubarchiver/version.py` (`APP_VERSION`) dosyasına bak; yoksa `epubarchiver/__init__.py` (`__version__`) dosyasını güncelle.
- Yalnızca yama (patch) numarasını 1 artır: örn. `0.2.0` → `0.2.1`. (`RUNTIME_VERSION` yeni bir Python paketi veya yerel ikili gerekmedikçe değiştirilmez.)

### 6. `CHANGELOG.md` dosyasını güncelle
- `CHANGELOG.md` dosyasının en üstüne (mevcut en yeni sürüm başlığının üstüne) Keep a Changelog biçiminde yeni sürüm başlığı ekle:
  ```markdown
  ## [X.Y.(Z+1)] - YYYY-AA-GG

  ### Düzeltilenler
  - <Teknik olmayan kullanıcının da anlayacağı kısa, net Türkçe düzeltme açıklaması.>
  ```
- Uygulama güncelleme penceresi (`Yardım → Güncelleme Yükle`) yeni sürüm notlarını doğrudan bu bölümden okur; başlık biçimini (`## [X.Y.Z]`) bozma.

### 7. Kapanış özeti
- Kullanıcıya Türkçe kısa özet ver:
  - **Kök neden:** hangi dosyada ve neden oluştuğu.
  - **Eklenen test:** dosya ve test adı (önce fail → sonra pass).
  - **Yapılan düzeltme:** değişen dosyalar.
  - **Test sonucu:** geçen toplam test sayısı.
  - **Yeni sürüm ve değişiklik notu:** artırılan sürüm numarası ve `CHANGELOG.md` maddesi.
  - **Dağıtım hatırlatması:** küçük güncelleme paketi (`dist/app-X.Y.(Z+1).zip` + `.sha256`) için `build_scripts/build_app_zip.py` veya `build.bat` çalıştırılabileceğini belirt.
- `git push` **yapma** (push kullanıcıya aittir).
