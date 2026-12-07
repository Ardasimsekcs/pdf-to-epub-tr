# Kitap Notları

Örnekler: *Kızıl Yükseliş* serisi 1–5 (Pierce Brown, Türkçe baskı), `samples/`. Referans: her kitaptan 2 gövde sayfası + bold ölçümü için 1 sayfa (çoğu bölüm başı; 15 sayfa, `<i>`/`<b>` işaretli), `samples/dogru/` (seçim nedenleri ve şüpheli yerler `samples/dogru/NOTLAR.md`).

**Ortak düzen (5 kitap):**
- Üstbilgi ilk satırda, ince dikey çizgiyle ayrılmış: çift sayfa `<no> | KİTAP ADI`, tek sayfa `PIERCE BROWN | <no>`. Altbilgi yok.
- Diyalog yalnız `“ ”` ile; `—` diyalog tiresi kullanılmıyor. İtalik sık (telsiz konuşmaları, gemi adları, vurgular, yabancı sözcükler: `dominus`).
- Sahne arası: ayraç simgesi yok, yalnızca boş satır (Kızıl Yükseliş s.122).
- **Bold:** 1–3. kitapta üstbilgi ve bölüm numarası/başlığı bold; 4–5. kitapta üstbilgi düz, 5. kitapta bölüm başlığı büyük ama düz. Gövdede bold nadir (Demir Altın s.470 anons satırı). Karanlık Çağ katmanı düz üstbilgiye `Garamond-Bold` diyor (§3.4 kararını destekler).
- **Bölüm başı:** numara + süs çizgisi (`||||||`) + başlık + drop cap. OCR (2026-12-04): süs çizgisi çöp metin olarak okunuyor (`DOO`, `BERTOCC…`), drop cap kayboluyor (`artiye`, `iğerleriyle`) veya bölünüyor (`K örlüğün`), `1` → `l`; Karanlık Çağ'da `1` hiç okunmuyor. Aşama 2'de çözüldü: süs satırı → `ornament`, drop cap görüntüden okunup birleşiyor, numara psm 7 ile yeniden okunup dizi onarımıyla düzeltiliyor.
- Birleşik özel adlar boşluksuz basılı (`adiRenk`, `FırlatmaTüpü`, `ÇekimKaldıracı`, `BaşVali`).

**Kitap bazında (2026-12-04 ölçümü, psm 4, 300 DPI, OCR + postprocess):**

| Kitap | Tarama | Metin katmanı | OCR CER / WER | Katman CER / WER |
|---|---|---|---|---|
| 1 Kızıl Yükseliş | 150 DPI 8-bit gri | PDF-XChange OCR | %0.27 / %1.79 | %1.89 / %9.40 |
| 2 Altın Oğul | 200 DPI 1-bit, **yatay çift sayfa**, koyu cilt gölgesi | yok | %0.31 / %1.42 | — |
| 3 Sabah Yıldızı | 150 DPI 8-bit gri | ABBYY FineReader 11 | %0.08 / %0.20 | %0.79 / %5.29 |
| 4 Demir Altın | 300 DPI 1-bit | PSPDFKit | %0.03 / %0.21 | %1.27 / %8.37 |
| 5 Karanlık Çağ | 300 DPI 1-bit | PSPDFKit | %0.26 / %1.78 | %1.94 / %11.56 |

