# Tesseract Türkçe (`tur`) Model İnce Ayar Kılavuzu

Bu belge, EPUBArchiver'dan dışa aktarılan doğrulanmış satır görüntüleriyle (`Yardım › Eğitim Verisi Dışa Aktar…`) Tesseract 5 `tur` modelinin (`tessdata_best`) **WSL2 (Ubuntu)** üzerinde `tesstrain` ile nasıl ince ayarlanacağını, sonucun `tools/measure_accuracy.py` ile mevcut modelle nasıl karşılaştırılacağını ve doğrulanan modelin projeye nasıl ekleneceğini anlatır.

---

## 1. Eğitim verisini hazırlama (EPUBArchiver)

1. Kitabı tarayıp metnini gözden geçirdiğiniz, hatalarını düzelttiğiniz sayfaları **İşlem › Gözden Geçirildi (`Ctrl+R`)** ile `★` işaretleyin.
2. **Yardım › Eğitim Verisi Dışa Aktar…** ile arşivi (ör. `kitap_egitim_verisi.zip`) kaydedin.
   - Arşivde her satır için `<kitap>_p0012_l003.png` (deskew edilmiş 300 DPI satır görüntüsü) ve `<kitap>_p0012_l003.gt.txt` (UTF-8 doğru metin) bulunur.
   - `ORNAMENT` satırları ve PDF'in kendisi arşive eklenmez.
3. İnce ayar için anlamlı iyileşme genellikle **en az 300–500 doğrulanmış satır** (yaklaşık 15–20 sayfa) ile başlar; farklı yazı tipleri/taramalar karıştırılırsa model tek bir kitaba aşırı uyum (overfit) yapmaz.

---

## 2. WSL2 (Ubuntu) ortamının kurulumu

Windows PowerShell'de WSL2 Ubuntu terminalini açın ve gerekli paketleri kurun:

```bash
sudo apt update
sudo apt install -y \
  tesseract-ocr libtesseract-dev libleptonica-dev \
  build-essential git python3 python3-pip unzip bc
```

> `tesseract --version` çıktısında **5.x** ve `lstmtraining --version` komutunun çalıştığını doğrulayın (`lstmtraining` gelmezse `sudo apt install -y tesseract-ocr-all` yerine `tesseract-ocr` eğitim araçlarının bulunduğu paketi veya kaynaktan derlemeyi kullanın).

`tesstrain` deposunu klonlayın:

```bash
mkdir -p ~/ocr_egitim && cd ~/ocr_egitim
git clone https://github.com/tesseract-ocr/tesstrain.git
cd tesstrain
python3 -m pip install --user -r requirements.txt
```

Temel `tur.traineddata` (`tessdata_best`) dosyasını EPUBArchiver deposundan kopyalayın (Windows `D:\pdf_to_epub` yolu WSL'de `/mnt/d/pdf_to_epub` olarak görünür):

```bash
mkdir -p data/tur
cp /mnt/d/pdf_to_epub/resources/tessdata/tur.traineddata data/tur.traineddata
```

---

## 3. Eğitim verisini `tesstrain` dizinine yerleştirme

EPUBArchiver'dan dışa aktardığınız bir veya birden fazla `.zip` dosyasını `data/<MODEL_NAME>-ground-truth/` klasörüne açın (örnek model adı: `tur_roman`):

```bash
MODEL=tur_roman
mkdir -p "data/${MODEL}-ground-truth"
unzip -o /mnt/d/egitim/kitap_egitim_verisi.zip "*.png" "*.gt.txt" -d "data/${MODEL}-ground-truth"
```

Satır sayısını kontrol edin:

```bash
ls "data/${MODEL}-ground-truth"/*.gt.txt | wc -l
```

---

## 4. İnce ayar (fine-tuning) çalıştırma

`START_MODEL=tur` vererek mevcut `tessdata_best/tur.traineddata` ağırlıklarından devam edin. Sıfırdan eğitim yerine ince ayar çok daha az veriyle yüksek doğruluk verir ve Türkçe sözlük bilgisini korur:

```bash
make training \
  MODEL_NAME=tur_roman \
  START_MODEL=tur \
  TESSDATA=data \
  RATIO_TRAIN=0.90 \
  MAX_ITERATIONS=1000 \
  LEARNING_RATE=0.0001
```

Önerilen parametre notları:
- `MAX_ITERATIONS`: 300–1000 satır için `400`–`1000` iterasyon yeterlidir. Çok yüksek iterasyon (ör. `5000+`) modelin diğer kitaplarda unutmasına (catastrophic forgetting) yol açabilir.
- `LEARNING_RATE=0.0001`: ince ayar için güvenli, küçük adım boyu.
- Eğitim bittiğinde oluşan model: `data/tur_roman.traineddata`.

İsteğe bağlı olarak birden fazla kontrol noktasını (`MAX_ITERATIONS=400`, `800`, `1200`) kıyaslayabilirsiniz.

---

## 5. `measure_accuracy.py` ile eski ve yeni modeli karşılaştırma

Windows tarafında, EPUBArchiver proje kökünde (`D:\pdf_to_epub`) önce **mevcut modelin** taban ölçümünü alın:

```powershell
.venv\Scripts\python tools\measure_accuracy.py --kaynak ocr --json build\olcum_eski.json
```

Ardından mevcut `resources\tessdata\tur.traineddata` dosyasını yedekleyip yeni eğitilen modeli geçici olarak yerine kopyalayın ve aynı ölçümü tekrarlayın:

```powershell
Copy-Item resources\tessdata\tur.traineddata build\tur.traineddata.eski
Copy-Item \\wsl$\Ubuntu\home\<kullanici>\ocr_egitim\tesstrain\data\tur_roman.traineddata resources\tessdata\tur.traineddata
.venv\Scripts\python tools\measure_accuracy.py --kaynak ocr --json build\olcum_yeni.json
```

İki JSON çıktısını hızlıca karşılaştırın:

```powershell
.venv\Scripts\python -c "import json; a=json.load(open('build/olcum_eski.json',encoding='utf-8'))['books']; b=json.load(open('build/olcum_yeni.json',encoding='utf-8'))['books']; [print(f'{k:45s} CER {a[k][\"cer\"]:.2%} -> {b[k][\"cer\"]:.2%} | WER {a[k][\"wer\"]:.2%} -> {b[k][\"wer\"]:.2%}') for k in sorted(a) if k.endswith('|ocr')]"
```

**Kabul ölçütü:**
- Toplam CER ve WER düşmüş (veya en azından hedef kitaplarda belirgin düşüp diğer örnek kitaplarda gerilememiş) olmalıdır.
- Yeni model daha kötüyse yedeği geri yükleyin:

```powershell
Copy-Item build\tur.traineddata.eski resources\tessdata\tur.traineddata
```

---

## 6. Doğrulanan modeli projeye ve pakete alma

1. `resources/tessdata/tur.traineddata` dosyasının yeni model olduğundan emin olun (`osd.traineddata` dosyasına dokunulmaz).
2. Tüm birim testlerini çalıştırın:
   ```powershell
   .venv\Scripts\python -m pytest
   ```
3. Ölçüm sonucunu (eski/yeni CER ve WER, kaç satırla eğitildiği) `docs/KITAP_NOTLARI.md` dosyasına kaydedin.
4. Yeni paketi ve kurulum programını üretmek için `build.bat` çalıştırın — `epubarchiver.spec`, `resources/tessdata/` klasörünü otomatik olarak pakete dahil eder.
