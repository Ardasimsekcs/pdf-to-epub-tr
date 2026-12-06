---
trigger: always_on
description: EPUBArchiver güncel geliştirme durumu ve sıradaki aşama.
---

## Durum

- Aşama 1 — motor çekirdeği **tamam** (2026-12-04). models, turkish, image_processing (çift sayfa bölme dahil), text_layer, ocr (Tesseract, postprocess), project_store, pipeline, `tools/measure_accuracy.py`. 141 test yeşil. Örneklerde OCR CER %0.19 / WER %1.06 (10 referans sayfa).
- Aşama 2 — metin akışı + EPUB **tamam** (2026-12-04). text_flow (analiz + akış), epub_builder, converter, `epub_uretici.py` CLI; pipeline'da drop cap ve bölüm numarası kurtarma (§3.4b). 187 test yeşil. 5 kitabın tamamı (3107 sayfa) EPUB'a dönüştürüldü, epubcheck 0 hata / 0 uyarı. 15 referans sayfada akış CER %0.25. Tüm kitaplarda gövdeye giren üstbilgi 121'den 5'e indi (kalan: ağır bozuk OCR, sayfa ortasına düşen 2 üstbilgi, ön/arka kapak metni). OCR CER 15 sayfada %0.32 / WER %1.25 (gerileme yok).
- Sıradaki: Aşama 3 — arayüz. Kindle denemesi (Send to Kindle / Kindle Previewer 3) kullanıcıda.
- Örnek PDF'ler: `samples/` (5 kitap), referanslar `samples/dogru/` — kullanıcı kontrolü bekliyor. Detaylı kitap ölçümleri ve gözlemleri: `docs/KITAP_NOTLARI.md`.
