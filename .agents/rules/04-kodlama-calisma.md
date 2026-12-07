---
trigger: always_on
description: EPUBArchiver kodlama standartları, çalışma kuralları ve aşama bitiş ölçütleri (§6–8).
---

## 6. Kodlama standartları

- Nesne yönelimli, `dataclass` ve tip ipuçları. Her modülün tek bir sorumluluğu olur.
- Gereksiz satır içi yorum yok. Docstring yalnızca bariz olmayan algoritmalarda.
- Placeholder, `pass` ile boş bırakılmış fonksiyon veya `TODO` ile teslim yok. Her aşama çalışır durumda biter.
- `logging`: `%LOCALAPPDATA%\EPUBArchiver\logs\app.log` (dönen dosya, 5×1 MB). Beklenmeyen istisnalar kullanıcıya anlaşılır bir mesajla gösterilir ve loga tam traceback yazılır.
- Testler `pytest` ile. Algoritmik modüller (`turkish`, `text_flow`, `epub_builder`, `project_store`) için birim testleri zorunlu.
- Bağımlılıklar `requirements.txt` içinde sürüm sabitlenmiş olarak tutulur.

## 7. Çalışma kuralları

- Her aşamaya **plan moduyla** başla, planı kullanıcıya onaylat, sonra kod yaz.
- Aşama bitişi (`/asama-kapat`): testler yeşil → `/incele` → kritik/önemli bulguları düzelt → `/olc` → `.agents/rules/05-durum.md` (ve gerekiyorsa `docs/KITAP_NOTLARI.md`) dosyalarını güncelle → git commit.
- Örnek kitaplardan öğrenilen kalıcı bilgiler (sık karışan kelimeler, üstbilgi düzenleri, ölçülen doğruluk) `docs/KITAP_NOTLARI.md` dosyasına eklenir.
- Mimari kararı değiştirmeden önce kullanıcıya sor ve kararı ilgili `.agents/rules/` dosyasına işle.
- **`epubcheck` kuralı:** `epubcheck` gerektiren testleri (`test_epubcheck_reports_no_errors`) ve kitap doğrulamalarını bu ortamda kendin çalıştırma (Java sandbox içinde takılıyor); bunun yerine kullanıcının kendi PowerShell'inde çalıştırması gereken komutu ver ve sonucu bekle.

## 8. Aşamalar ve bitiş ölçütleri

1. **Motor çekirdeği:** models, turkish, image_processing, text_layer, ocr, project_store, `tools/measure_accuracy.py`. *Bitiş:* örnek sayfalarda CER ölçülüp raporlandı, proje dosyası kaydet/yükle testi geçiyor.
2. **Metin akışı + EPUB:** text_flow, epub_builder, `epub_uretici.py` CLI (`python epub_uretici.py kitap.pdf -o kitap.epub`). *Bitiş:* örnek kitaptan epubcheck'ten 0 hatayla geçen EPUB çıktı.
3. **Arayüz:** tema, ana pencere, sayfa görünümü, ROI, Ctrl+Tık, BulkWorker, ayarlar. *Bitiş:* arayüzden bir kitap baştan sona EPUB'a dönüştürüldü, arayüz donmuyor.
4. **Stil sistemi:** style_detector, global tarama, StyleReviewDialog, XHTML entegrasyonu. *Bitiş:* örnek kitapta italik tespitinin isabet ve kapsama oranı raporlandı, onaylananlar EPUB'da `<i>`/`<b>` olarak görünüyor.
5. **Cila + paket:** şüpheli kelimeler arasında gezinme, bul/değiştir, geri al/yinele, PyInstaller paketi. *Bitiş:* Python kurulu olmayan temiz bir Windows'ta `.exe` çalışıyor.
