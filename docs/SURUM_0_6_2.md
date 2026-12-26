# Sürüm 0.6.2 — Kalın metin ve boşluk düzeltmeleri

"docs/SURUM_0_6_2.md'yi oku ve sırayla uygula." Alt agent/swarm kullanma. Önce `CLAUDE.md` ve `.agents/rules/` dosyalarını oku. Her parçanın sonunda: testler → commit → bu dosyada parçayı `[x]` yap → kısa rapor → onay bekle.

## Geri bildirim (2026-12-25, beta kullanıcısı)

1. "Uygulama hiç kalın metin yakalayamamış resmen. Bi eleman var, konuştuğu her şey kalın."
2. "Ve boşluk okuma hâlâ yok."

"Boşluk", büyük olasılıkla 2026-12-10'da da bildirilen, boş satırla yapılan sahne geçişidir ("hâlâ" bu yüzden). Kelime arası boşluk da kastedilmiş olabilir; Parça 0'da netleşecek.

### Beta kullanıcısının cevapları ve ölçümler (2026-12-26)

- **Kitap ve karakter:** *Sabah Yıldızı*, hep kalın konuşan karakter Ragnar. Uygulama sürümü **0.6.1**. Kullanıcı stilleri onaylamış, yine de kalın çıkmamış.
- **"Boşluk":** sahne bitince zaman atlamasını gösteren boş satır (kelime arası boşluk DEĞİL). Kullanıcı EPUB'a elle `<br/><br/>` ekleyerek düzeltiyor.
- **Yeni istek:** stil onay ekranı tek kelimeyi gösteriyor; cümle olan stiller bütün hâlde gösterilsin (örnekler *Dune* kitabından).
- **Kalınlık ölçümleri (`build/kitaplar/sabah_yildizi.epubproje.json`, güncel kodla, salt okunur):**
  - s. 99 gözle doğrulandı: Ragnar'ın replikleri gerçekten kalın. s. 85, 86, 94, 95, 220, 236, 237, 246 ölçümde aynı görünüyor.
  - Satır medyan `dt_mean` / kitap gövde medyanı (1.409): normal satırlar ~0.96–1.08, kalın satırlar ~1.13–1.22. Arası neredeyse boş. s. 14–545 arasında ≥1.12 olan 145 satır var.
  - Bu 145 satırın yalnızca 17'sinde kelimelerin yarısı kalın işaretleniyor, otomatik onaylanan **0**. Kök neden: `_BOLD_THRESHOLD = 1.22`, kelime kelime karar ve `_AUTO_BOLD_MIN_SCORE = 1.42` — kalın büyük ölçüde hiç tespit edilmiyor; kullanıcının onaylayacağı bir şey de çıkmıyor.
  - Bu sayfalarda sayfa medyanı ~1.0 civarında; bu kitapta sorun N2 (sayfa medyanı) değil.
  - Koyu basılmış ama kalın olmayan sayfalar: s. 28, 29, 36, 97, 113'te satırlar 1.07–1.10; bunlar kalın sayılmamalı.
  - Eşiği genel olarak düşürmek yanlış: *Kargalar Meclisi*'nde gövdedeki kalın adaylarının çoğu `Rd`, `AF`, `SN df` gibi OCR çöpü.
  - `tools/measure_styles.py` yalnızca `word.style`'a bakıyor ve `PENDING` kelimeleri de başarı sayıyor; EPUB'a ise yalnız `APPROVED` yazılıyor.
- **Ek kod hataları:**
  - `main_window.py:1944` tanımsız `_sync_actions` çağırıyor (`Kitap › Sahne Geçişi Gösterimi` menüsü `AttributeError`).
  - `ExportTrainingWorker` tanımsız `_cancel` kullanıyor (Eğitim Verisi Dışa Aktar her zaman hata veriyor).
  - Basit mod, bekleyen stil varken uyarmadan dışa aktarıyor.

## Şu ana kadar bilinenler

Kod okunarak ve `build/kitaplar` projeleri salt okunur incelenerek çıkarıldı. **Hiçbir kod değiştirilmedi. Kalınlık ölçümü yapılmadı; Parça 1'de sen yapacaksın.**

### Kalın — kodda görülen olası nedenler (doğrulanmadı)

