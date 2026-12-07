/**
 * EPUBArchiver — Otomatik Rapor Toplama (Google Apps Script Web App)
 *
 * Kurulum ve yayınlama adımları için aynı klasördeki KURULUM.md dosyasına bakın.
 *
 * Script Properties (Proje Ayarları > Komut Dosyası Özellikleri):
 *   SHARED_SECRET : Güçlü rastgele paylaşılan anahtar (zorunlu)
 *   SPREADSHEET_ID: (İsteğe bağlı) Betik bir E-Tablo'ya bağlı değilse hedef tablo kimliği
 */

var FOLDER_NAME = "EPUBArchiver Raporlar";
var SHEET_NAME = "Raporlar";
var MAX_ZIP_BYTES = 20 * 1024 * 1024; // 20 MB
var DAILY_LIMIT_PER_INSTALL = 20;
var LOCK_WAIT_MS = 15000;
var ALLOWED_TYPES = { hata: true, "çökme": true, "düzeltme": true };
var ALLOWED_PDF_KINDS = { tarama: true, dijital: true, karma: true, yok: true };
var HEADERS = [
  "Zaman",
  "Tür",
  "Sürüm",
  "Windows Sürümü",
  "Kurulum Kimliği",
  "PDF Türü",
  "Yayınevi",
  "Sorun Türü",
  "Açıklama",
  "Zip Bağlantısı"
];

function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return _jsonResponse({ ok: false, error: "empty_body" });
    }

    var payload;
    try {
      payload = JSON.parse(e.postData.contents);
    } catch (err) {
      return _jsonResponse({ ok: false, error: "invalid_json" });
    }

    var props = PropertiesService.getScriptProperties();
    var expectedSecret = (props.getProperty("SHARED_SECRET") || "").trim();
    if (!expectedSecret) {
      return _jsonResponse({ ok: false, error: "server_not_configured" });
    }
    var givenSecret = String(payload.secret || "");
    if (!_constantTimeEquals(givenSecret, expectedSecret)) {
      return _jsonResponse({ ok: false, error: "unauthorized" });
    }

    var summary = payload.summary || {};
    var installId = _cleanInstallId(summary.install_id);
    if (!installId) {
      return _jsonResponse({ ok: false, error: "invalid_install_id" });
    }

    var reportType = String(summary.type || "hata").toLowerCase();
    if (!ALLOWED_TYPES[reportType]) {
      return _jsonResponse({ ok: false, error: "invalid_type" });
    }

    var pdfKind = String(summary.pdf_kind || "yok").toLowerCase();
    if (!ALLOWED_PDF_KINDS[pdfKind]) {
      pdfKind = "yok";
    }

    var zipBase64 = String(payload.zip_base64 || "");
    if (!zipBase64) {
      return _jsonResponse({ ok: false, error: "missing_zip" });
    }
    // Base64 size pre-check before decoding (~4/3 expansion)
    if (zipBase64.length > Math.ceil((MAX_ZIP_BYTES * 4) / 3) + 1024) {
      return _jsonResponse({ ok: false, error: "zip_too_large" });
    }

    var zipBytes;
    try {
      zipBytes = Utilities.base64Decode(zipBase64);
    } catch (err) {
      return _jsonResponse({ ok: false, error: "invalid_base64" });
    }
    if (!zipBytes || zipBytes.length === 0) {
      return _jsonResponse({ ok: false, error: "empty_zip" });
    }
    if (zipBytes.length > MAX_ZIP_BYTES) {
      return _jsonResponse({ ok: false, error: "zip_too_large" });
    }
    if (!_hasZipMagic(zipBytes)) {
      return _jsonResponse({ ok: false, error: "invalid_zip_header" });
    }

    var safeFilename = _sanitizeFilename(payload.filename, reportType, installId);
    var zipBlob = Utilities.newBlob(zipBytes, "application/zip", safeFilename);
    try {
      var entries = Utilities.unzip(zipBlob);
      if (!entries || entries.length === 0) {
        return _jsonResponse({ ok: false, error: "empty_zip_archive" });
      }
    } catch (err) {
      return _jsonResponse({ ok: false, error: "corrupt_zip" });
    }

    var lock = LockService.getScriptLock();
    if (!lock.tryLock(LOCK_WAIT_MS)) {
      return _jsonResponse({ ok: false, error: "server_busy" });
    }

    try {
      var quotaKey = _dailyQuotaKey(installId);
      var currentCount = _readDailyCount(quotaKey);
      if (currentCount >= DAILY_LIMIT_PER_INSTALL) {
        return _jsonResponse({ ok: false, error: "daily_limit_exceeded" });
      }

      var folder = _getOrCreateFolder(FOLDER_NAME);
      var file = folder.createFile(zipBlob);
      var fileUrl = file.getUrl();

      var sheet = _getOrCreateSheet(props);
      var nowIso = Utilities.formatDate(new Date(), "UTC", "yyyy-MM-dd'T'HH:mm:ss'Z'");
      var row = [
        _safeCell(nowIso, 64),
        _safeCell(reportType, 32),
        _safeCell(summary.app_version || "", 32),
        _safeCell(summary.windows_version || "", 128),
        _safeCell(installId, 64),
        _safeCell(pdfKind, 32),
        _safeCell(summary.publisher || "", 128),
        _safeCell(summary.issue_type || "", 64),
        _safeCell(summary.description || "", 2000),
        _safeCell(fileUrl, 512)
      ];
      sheet.appendRow(row);
      _writeDailyCount(quotaKey, currentCount + 1);

      return _jsonResponse({ ok: true, id: file.getId() });
    } finally {
      lock.releaseLock();
    }
  } catch (err) {
    return _jsonResponse({ ok: false, error: "internal_error" });
  }
}

