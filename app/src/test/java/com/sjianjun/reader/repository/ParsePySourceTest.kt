package com.sjianjun.reader.repository

import com.sjianjun.reader.bean.BookSource
import com.sjianjun.reader.bean.SourceUrl
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/**
 * 书源导入：单个 .py 脚本走和粘贴脚本相同的字段，原有 pySource JSON 批量导入保持不变。
 */
class ParsePySourceTest {

    private val script = """
        def search(query):
            return []

        def getDetails(url, lastChapterUrl):
            return {"url": url, "title": "t", "author": "a", "chapterList": []}

        def getChapterContent(url):
            return "正文"

        if __name__ == "__main__":
            print("local test")
    """.trimIndent()

    @Test
    fun `本地py文件按文件名建成书源并去掉测试代码`() {
        val dest = mutableListOf<BookSource>()
        val url = "content://com.android.externalstorage.documents/document/primary%3ADownload%2F%E7%AC%94%E8%B6%A3%E9%98%81.py"
        val ok = parsePySource(SourceUrl(url, "自建书源"), script, dest)

        assertTrue(ok)
        assertEquals(1, dest.size)
        val source = dest.single()
        assertEquals("笔趣阁", source.name)
        assertEquals("自建书源", source.group)
        assertEquals("自建书源:笔趣阁", source.id)
        assertEquals(BookSource.Language.py, source.lauanage)
        assertEquals(1L, source.version)
        assertTrue(source.enable)
        assertEquals(-1L, source.requestDelay)
        assertEquals("", source.comment)
        assertTrue(source.js.contains("def getDetails"))
        assertTrue(source.js.contains("def getChapterContent"))
        assertFalse(source.js.contains("if __name__"))
        assertFalse(source.js.contains("local test"))
        assertTrue(source.js.endsWith("\n"))
    }

    @Test
    fun `http脚本地址用最后一段文件名`() {
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(
            SourceUrl("https://example.com/sources/笔趣阁.py?raw=1", "网络"),
            script,
            dest
        )
        assertTrue(ok)
        assertEquals("笔趣阁", dest.single().name)
        assertEquals("网络:笔趣阁", dest.single().id)
    }

    @Test
    fun `只有getChapterContent的脚本也能导入`() {
        val body = "def getChapterContent(url):\n    return 'x'\n"
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(SourceUrl("file:///tmp/only.py", "自建书源"), body, dest)
        assertTrue(ok)
        assertEquals("only", dest.single().name)
    }

    @Test
    fun `不是书源脚本时失败且不新增`() {
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(SourceUrl("file:///tmp/readme.py", "自建书源"), "print('hi')\n", dest)
        assertFalse(ok)
        assertTrue(dest.isEmpty())
    }

    @Test
    fun `文件名取不出来时用导入书源`() {
        assertEquals("导入书源", extractSourceNameFromUrl("content://authority"))
        assertEquals("test", extractSourceNameFromUrl("content://auth/document/abc%2Ftest.py"))
    }

    @Test
    fun `zip里每个py按文件名建成书源`() {
        val zip = zipOf(
            "天天小說（优+++）__www.example.com.py" to script,
            "天天小說（优+++）__other.example.com.py" to script,
            "subdir/笔趣阁.py" to script,
            "__pycache__/skip.py" to script,
            "notes.txt" to script,
            "not_source.py" to "print('hi')\n"
        )
        val dest = mutableListOf<BookSource>()
        val ok = parseZipPySources(SourceUrl("content://local/sources.zip", "自建书源"), zip, dest)

        assertTrue(ok)
        assertEquals(listOf("天天小說（优+++）", "天天小說（优+++）", "笔趣阁"), dest.map { it.name })
        assertTrue(dest.all { it.group == "自建书源" && it.lauanage == BookSource.Language.py })
        assertEquals("自建书源:天天小說（优+++）__www.example.com", dest[0].id)
        assertEquals("自建书源:天天小說（优+++）__other.example.com", dest[1].id)
        assertEquals("自建书源:笔趣阁", dest[2].id)
        assertFalse(dest[0].js.contains("if __name__"))
        assertEquals("天天小說（优+++）", sourceNameFromStem("天天小說（优+++）__www.example.com"))
        assertEquals("笔趣阁", sourceNameFromStem("笔趣阁"))
    }

