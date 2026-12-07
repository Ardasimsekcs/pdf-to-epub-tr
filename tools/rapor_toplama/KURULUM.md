# EPUBArchiver — Otomatik Rapor Toplama Kurulum Kılavuzu (Google Apps Script)

Bu kılavuz, `Code.gs` betiğini kendi Google hesabınızda ücretsiz bir Google Apps Script Web App olarak nasıl yayınlayacağınızı ve EPUBArchiver derlemesine nasıl bağlayacağınızı anlatır.

> **Önemli Gizlilik Uyarısı:**
> - Google Drive'da oluşacak **`EPUBArchiver Raporlar`** klasörünü, bağlı **E-Tablo**'yu ve içine kaydedilen **`.zip` dosyalarını kimseyle paylaşmayın**; paylaşım ayarlarını varsayılan **"Kısıtlı / Yalnızca ben"** durumunda bırakın.
> - Paylaşılan anahtarı (`SHARED_SECRET`) ve Web App adresini **asla Git deposuna koymayın**.

---

## 1. Güçlü bir `SHARED_SECRET` anahtarı üretin

PowerShell'de şu komutla 32 baytlık kriptografik rastgele bir anahtar üretin ve güvenli bir yere not edin:

```powershell
.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
```

*(Örnek çıktı: `k9X2mP..._8qR4vW` — 43 karakterlik rastgele bir dize.)*

---

## 2. Google E-Tablo ve Apps Script projesini oluşturun

1. [Google Sheets](https://sheets.google.com) üzerinden yeni bir E-Tablo oluşturun (ör. adı: **`EPUBArchiver Raporlar`**).
2. Üst menüden **Uzantılar › Apps Script**'e tıklayın.
3. Açılan editörde `Code.gs` içindeki varsayılan kodu silin ve bu klasördeki [`Code.gs`](./Code.gs) dosyasının tamamını yapıştırıp kaydedin (`Ctrl+S`).
4. Sol menüden **Proje Ayarları** (dişli simgesi) › **Komut Dosyası Özellikleri (Script Properties)** › **Komut dosyası özelliği ekle** deyin:
   - Özellik: `SHARED_SECRET`
   - Değer: 1. adımda ürettiğiniz rastgele anahtar
   - **Komut dosyası özelliklerini kaydet**'e tıklayın.

---

## 3. Web App olarak yayınlayın

1. Sağ üstten **Dağıt (Deploy) › Yeni dağıtım (New deployment)** tıklayın.
2. Tür olarak **Web uygulaması (Web app)** seçin.
3. Aşağıdaki ayarları seçin:
   - **Açıklama:** `EPUBArchiver Rapor Toplama v1`
   - **Yürütme kimliği (Execute as):** **`Ben (Me)`**
     - *Neden gerekli?* Rapor `.zip` dosyasını sizin Drive klasörünüze ve özet satırını sizin E-Tablo'nuza yazabilmesi için betiğin sizin hesabınızın yetkisiyle çalışması gerekir.
   - **Erişimi olanlar (Who has access):** **`Herkes (Anyone)`**
     - *Neden gerekli?* EPUBArchiver masaüstü uygulamasındaki kullanıcıların Google oturumu açmasına gerek olmadan HTTPS `POST` isteği gönderebilmesi için uç nokta herkese açık olmalıdır. Yetkisiz gönderimler `SHARED_SECRET` doğrulaması, 20 MB sınırı, ZIP yapı kontrolü ve kurulum başına günlük 20 gönderim sınırı ile engellenir.
4. **Dağıt**'a tıklayın. İlk seferde Google izin onayı isteyecektir (**Gelişmiş › ... (güvenli değil) sayfasına git › İzin ver** — kendi yazdığınız betik olduğu için bu uyarı normaldir).
5. Oluşan **Web uygulaması URL'sini** (`https://script.google.com/macros/s/.../exec`) kopyalayın.

> **Not:** `Code.gs` üzerinde sonradan değişiklik yaparsanız **Dağıt › Dağıtımları yönet › Düzenle › Yeni sürüm** diyerek yayınlamanız gerekir; URL değişmez.

---

## 4. Depo dışı yapılandırma dosyasını oluşturun

Depoya gizli bilgi yazmamak için yapılandırma dosyasını kullanıcı profil klasörünüzde (depo dışında) oluşturun:

```
C:\Users\<kullanıcı_adınız>\.epubarchiver-telemetry.json
```

İçeriği:

```json
{
  "endpoint": "https://script.google.com/macros/s/BURAYA_KENDI_URL_NIZ/exec",
  "secret": "BURAYA_1_ADIMDA_URETTIGINIZ_SHARED_SECRET"
}
```

- İsterseniz farklı bir dosya yolu için `EPUBARCHIVER_TELEMETRY_CONFIG` ortam değişkenini ayarlayabilirsiniz.
- `build.bat` (PyInstaller ve `app-*.zip` derlemesi) bu dosyayı otomatik olarak bulup paket içine `resources/telemetry_config.json` olarak ekler; bu dosya `.gitignore` içindedir ve git'e girmez.
- Geliştirme ortamında uygulamayı doğrudan Python ile çalıştırdığınızda da EPUBArchiver bu dosyayı `%USERPROFILE%\.epubarchiver-telemetry.json` konumundan okuyarak gönderimi etkinleştirir.

---

## 5. E-Tablo sütunları ve güvenlik önlemleri

İlk rapor geldiğinde **`Raporlar`** sekmesi ve Drive'da **`EPUBArchiver Raporlar`** klasörü otomatik oluşur:

| Sütun | Açıklama |
|---|---|
| `Zaman` | UTC ISO-8601 gönderim zamanı |
| `Tür` | `hata`, `çökme` veya `düzeltme` |
| `Sürüm` | EPUBArchiver sürümü |
| `Windows Sürümü` | İşletim sistemi sürümü |
| `Kurulum Kimliği` | Kurulum başına rastgele UUID (kişisel bilgi içermez) |
| `PDF Türü` | `tarama`, `dijital`, `karma` veya `yok` |
| `Yayınevi` | Kullanıcının isteğe bağlı girdiği yayınevi |
| `Sorun Türü` | Kullanıcının seçtiği kategori |
| `Açıklama` | Kişisel yolları maskelenmiş açıklama |
| `Zip Bağlantısı` | Drive'daki özel `.zip` dosyasının bağlantısı |

- Tüm hücre değerleri `'` önekiyle yazılarak E-Tablo formül enjeksiyonu (`=`, `+`, `-`, `@`) engellenir.
- Eşzamanlı isteklerde günlük kota ve satır ekleme `LockService.getScriptLock()` ile korunur.