/**
 * Formül enjeksiyonunu ("=", "+", "-", "@", sekme/satır başı vb.) önlemek için
 * E-Tablo'ya yazılan her kullanıcı metnini "'" ile başlatır.
 */
function _safeCell(value, maxLen) {
  var text = String(value === null || value === undefined ? "" : value);
  text = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (maxLen && text.length > maxLen) {
    text = text.substring(0, maxLen) + "…";
  }
  return "'" + text;
}

function _constantTimeEquals(a, b) {
  if (a.length !== b.length) {
    return false;
  }
  var diff = 0;
  for (var i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function _hasZipMagic(bytes) {
  if (bytes.length < 4) {
    return false;
  }
  var b0 = bytes[0] & 0xff;
  var b1 = bytes[1] & 0xff;
  var b2 = bytes[2] & 0xff;
  var b3 = bytes[3] & 0xff;
  return b0 === 0x50 && b1 === 0x4b && b2 === 0x03 && b3 === 0x04;
}

function _cleanInstallId(value) {
  var id = String(value || "").trim();
  if (!/^[A-Za-z0-9_-]{8,64}$/.test(id)) {
    return "";
  }
  return id;
}

function _sanitizeFilename(rawName, reportType, installId) {
  var stamp = Utilities.formatDate(new Date(), "UTC", "yyyyMMdd_HHmmss");
  var base = String(rawName || "").replace(/[^A-Za-z0-9._-]/g, "_");
  if (!base || base.length < 4) {
    base = "rapor_" + reportType + "_" + installId.substring(0, 8) + "_" + stamp + ".zip";
  }
  if (!/\.zip$/i.test(base)) {
    base += ".zip";
  }
  return base.substring(0, 120);
}

function _dailyQuotaKey(installId) {
  var day = Utilities.formatDate(new Date(), "UTC", "yyyyMMdd");
  return "quota_" + day + "_" + installId;
}

function _readDailyCount(key) {
  var cache = CacheService.getScriptCache();
  var cached = cache.get(key);
  if (cached !== null) {
    return parseInt(cached, 10) || 0;
  }
  var prop = PropertiesService.getScriptProperties().getProperty(key);
  return parseInt(prop || "0", 10) || 0;
}

function _writeDailyCount(key, value) {
  var str = String(value);
  CacheService.getScriptCache().put(key, str, 21600); // 6 saat
  PropertiesService.getScriptProperties().setProperty(key, str);
}

function _getOrCreateFolder(name) {
  var folders = DriveApp.getFoldersByName(name);
  if (folders.hasNext()) {
    return folders.next();
  }
  return DriveApp.createFolder(name);
}

function _getOrCreateSheet(props) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  if (!ss) {
    var ssId = (props.getProperty("SPREADSHEET_ID") || "").trim();
    if (!ssId) {
      throw new Error("SPREADSHEET_ID tanimli degil.");
    }
    ss = SpreadsheetApp.openById(ssId);
  }
  var sheet = ss.getSheetByName(SHEET_NAME);
  if (!sheet) {
    sheet = ss.insertSheet(SHEET_NAME);
  }
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
  }
  return sheet;
}

function _jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