    @Test
    fun `空zip或没有py书源时失败`() {
        val dest = mutableListOf<BookSource>()
        val ok = parseZipPySources(
            SourceUrl("content://local/empty.zip", "自建书源"),
            zipOf("readme.txt" to "hello"),
            dest
        )
        assertFalse(ok)
        assertTrue(dest.isEmpty())
    }

    private fun zipOf(vararg entries: Pair<String, String>): ByteArray {
        val out = ByteArrayOutputStream()
        ZipOutputStream(out, Charsets.UTF_8).use { zip ->
            entries.forEach { (name, text) ->
                zip.putNextEntry(ZipEntry(name))
                zip.write(text.toByteArray(Charsets.UTF_8))
                zip.closeEntry()
            }
        }
        return out.toByteArray()
    }

    @Test
    fun `网页HTML不是书源拒绝导入`() {
        // GitHub blob 链接下到的是整页 HTML，里面含 def getDetails 字样也不能存
        val html = "<!DOCTYPE html>\n<html><body>def getDetails(url, last): pass</body></html>"
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(
            SourceUrl("https://github.com/welong226/SJJ-dot-Reader/blob/master/book-sources/x.py", "订阅"),
            html, dest
        )
        assertFalse(ok)
        assertTrue(dest.isEmpty())
        assertTrue(isHtmlBody("  <html lang=\"en\">"))
        assertFalse(isHtmlBody(script))
    }

    @Test
    fun `脚本异常巨大拒绝导入`() {
        val huge = script + "\n# " + "x".repeat(MAX_SOURCE_SCRIPT_CHARS)
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(SourceUrl("https://example.com/x.py", "订阅"), huge, dest)
        assertFalse(ok)
        assertTrue(dest.isEmpty())
    }

    @Test
    fun `GitHub blob链接改写成raw链接`() {
        assertEquals(
            "https://raw.githubusercontent.com/welong226/SJJ-dot-Reader/master/book-sources/x.py",
            normalizeSourceUrl("https://github.com/welong226/SJJ-dot-Reader/blob/master/book-sources/x.py")
        )
        assertEquals(
            "https://raw.githubusercontent.com/a/b/main/x.py",
            normalizeSourceUrl("https://github.com/a/b/raw/main/x.py")
        )
        // 非 GitHub 文件页链接原样返回
        assertEquals(
            "https://example.com/sources.json",
            normalizeSourceUrl("https://example.com/sources.json")
        )
        assertEquals(
            "https://github.com/welong226/SJJ-dot-Reader",
            normalizeSourceUrl("https://github.com/welong226/SJJ-dot-Reader")
        )
    }

    @Test
    fun `原有pySource JSON批量导入不变`() {
        val json = """
            {
              "pySource": [
                {
                  "comment": "备注",
                  "source": "旧书源",
                  "js": "def getDetails(url, last):\n    pass\n",
                  "version": 3,
                  "enable": false,
                  "requestDelay": 1000
                }
              ]
            }
        """.trimIndent()
        val dest = mutableListOf<BookSource>()
        val ok = parsePySource(SourceUrl("https://example.com/sources.json", "订阅"), json, dest)
        assertTrue(ok)
        assertEquals(1, dest.size)
        val source = dest.single()
        assertEquals("旧书源", source.name)
        assertEquals("订阅", source.group)
        assertEquals("订阅:旧书源", source.id)
        assertEquals(3L, source.version)
        assertFalse(source.enable)
        assertEquals(1000L, source.requestDelay)
        assertEquals("备注", source.comment)
        assertEquals(BookSource.Language.py, source.lauanage)
        assertTrue(source.js.contains("def getDetails"))
    }
}
