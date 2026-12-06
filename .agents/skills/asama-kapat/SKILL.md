---
name: asama-kapat
description: Bir geliştirme aşamasını kapatır: testleri çalıştırır, /incele ile kodu inceler, kritik/önemli bulguları düzeltir, /olc ile ölçüm alır, yalnızca 05-durum.md ve docs/KITAP_NOTLARI.md dosyalarını günceller ve git commit atar.
---

# Aşama Kapatma İş Akışı

Bir aşama tamamlandığında aşağıdaki sırayı eksiksiz uygula.

## Adımlar

1. **Testleri doğrula:** `pytest -q` çalıştır. Tüm testler yeşil olmalıdır; kalan test varsa önce düzelt.
2. **Kod incelemesi (`/incele`):** `.agents/skills/incele/SKILL.md` yönergelerini (mümkünse bağımsız bir alt ajanla) çalıştır ve bulgu raporunu al.
3. **Kritik ve önemli bulguları düzelt:** İncelemedeki tüm **Kritik** ve **Önemli** bulguları düzelt. Ardından `pytest -q` ile testlerin tekrar yeşil olduğunu doğrula.
4. **Test ve doğruluk ölçümü (`/olc`):** `.agents/skills/olc/SKILL.md` yönergelerini çalıştır; güncel test sayısı, CER/WER, epubcheck sonucu ve gerileme durumunu al.
5. **Belge güncellemesi (kapsam sınırı):**
   - **Yalnızca** `.agents/rules/05-durum.md` ve gerekiyorsa `docs/KITAP_NOTLARI.md` dosyalarını güncelle:
     - `.agents/rules/05-durum.md`: tamamlanan aşama, tarih, özetlenen modüller, test sayısı, ölçüm sonuçları ve sıradaki aşama.
     - `docs/KITAP_NOTLARI.md`: örnek kitaplardan öğrenilen yeni kalıcı gözlemler veya güncel ölçüm tabloları (değişiklik yoksa dokunma).
   - **Diğer `.agents/rules/*.md` dosyalarına dokunma** (mimari karar değişiklikleri ayrıca kullanıcı onayı gerektirir).
6. **Git commit:**
   - `git status` ve `git diff --stat` ile yalnızca amaçlanan değişikliklerin dahil olduğunu doğrula (`build/`, `samples/` gibi geçici/örnek dosyalar girmemeli).
   - Türkçe ve açıklayıcı bir mesajla commit at (ör. `Aşama N: <kısa özet>`).
   - `git push` **yapma**.
7. **Kapanış raporu:** Geçen test sayısı, düzeltilen inceleme bulguları, ölçüm sonuçları, güncellenen belgeler ve commit kimliğini kısa özet olarak bildir.