- Toplam (10 sayfa): OCR %0.19 CER / %1.06 WER; postprocess'siz %0.54 / %3.55 (kazancın çoğu `'` → `’`).
- 15 sayfa (bölüm başları dahil): OCR %0.35 / %1.22. Artışın kaynağı bölüm başı sayfaları (Altın Oğul s.62R %2.58: süs çizgisi + drop cap).
- Metin katmanlarının hataları: harf aralıklı üstbilgi (`I D E M Î R`), satır sonunda yumuşak tire (U+00AD), `BROYVN`/`BROVVN`, `Darroıv`, `Altmlar`, `Hükümdar’m`, eksik boşluklar. Geçerli kelime oranı yine de %95–99 → %85 eşiği bu katmanları "kullanılabilir" sayıyor.
- Tesseract'ın kalan hataları: büyük harfli `I` → `İ` (`PIERCE` → `PİERCE`, terim sözlüğüyle düzeltiliyor), `.` → `,`, kaybolan kesme (`Tepesi’nde` → `Tepesinde`), satır içi boşluksuz `…`. Altın Oğul'da cilt gölgesi kenarında başıboş `|`, `:` ve `;` (psm 6'da çok daha fazla).
- Kızıl Yükseliş s.122 bombeli tarama: sağ kenar satırları küçülüp kayıyor; CER %0.53 ile en zor sayfa.

**Bölüm tespiti (2026-12-04, tam kitaplar, CLI `--rapor`, ön/arka madde ve boşluk doldurma sonrası):**

| Kitap | Sayfa | Bölüm (numara dizisi) | Kısım | Kalan sorun | Sahne arası |
|---|---|---|---|---|---|
| 1 Kızıl Yükseliş | 432 | 44 (1–44) | 4/4 | — | 95 |
| 2 Altın Oğul | 490 (çift sayfa) | 51 (1 `SAVAŞ LORDLARI` ve 2 `ÇATIŞMA` numarasız, 3–51) + `TEŞEKKÜRLER` (s.486) | 2 + `KIRILMA` | 2. kısmın `KISIM` satırı çöp okunuyor (yalnız adı `KIRILMA` kalıyor); 3. kısım bulunmuyor | 96 |
| 3 Sabah Yıldızı | 555 | 65 (1–65) + `SONSÖZ` (s.545) + `TEŞEKKÜRLER` (s.547) | 4/4 | 1. ve 2. kısmın alt başlığı çöp okunuyor (`GEİER LER…`, `HEHE EAH A HM`) | 105 |
| 4 Demir Altın | 670 | 65 (1 numarasız, 2–65) + `TEŞEKKÜRLER` | 3 | — | 106 |
| 5 Karanlık Çağ | 960 | 92 (1–92) + `GİRİŞ` + `TEŞEKKÜRLER` | 4 (`III.` → `111.` okunuyor) | — | 249 |

- Numara okuma en zayıf nokta: 5↔9 (`52`→`92` art arda), 3→2, `36`→`326`, `So`, `sıl`, `Öte`, `C`, `—`; ofset onarımı ham okumadan dizileri boşluksuz kuruyor.
- Ön madde (ilk ~20 sayfa: iç kapak, künye, Dramatis Personae, renk sözlüğü, harita adları) ve arka kapak artık bölüm sayılmıyor; metinleri `Başlangıç` / son bölümde kalıyor (`--sayfalar` ile tamamen dışarıda bırakılabilir).
- Akış kontrolü (15 referans sayfa, tek sayfa akışı): CER %0.25; kalan farklar `…` yerine `...` (OCR), sayfa sınırında yarım kalan tireli kelime, OCR harf hataları.

**Stil tespiti (2026-12-07 ölçümü, `tools/measure_styles.py`, 15 referans sayfa):**
- İtalik: **İsabet %100.0 / Kapsama %98.4 / F1 %99.2** (126 TP / 0 FP / 2 FN).
- Kalın (gövde + başlık): **İsabet %100.0 / Kapsama %100.0 / F1 %100.0** (17 TP / 0 FP / 0 FN); üstbilgiler dahil tümü: %100.0 / %92.7 / F1 %96.2 (38/0/3; kaçan 3 kelime Altın Oğul s.121L üstbilgisi).
- Ortalama stil tarama süresi: ~0.39 sn/sayfa.

---

**Seri dışı kitaplar (2026-12-07 ölçümü, Martı Yayınları, CLI `--rapor`):**

Örnekler: *Kargalar Meclisi* ve *Sahte Krallık* (Leigh Bardugo, `samples/`). Her ikisi de dikey taranmış, metin katmansız ve içindekiler sayfası olmayan baskılar.

- **Ortak düzen farkları (*Kızıl Yükseliş* serisinden farklı):**
  - Bölüm başları koyu mürekkep bulutu / resimli bant içinde ters (beyaz) metin (`1 / JOOST`, `7 / MATTHIAS`). Standart OCR bu bantları okumuyor; ancak sayfanın üst %35+ kısmı üstbilgisiz boş kaldığı için `text_flow._detect_illustrated_chapters` ile bölüm başları yakalanıyor (`Bölüm 1…N`).
  - Alt ortada yaprak süslü sayfa numarası (`❧ 15 ❧` → OCR'da `SR 15 46`, `7 AE`, `AN 131 45` vb.); `_is_decorated_page_number` ile `page_number` olarak temizleniyor.
  - *Kargalar Meclisi*'nde tek/çift üstbilgi (`Leigh Bardugo` / `Kargalar Meclisi`); *Sahte Krallık*'ta üstbilgi yok (yalnız alt sayfa numarası).
  - `4. KISIM` satırında `I→İ` OCR hatası (`4. KİSİM`) görüldü; `_KEYWORDS` ve `_is_part` kapsamına alındı.

| Kitap | Sayfa | Bölüm (önce → sonra) | Kısım | Üstbilgi / Sayfa no | İçindekiler | epubcheck |
|---|---|---|---|---|---|---|
| Kargalar Meclisi | 530 | 15 → **53** (5 kısım + 46 bölüm + `TEŞEKKÜR`) | 5/6 (`4. KISIM` s.301 `OIRRI` okunuyor) | 449 üstbilgi / 449 sayfa no | Yok | 0 hata / 0 uyarı |
| Sahte Krallık | 630 | 8 → **43** (4 kısım + 38 resimli bölüm + `Hükümet`) | 4 (`2.–4.` + `©. KISIM`) | 6 üstbilgi / 551 sayfa no | Yok | 0 hata / 0 uyarı |

- Her iki kitapta da reddedilen aday gürültüsü belirgin düştü (*Kargalar Meclisi*: 50 → 4, *Sahte Krallık*: 30 → 3); 5 *Kızıl Yükseliş* kitabında gerileme yok (`48, 55, 71, 69, 98`, 0 numara boşluğu; *Altın Oğul* s.486 `TEŞEKKÜRLER` ve *Sabah Yıldızı* s.545 `SONSÖZ` / s.547 `TEŞEKKÜRLER` gerçek bölümleri eklendi).