- **N1, onaya takılma:** `text_flow._effective_style` yalnızca `APPROVED` stili EPUB'a yazar. Tespit eşiği 1.22 (`_BOLD_THRESHOLD`), otomatik onay ise ortalama ≥ 1.42 ve her kelimede ≥ 1.28 ister (`_AUTO_BOLD_*`). Aradaki kalın metin bulunur ama `PENDING` kalır, EPUB'da düz çıkar.
- **N2, sayfanın kendine göre ölçülmesi:** `_classify_metrics` kalınlığı sayfanın medyanına (`med_dt`) böler. Sayfanın yarısından çoğu kalınsa medyan da kalın olur ve hiçbir kelime kalın görünmez. Hep kalın konuşan karakter tam bu durumu yaratabilir.
- **N3, dar ölçüm tabanı:** %100 kalın başarısı 17 kelimeye dayanıyor. Gövde içi kalın örneği yalnızca *Demir Altın* s.471'deki tek satır.
- **N4, dijital sayfalar:** `SourceKind.DIGITAL` sayfalarda görüntüden tespit hiç çalışmaz, yalnızca metin katmanının font bilgisine güvenilir (`text_layer.py`).

### Boşluk — ölçülenler

`scene_gaps` boşlukların bir kısmını buluyor. İlk bölümden sonraki sayfalarda bulunan sayılar: Kızıl Yükseliş 75, Altın Oğul 64, Sabah Yıldızı 83, Demir Altın 50, Karanlık Çağ 139, Sahte Krallık 112, Kargalar Meclisi 125.

- **Eşiği düşürmek çözüm değil:** Gerçek boşluklar satır adımının yaklaşık 1.8–2.2 katında toplanıyor. 1.25–1.7 arasındaki örneklerin çoğu OCR/satır kutusu gürültüsü.
- **B1, leke satırları boşluğu bölüyor:** `|` gibi çöp satırlar iki gövde satırının arasına girince boşluk iki küçük parçaya ayrılıyor. Örnek: *Altın Oğul* s.31, `…yaparak geçirdim.` → `|` = 1.69. Bu kitapta 1.25–1.7 aralığında 218 satır çifti var; diğerlerinde 11–33.
- **B2, sayfa sınırı:** Sayfa sonuna/başına denk gelen boşluklar otomatik eklenmiyor, yalnızca düzenleyicide öneriliyor. Aday sayısı: Kızıl Yükseliş serisinde kitap başına 1–5, Kargalar Meclisi 11, Sahte Krallık 32.
- **B3, eski sürüm ihtimali:** Görünür `* * *` 0.5.4'te geldi. 0.6.0 açılışta hata verip sessizce önceki sürüme dönüyordu (0.6.1'de düzeltildi). Kullanıcı hâlâ eski sürümde olabilir.

### Yeni bulunan hata — gerçek metin siliniyor

Kısa paragraf ve satır sonları `ornament` (süs) sayılıyor; bu satırlar EPUB'a girmiyor. Kayıtlı projelerden örnekler:

- *Demir Altın* s.44 `Daxo.`, s.347 `nacaklardı.`, s.360 `ziksin.”`
- *Sabah Yıldızı* s.83 `“Sevro!”`, s.326 `Vıctra.`
- *Kızıl Yükseliş* s.156 `murdandı.`, s.238 `lendirecektim.`
- *Karanlık Çağ* s.87 `lanacaksın?”`

Kitap başına kabaca 4–29 aday satır var; birkaçı gerçek çöp. Olası yer `text_flow._is_ornament` içindeki şu kural: ≤ 3 kelime + yükseklik ≤ 0.75× gövde + sözlükte yok. Projeler 7 Aralık tarihli olduğundan önce güncel kodla yeniden doğrula. Kitaptan cümle parçası sildiği için en ciddi hata bu olabilir.

---

## [x] Parça 0 — Kayıt, netleştirme ve ilk ölçüm

1. `git status` kontrol edildi. `.nodeterm/` klasörüne dokunulmadı.
2. Geri bildirimler ve ek hatalar `docs/ISTEK_LISTESI.md`'ye `planlandı` olarak eklendi.
3. Beta kullanıcısının cevapları alındı (2026-12-26) ve *Sabah Yıldızı* kalınlık ölçümleri tamamlandı (yukarıda özetlendi).

## [x] Parça 1 — Kalın metin

1. Önce başarısız olan testler yazılır: normal gövdeden ~%17 koyu çok satırlı replik; aynı satırda kalın replik + normal anlatım (`“…,” dedi Ragnar.`); koyu basılmış ama normal sayfa; OCR çöpü satır; kalın replik içinde kalın-italik kelime; kalın repliğin EPUB'da `<b>` olarak çıkması.
2. Kelime yerine bütüne bakılır: tırnaktan tırnağa replik ya da art arda satırlar birlikte ölçülür; tutarlı ve yeterince uzun bir bütün, tek tek kelimeler 1.22 altında kalsa da kalın sayılıp otomatik onaylanabilir. Tek başına duran kelimede mevcut sıkı eşikler korunur.
3. Karakter adı veya kitaba özel değer koda gömülmez. Kullanıcının `APPROVED`/`REJECTED` kararları korunur. `detect_page_styles` tek sayfayla da çalışmaya devam eder.
4. `tools/measure_styles.py` tespit edileni (`word.style`) ve onaylananı (`APPROVED`) ayrı ayrı raporlar.
5. *Sabah Yıldızı*'nda kalın sayfalar ve koyu ama normal sayfalar (s. 28, 29, 36, 97, 113) görüntüden gözle kontrol edilip en az 5 sayfalık referans önerisi hazırlanır (`samples/` git'e girmez; referansları kullanıcı onaylar).

