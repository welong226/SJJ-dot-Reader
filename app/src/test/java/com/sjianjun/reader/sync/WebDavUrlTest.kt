package com.sjianjun.reader.sync

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class WebDavUrlTest {

    @Test
    fun `自訂網址去掉結尾斜線並保留子路徑`() {
        assertEquals(
            "https://myjknote.duckdns.org/sjj-dav",
            WebDavUrls.normalizeHttpsBaseUrl("https://myjknote.duckdns.org/sjj-dav/")
        )
        assertEquals(
            "https://myjknote.duckdns.org/sjj-dav",
            WebDavUrls.normalizeHttpsBaseUrl("  https://myjknote.duckdns.org/sjj-dav  ")
        )
    }

    @Test
    fun `沒寫協定時補上 https`() {
        assertEquals(
            "https://dav.example.com/remote.php/dav",
            WebDavUrls.normalizeHttpsBaseUrl("dav.example.com/remote.php/dav/")
        )
    }

    @Test
    fun `拒絕 HTTP 與空白網址`() {
        assertThrows(WebDavException::class.java) {
            WebDavUrls.normalizeHttpsBaseUrl("http://myjknote.duckdns.org/sjj-dav/")
        }
        assertThrows(WebDavException::class.java) {
            WebDavUrls.normalizeHttpsBaseUrl("   ")
        }
    }

    @Test
    fun `pCloud 基底網址維持不變`() {
        assertEquals(
            "https://webdav.pcloud.com",
            WebDavUrls.normalizeHttpsBaseUrl("https://webdav.pcloud.com")
        )
        assertEquals(
            "https://ewebdav.pcloud.com",
            WebDavUrls.normalizeHttpsBaseUrl("https://ewebdav.pcloud.com/")
        )
    }

    @Test
    fun `子路徑與同步檔路徑正確拼接`() {
        val base = WebDavUrls.normalizeHttpsBaseUrl("https://myjknote.duckdns.org/sjj-dav/")
        assertEquals(
            "https://myjknote.duckdns.org/sjj-dav/SJJ-Reader/",
            WebDavUrls.resolve(base, "/SJJ-Reader", directory = true)
        )
        assertEquals(
            "https://myjknote.duckdns.org/sjj-dav/SJJ-Reader/sjj-sync.json",
            WebDavUrls.resolve(base, "/SJJ-Reader/sjj-sync.json")
        )
    }

    @Test
    fun `pCloud 路徑拼接與舊行為一致`() {
        val base = "https://webdav.pcloud.com"
        assertEquals(
            "https://webdav.pcloud.com/SJJ-Reader/sjj-sync.json",
            WebDavUrls.resolve(base, "/SJJ-Reader/sjj-sync.json")
        )
    }

    @Test
    fun `非預設埠會保留`() {
        assertEquals(
            "https://dav.example.com:8443/dav",
            WebDavUrls.normalizeHttpsBaseUrl("https://dav.example.com:8443/dav/")
        )
    }
}
