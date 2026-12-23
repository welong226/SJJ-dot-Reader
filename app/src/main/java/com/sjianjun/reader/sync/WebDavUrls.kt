package com.sjianjun.reader.sync

import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

/**
 * WebDAV 網址正規化與路徑拼接。
 *
 * 自訂伺服器可能帶路徑前綴，例如 `https://myjknote.duckdns.org/sjj-dav/`；
 * 同步檔仍放在該前綴底下的 `/SJJ-Reader/sjj-sync.json`。
 */
object WebDavUrls {
    /**
     * 把使用者輸入收成沒有結尾斜線的 HTTPS 基底網址。
     * 允許子路徑；拒絕空白、非 HTTPS、以及缺少主機的輸入。
     */
    fun normalizeHttpsBaseUrl(raw: String?): String {
        val trimmed = raw?.trim().orEmpty()
        if (trimmed.isEmpty()) {
            throw WebDavException("請填入 WebDAV 伺服器網址")
        }
        val withScheme = if (trimmed.contains("://")) trimmed else "https://$trimmed"
        val parsed = withScheme.toHttpUrlOrNull()
            ?: throw WebDavException("WebDAV 伺服器網址無效")
        if (!parsed.isHttps) {
            throw WebDavException("WebDAV 伺服器必須使用 HTTPS")
        }
        if (parsed.host.isBlank()) {
            throw WebDavException("WebDAV 伺服器網址無效")
        }
        return canonicalize(parsed)
    }

    /**
     * 把遠端路徑接到基底網址後面。
     * [directory] 為 true 時補上結尾斜線，符合多數 WebDAV 對集合資源的要求。
     */
    fun resolve(baseUrl: String, path: String, directory: Boolean = false): String {
        val base = baseUrl.trim().trimEnd('/')
        val suffix = when {
            path.isBlank() || path == "/" -> ""
            path.startsWith("/") -> path
            else -> "/$path"
        }
        val joined = if (suffix.isEmpty()) base else base + suffix.trimEnd('/')
        return if (directory) "$joined/" else joined
    }

    private fun canonicalize(url: HttpUrl): String {
        val port = if (url.port != 443) ":${url.port}" else ""
        val encodedPath = url.encodedPath.trimEnd('/')
        return "https://${url.host}$port$encodedPath"
    }
}
