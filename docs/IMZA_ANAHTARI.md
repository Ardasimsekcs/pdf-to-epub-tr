# Güncelleme İmza Anahtarı (Ed25519) Yönetimi

EPUBArchiver'ın küçük güncelleme paketleri (`app-X.Y.Z.zip`), hem otomatik güncelleme hem de elle **Yardım › Güncelleme Yükle…** sırasında denetlenmiş `cryptography` kütüphanesinin **Ed25519 dijital imzası** (`.sig`) ile doğrulanır. İmzası olmayan veya geçersiz olan paketler güvenlik gereği reddedilir.

## 1. Anahtar dosyası biçimi ve üretme (yalnızca bir kez)

- **Özel anahtar (`%USERPROFILE%\.epubarchiver-signing.key`):** Tek satır **64 hex karakter** (ham 32 bayt Ed25519 özel anahtar tohumu; UTF-8 düz metin).
- **Açık anahtar (`epubarchiver/signing_key.py` → `UPDATE_PUBLIC_KEY_HEX`):** Tek satır **64 hex karakter** (ham 32 bayt Ed25519 açık anahtar).
- **İmza dosyası (`app-X.Y.Z.zip.sig`):** `<128_hex_karakter_imza>  app-X.Y.Z.zip` (64 bayt ham Ed25519 imzası).

```powershell
.venv\Scripts\python build_scripts\build_app_zip.py --init-key
```

Bu komut:
1. Özel anahtarı depo dışına **`%USERPROFILE%\.epubarchiver-signing.key`** dosyasına yazar (mevcut bir anahtar varsa üzerine yazmaz).
2. Karşılık gelen açık anahtarı **`epubarchiver/signing_key.py`** (`UPDATE_PUBLIC_KEY_HEX`) içine işler.

Açık anahtar (`epubarchiver/signing_key.py`) depoya commit edilir ve programa gömülür. Özel anahtar (`.epubarchiver-signing.key`) `.gitignore` kapsamındadır ve **asla depoya girmez**.

## 2. Özel anahtarı yedekleme — KRİTİK

> **UYARI:** `%USERPROFILE%\.epubarchiver-signing.key` dosyasını mutlaka güvenli, çevrimdışı bir yere (ör. şifreli parola yöneticisi veya şifreli yedek disk) yedekleyin!
>
> - **Anahtar kaybolursa mevcut kullanıcılara yeni güncelleme gönderilemez:** Kurulu uygulamalarda eski açık anahtar gömülü olduğundan yeni bir anahtarla imzalanan `app-*.zip` paketleri reddedilir. Kullanıcıların yeni açık anahtarı içeren tam kurulum programını (`EPUBArchiver-Kurulum-X.Y.Z.exe`) elle yeniden kurması gerekir.
> - **Anahtar sızarsa** üçüncü taraflar sahte güncelleme imzalayabilir; bu yüzden dosyayı kimseyle paylaşmayın ve Git'e eklemeyin.

## 3. Sürüm yayınlarken

`build.bat` çalıştırıldığında `dist\` klasöründe şu üç dosya birlikte üretilir:
- `app-X.Y.Z.zip`
- `app-X.Y.Z.zip.sha256`
- `app-X.Y.Z.zip.sig`

GitHub Release oluştururken bu **üç dosyanın tamamını** (ve tam kurulum için `EPUBArchiver-Kurulum-X.Y.Z.exe` dosyasını) release varlıklarına (assets) yükleyin.
