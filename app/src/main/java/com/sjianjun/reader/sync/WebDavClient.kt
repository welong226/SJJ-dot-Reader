package com.sjianjun.reader.sync

import okhttp3.Credentials
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

/**
 * WebDAV 操作失敗時拋出的例外，message 已經是可直接顯示給使用者的文字。
 */
class WebDavException(message: String, val statusCode: Int = -1) : IOException(message)

/**
 * 最小的 WebDAV 客戶端：PROPFIND、MKCOL、PUT、GET，使用 HTTP Basic Auth。
 *
 * 注意：不要共用 Http.kt 的 okClient，那個 client 信任全部憑證；
 * 同步要傳帳號密碼，必須用預設憑證驗證的 client。
 */
class WebDavClient(
    baseUrl: String,
    private val username: String,
    private val password: String,
    requireHttps: Boolean = true
) {
    private val baseUrl: String = if (requireHttps) {
        WebDavUrls.normalizeHttpsBaseUrl(baseUrl)
    } else {
        baseUrl.trim().trimEnd('/')
    }

    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    private fun requestBuilder(url: String): Request.Builder =
        Request.Builder()
            .url(url)
            .header("Authorization", Credentials.basic(username, password, Charsets.UTF_8))

    private fun fileUrl(path: String) = WebDavUrls.resolve(baseUrl, path, directory = false)

    private fun dirUrl(path: String) = WebDavUrls.resolve(baseUrl, path, directory = true)

    /**
     * 以 PROPFIND Depth:0 檢查遠端資源是否存在。
     * 207 / 200 視為存在；404 視為不存在。
     */
    fun exists(path: String, directory: Boolean = false): Boolean {
        val url = if (directory) dirUrl(path) else fileUrl(path)
        val body = PROPFIND_BODY.toRequestBody("application/xml".toMediaType())
        val request = requestBuilder(url)
            .method("PROPFIND", body)
            .header("Depth", "0")
            .build()
        client.newCall(request).execute().use { response ->
            when (response.code) {
                200, 207 -> return true
                404 -> return false
                else -> throwException(response.code, "檢查遠端路徑失敗")
            }
        }
    }

    /**
     * 確保遠端目錄存在。先 PROPFIND，沒有再 MKCOL。
     * 目錄已存在時標準 WebDAV / pCloud 常回 405，視為成功。
     */
    fun ensureDirectory(path: String) {
        val alreadyExists = runCatching { exists(path, directory = true) }.getOrElse { error ->
            if (error is WebDavException && error.statusCode == 401) throw error
            false
        }
        if (alreadyExists) return
        val request = requestBuilder(dirUrl(path)).method("MKCOL", null).build()
        client.newCall(request).execute().use { response ->
            if (response.isSuccessful || response.code == 405) return
            throwException(response.code, "建立目錄失敗")
        }
    }

    /** 上傳檔案，覆蓋同名檔案。 */
    fun upload(path: String, bytes: ByteArray) {
        val request = requestBuilder(fileUrl(path))
            .put(bytes.toRequestBody("application/json".toMediaType()))
            .build()
        client.newCall(request).execute().use { response ->
            if (response.isSuccessful) return
            throwException(response.code, "上傳失敗")
        }
    }

    /** 下載檔案。 */
    fun download(path: String): ByteArray {
        val request = requestBuilder(fileUrl(path)).get().build()
        client.newCall(request).execute().use { response ->
            if (response.isSuccessful) {
                return response.body?.bytes() ?: throw WebDavException("下載失敗：空回應")
            }
            if (response.code == 404) throw WebDavException("雲端還沒有同步檔，請先上傳", 404)
            throwException(response.code, "下載失敗")
        }
    }

    private fun throwException(code: Int, action: String): Nothing {
        if (code == 401) throw WebDavException("帳號或密碼錯誤", 401)
        throw WebDavException("$action：HTTP $code", code)
    }

    companion object {
        private const val PROPFIND_BODY =
            """<?xml version="1.0" encoding="utf-8"?><propfind xmlns="DAV:"><prop><resourcetype/></prop></propfind>"""
    }
}
