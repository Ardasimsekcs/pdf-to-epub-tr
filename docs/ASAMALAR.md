# Aşama Başlangıç Komutları

Her aşamayı **yeni bir Claude Code oturumunda** başlat. Plan modunu aç (Shift+Tab), ilgili komutu yapıştır, planı oku ve onayla.

---

## Hazırlık (bir kez)

1. Python 3.12 (python.org, "Add to PATH" işaretli) ve Git kur.
2. Tesseract 5 kur (UB Mannheim Windows sürümü). Ardından `tessdata_best` deposundan `tur.traineddata` ve `osd.traineddata` dosyalarını indirip `C:\Program Files\Tesseract-OCR\tessdata\` içine koy (varsa üzerine yaz).
3. Java (epubcheck için) kur. epubcheck'i indirip `tools/epubcheck/` klasörüne aç.
4. Örnek PDF'leri `samples/` içine koy. Doğru hâlini yazdığın sayfaları `samples/dogru/<kitap>_s<sayfa>.txt` olarak kaydet. İtalikleri `<i>…</i>` ile işaretle.
5. Proje klasöründe: `git init`
6. Agent dosyalarını yerine taşı: `docs/agents/` içindeki iki `.md` dosyasını `.claude/agents/` klasörüne kopyala (klasör yoksa oluştur). İstersen Claude Code'un ilk oturumunda "docs/agents içindeki dosyaları .claude/agents'a taşı" de, o yapar.

---

## Aşama 1 — Motor çekirdeği

```
CLAUDE.md'yi oku. Aşama 1'e başlıyoruz (bkz. CLAUDE.md §8).
Bir sanal ortam (.venv) ve sürüm sabitlenmiş requirements.txt oluştur.
Şu modülleri yaz: epubarchiver/models.py, turkish.py, image_processing.py,
text_layer.py, ocr/ (base, tesseract_engine, postprocess), project_store.py
ve tools/measure_accuracy.py. Hepsine birim testi ekle.
Önce Tesseract'ın ve tur dilinin kurulu olduğunu doğrula.
Bitince samples/ içindeki örneklerde doğruluğu ölç; en sık hataları ve
iyileştirme önerilerini raporla. Kitaba özgü bulguları CLAUDE.md'deki
"Kitap notları" bölümüne yaz.
```

## Aşama 2 — Metin akışı ve EPUB

```
CLAUDE.md'yi oku. Aşama 2'ye başlıyoruz.
epubarchiver/text_flow.py ve epub_builder.py modüllerini, epub_uretici.py
CLI girişini yaz (§3.5 ve §3.6'daki sıraya ve kurallara birebir uy).
resources/tr_kelimeler.txt için açık lisanslı bir Türkçe kelime listesi
öner ve kaynağını bana sor.
Örnek kitaplardan EPUB üret ve epubcheck'ten 0 hatayla geçir.
Bölüm tespitinin hangi başlıkları bulup hangilerini kaçırdığını listele.
```

## Aşama 3 — Arayüz

```
CLAUDE.md'yi oku. Aşama 3'e başlıyoruz.
PyQt6 arayüzünü yaz: ui/theme.py, settings.py, page_view.py, workers.py
(BulkWorker), main_window.py ve EPUBArchiverApp.py girişi (§3.7).
Menüler: Dosya (PDF aç, proje aç/kaydet, EPUB dışa aktar), Kitap
(meta veri, kapak), İşlem (seçili sayfaları/tümünü tara, iptal).
İlerleme çubuğu ve durum çubuğu olsun. Uygulamayı çalıştırıp benim
denememi iste; bulduğum sorunları düzelt.
```

## Aşama 4 — Stil sistemi

```
CLAUDE.md'yi oku. Aşama 4'e başlıyoruz.
epubarchiver/style_detector.py (§3.4) ve ui/style_review_dialog.py yaz.
"Global Style Scan" menü komutunu ekle ve onaylanan stilleri EPUB'a bağla.
samples/dogru/ içindeki <i> işaretlerine göre italik tespitinin isabet
(precision) ve kapsama (recall) oranını ölç, eşik değerlerini buna göre ayarla.
```

## Aşama 5 — Cila ve paket

```
CLAUDE.md'yi oku. Aşama 5'e başlıyoruz.
Şunları ekle: düşük güvenli kelimeler arasında "sonraki şüpheli" gezinmesi,
bul/değiştir, geri al/yinele (QUndoStack), meta veri düzenleme penceresi.
Ardından PyInstaller --onedir --windowed paketi hazırla: Tesseract, tur ve
osd dosyaları içinde olsun (§5). build.bat betiği yaz. Paketi Tesseract'ın
PATH'te olmadığı bir ortamda test et.
Son olarak kullanıcı için Türkçe, kısa bir KULLANIM.md yaz.
```

---

## Her aşamanın sonunda

```
Aşamayı kapatıyoruz: testleri çalıştır, kod-inceleyici agent'ını çağır ve
kritik/önemli bulguları düzelt. Ardından test-olcum agent'ını çağır.
Sonra commit at ve CLAUDE.md'deki Durum bölümünü güncelle.
```