**Kabul:** önerilen referans sayfalarda ONAYLANMIŞ kalında kapsama ≥ %95, isabet ≥ %98. Mevcut 15 referans sayfada italik ve kalın sonuçlarında gerileme yok. *Altın Oğul* ve *Kargalar Meclisi*'nde önce/sonra onaylı ve bekleyen sayıları raporlanır; OCR çöpü onaylanmaz.

## [x] Parça 2 — Onay ekranında bütün cümle

1. `text_editor_view.py` içinde `_focus_word_range_in_editor` ile bekleyen veya otomatik onaylı bir öbeğe gidildiğinde öbeğin tamamı metinde seçilir; `PageView.highlight_words` ile PDF'te öbeğin bulunduğu tüm satırlar satır bazlı kutularla vurgulanır (satır sonu tireli kelimelerin iki yarısı dahil). İki sayfaya yayılan öbeklerde görünen sayfadaki parça vurgulanır, önizleme başlığında ve onay çubuğunda devam/sayfa aralığı bilgisi gösterilir.
2. Öbek içindeki herhangi bir kelimeye tıklandığında imleç konumu ve kullanıcı seçimi bozulmadan öbeğin tamamı PDF'te vurgulanır; Onayla/Reddet öbeğin tamamına (tüm satır ve sayfalar dahil) tek `StyleDecisionCommand` ile uygulanır ve tek Geri Al ile geri döner; onay çubuğu 48 karakterde kesilmez (satır kaydırma + tam metin ipucu).
3. "Bekleyen Stil (N)" ve "Otomatik Onaylı (N)" sayaçları `count_section_style_spans` ile paragraf bazlı önbellekli olarak sayılır ve F4 ile gezilen öbek sayısıyla birebir eşleşir. Aynı cümlede farklı durumdaki (bekleyen + otomatik onaylı + stilsiz) kelimeler sessizce değiştirilmez.

## [x] Parça 3 — Silinen metin (`_is_ornament`)

Sahne boşluklarını da gizledikleri için Parça 4'ten önce yapıldı.

1. 7 kitaptan 21 gerçek kısa satır örneğiyle (`Daxo.`, `nacaklardı.`, `ziksin.”`, `“Sevro!”`, `Baaaaaaaaaaaaaaam`, `lirdin.”`, `“Ravka.”`, `Tactus.`, `vetli.”` vb.) ve eski proje kurtarma senaryosuyla testler eklendi (`tests/test_text_flow.py`).
2. `_is_ornament` içindeki 3. kural (`≤ 3` kelime, `≤ 0.75×` yükseklik, `known == 0`) daraltıldı: harf içermeyen tarama lekeleri (`29`, `525`, `1”` vb.) ve sol/girinti marjından uzak düşük güvenli filigranlar (`Libratrb`, `Minova`, `£ibrary`, `MiNova`) süs kalırken sol/girinti hizalı, cümle/tırnak noktalamalı, diyalog başlangıçlı veya tire devamı harfli satırlar gövdede kalır. 2. kural (`thin_centred`) 7 kitapta hiç gövde metni silmediği doğrulandı ve korundu.
3. Eski projelerde `analyze()` yeniden çalıştırıldığında `_mark_ornaments` başındaki `_is_recoverable_prose_ornament` geçişi yalnız `REVIEWED` olmayan sayfalarda açıkça gövde geometrisinde olan eski yanlış süsleri gövdeye döndürür; görüntüden bulunan süs çizgileri, lekeler, filigranlar ve `REVIEWED` sayfalar korunur.
4. 7 kitapta bellekte doğrulandı: toplam **82** gerçek gövde metni (+2 ön madde ISBN) geri kazanıldı, metne sızan çöp **0**, önceden gizlenmiş 2 gerçek sahne geçişi (*Demir Altın* s. 347, *Karanlık Çağ* s. 251) ortaya çıktı, sahte sahne geçişi **0**.

## [x] Parça 4 — Sahne boşlukları

Parça 3 eki (`4be7e71`): `_is_ornament` sıkışma kuralına yükseklik sınırı (`< 1.35× gövde`) ve eski proje kurtarma eklendi; *Demir Altın* (14: `LYRIA` ×12, `EPHRAMM` ×2) ve *Karanlık Çağ* (15: `LYRIA` ×15) anlatıcı başlıkları kurtarıldı, bölüm sayıları değişmedi.

1. **B1 (`scene_gaps`):** `_is_gap_speck` harf/rakam ve konuşma işareti içermeyen çok küçük tarama lekelerini (`|`, `.`) atlar; `b.bbox.height >= 0.5 * body_h` kontrolü alt tarama lekelerinde sahte boşluk üretilmesini önler. *Altın Oğul* s. 474 ve *Kargalar Meclisi* s. 313 leke-bölünmüş gerçek sahne geçişleri kazanıldı, 4 sahte leke boşluğu elendi (`test_ornament_between_lines_is_not_a_scene_gap` korundu). `text_editor_sync.py` ve EPUB aynı `scene_gaps` sonucunu üretir.
2. **B2 (`possible_page_boundary_scene_breaks`):** 7 kitaptaki **58** adayın tamamı sayfa görüntüsünden gözle incelendi; genel isabet **9/58 (%15.5)** (*Altın Oğul* 2/4, *Demir Altın* 2/3, *Karanlık Çağ* 3/5, *Kızıl Yükseliş* 1/2, *Sabah Yıldızı* 1/1, *Kargalar Meclisi* 0/11, *Sahte Krallık* 0/32 — Martı Yayınları normal paragraf girintisi ~0.45× `body_h` < 0.55× eşiği olduğundan sol hizalı sanılıyor). `early_bottom` alt kümesi **2/2 (%100)** olsa da yalnızca 2 örnek (< 20) olduğundan otomatik ekleme yapılmadı, varsayılan davranış korundu.
3. **Görsel doğrulama & `KITAP_NOTLARI.md` farkı:** 7 kitaptan görüntüden bağımsız örneklenen **33** gerçek sayfa içi sahne geçişinin **33/33 (%100.0)** kadarı EPUB XHTML'de `<p class="sahne">* * *</p>` olarak doğrulandı. Eski `KITAP_NOTLARI.md` sayıları (95, 96, 105, 106, 249) ön madde dahil tüm sayfalardaki `report.scene_breaks` toplamıydı (güncel tüm-sayfa toplamları: KY 90, AO 83, SY 105, DA 78, KC 167; ilk bölümden sonra gövde: KY 74, AO 62, SY 81, DA 44, KC 134); gerileme yok.
4. **Menü hatası:** `main_window.py:1944` içindeki tanımsız `_sync_actions()` çağrısı `_update_actions()` olarak düzeltildi ve uçtan uca menü → proje → EPUB testi eklendi (`tests/test_v051_feedback.py`).

## [x] Parça 5 — Kapanış

1. `ExportTrainingWorker` (`epubarchiver/ui/workers.py`) içine diğer işçilerle aynı `threading.Event` iptal düzeni (`_cancel`, `cancel()`, `cancelled`) ve `InterruptedError` yakalaması eklendi; `main_window.py` iptal düğmesi ve `cancel_job` bu işçiyi destekler; birim testi `tests/test_learning.py` içine eklendi.
2. Basit Mod `_export_from_simple_mode`, Gelişmiş Mod `export()` ile ortak `_confirm_styles_before_export()` onay penceresini kullanacak şekilde birleştirildi; bekleyen stil/stil taraması yokken dışa aktarım uyarısı test edildi (`tests/test_v041_ux.py`).
3. `tests/test_v041_ux.py::test_startup_modal_order_max_two_and_nonblocking_update` testine `app_dir=tmp_path / "app"` verilerek `%LOCALAPPDATA%\EPUBArchiver\app` sızıntısı giderildi.
4. `test_window_term_dictionary_applies_to_project` olası donması 4 paralel süreçle araştırıldı: ~120 süreç çalışmasında 2 kez yeniden üretildi; `faulthandler` izleri her seferinde biten `Job` `QThread`'inin (`<no Python frame>`) ile `_on_job_done` içindeki ana iş parçacığının saf Python satırında (694/1303) donduğunu gösterdi (`PageImageLoader` çalışmazken bile). 15 dakikalık sürede yerel C++ yığını kanıtlanmadığından spekülatif kod değişikliği yapılmadı; bulgular raporlandı.
5. Sürüm `0.6.2` (`epubarchiver/version.py`, `RUNTIME_VERSION = "2"` korundu, `tests/test_runtime_imports.py` yeşil), `CHANGELOG.md` (kullanıcı dili + eski projeler notu), `KULLANIM.md` + `KULLANIM.pdf`, `.agents/rules/05-durum.md`, `docs/KITAP_NOTLARI.md`, `docs/ISTEK_LISTESI.md` güncellendi.
6. Tüm testler ve `tools/measure_styles.py` (21 referans sayfa: onaylı gövde+başlık kalın %100.0/%100.0 217/0/0) doğrulandı; `epubcheck`, `build.bat --app-only` ve `gh release create v0.6.2` komutları kullanıcıya verildi.
