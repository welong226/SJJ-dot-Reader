package com.sjianjun.reader.module.reader.epub

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class EpubParserTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `EPUB3 解析书名作者简介封面和 NAV 目录`() {
        val file = tempFolder.newFile("book3.epub")
        EpubFixtures.writeEpub3(file)
        val book = EpubParser.parse(file)
        assertEquals("测试书名三", book.title)
        assertEquals("测试作者", book.author)
        assertEquals("这是一本测试简介。", book.description)
        assertNotNull(book.coverBytes)
        assertArrayEquals(EpubFixtures.PNG_1X1, book.coverBytes)
        assertEquals("image/png", book.coverMediaType)
        assertEquals(2, book.chapters.size)
        assertEquals("目录第一章", book.chapters[0].title)
        assertEquals("目录第二章", book.chapters[1].title)
        assertTrue(book.chapters[0].content.contains("第一段正文。"))
        assertTrue(book.chapters[1].content.contains("后续章节内容。"))
    }

    @Test
    fun `EPUB2 解析封面 meta 与 NCX 目录`() {
        val file = tempFolder.newFile("book2.epub")
        EpubFixtures.writeEpub2(file)
        val book = EpubParser.parse(file)
        assertEquals("测试书名二", book.title)
        assertEquals("二代作者", book.author)
        assertEquals("EPUB2 简介", book.description)
        assertNotNull(book.coverBytes)
        assertEquals(2, book.chapters.size)
        assertEquals("NCX 序章", book.chapters[0].title)
        assertEquals("NCX 本篇", book.chapters[1].title)
        assertTrue(book.chapters[0].content.contains("EPUB2 正文甲。"))
        assertTrue(book.chapters[1].content.contains("EPUB2 正文乙。"))
    }

    @Test
    fun `HTML 转正文保留段落并去掉脚本样式`() {
        val file = tempFolder.newFile("noise.epub")
        EpubFixtures.writeHtmlNoiseEpub(file)
        val book = EpubParser.parse(file)
        val text = book.chapters.single().content
        assertTrue(text.contains("可见段落一。"))
        assertTrue(text.contains("可见段落二。"))
        assertTrue(text.contains("\n"))
        assertFalse(text.contains("alert"))
        assertFalse(text.contains("hidden"))
        assertFalse(text.contains("color: red"))
        val direct = EpubParser.htmlToPlainText(
            "<html><head><title>t</title><style>x{}</style></head>" +
                "<body><p>甲</p><p>乙</p><script>no()</script></body></html>"
        )
        assertTrue(direct.contains("甲"))
        assertTrue(direct.contains("乙"))
        assertFalse(direct.contains("no()"))
    }

    @Test
    fun `同一 XHTML 多个目录锚点拆成多章且不丢内容`() {
        val file = tempFolder.newFile("frag.epub")
        EpubFixtures.writeFragmentEpub(file)
        val book = EpubParser.parse(file)
        assertEquals(2, book.chapters.size)
        assertEquals("上篇目录", book.chapters[0].title)
        assertEquals("下篇目录", book.chapters[1].title)
        assertTrue(book.chapters[0].content.contains("上篇段落。"))
        assertTrue(book.chapters[1].content.contains("下篇段落。"))
        assertFalse(book.chapters[0].content.contains("下篇段落。"))
    }

    @Test
    fun `缺少书名作者时回退文件名与佚名`() {
        val file = tempFolder.newFile("fallback.epub")
        EpubFixtures.writeFallbackMetaEpub(file)
        val book = EpubParser.parse(file, fallbackTitle = "来自文件名")
        assertEquals("来自文件名", book.title)
        assertEquals("佚名", book.author)
        assertEquals("从标题回退", book.chapters.single().title)
        assertTrue(book.chapters.single().content.contains("没有目录时用标题。"))
    }

    @Test
    fun `DRM 加密内容给出明确错误`() {
        val file = tempFolder.newFile("drm.epub")
        EpubFixtures.writeDrmEpub(file)
        try {
            EpubParser.parse(file)
            fail("DRM EPUB should fail")
        } catch (e: EpubParseException) {
            assertEquals(EpubParser.DRM_MESSAGE, e.message)
        }
    }

    @Test
    fun `仅字体混淆的 encryption 仍可导入`() {
        val file = tempFolder.newFile("font.epub")
        EpubFixtures.writeFontObfuscationEpub(file)
        val book = EpubParser.parse(file)
        assertEquals("字体书", book.title)
        assertTrue(book.chapters.single().content.contains("字体混淆仍应可读。"))
    }

    @Test
    fun `损坏文件给出明确错误且不崩溃`() {
        val bad = tempFolder.newFile("bad.epub")
        EpubFixtures.writeCorruptZip(bad)
        try {
            EpubParser.parse(bad)
            fail("corrupt zip should fail")
        } catch (e: EpubParseException) {
            assertEquals(EpubParser.CORRUPT_MESSAGE, e.message)
        }

        val notEpub = tempFolder.newFile("plain.zip")
        EpubFixtures.writePlainZip(notEpub)
        try {
            EpubParser.parse(notEpub)
            fail("zip without container should fail")
        } catch (e: EpubParseException) {
            assertEquals(EpubParser.CORRUPT_MESSAGE, e.message)
        }

        val garbage = tempFolder.newFile("garbage.bin")
        garbage.writeBytes("not a zip".toByteArray())
        try {
            EpubParser.parse(garbage)
            fail("garbage should fail")
        } catch (e: EpubParseException) {
            assertEquals(EpubParser.CORRUPT_MESSAGE, e.message)
        }
    }

    @Test
    fun `超长章节按上限拆分`() {
        val chapters = listOf(EpubChapter("长章", "abcdefghij"))
        val split = EpubParser.splitOversized(chapters, maxLength = 4)
        assertTrue(split.size >= 2)
        assertEquals("abcdefghij", split.joinToString("") { it.content })
    }

    @Test
    fun `识别 EPUB 扩展名 MIME 与 ZIP 容器`() {
        val epub = tempFolder.newFile("sample.epub")
        EpubFixtures.writeEpub3(epub)
        val header = epub.readBytes().copyOf(4)
        assertTrue(LocalBookFormat.isZipMagic(header))
        assertTrue(LocalBookFormat.hasEpubContainer(epub))
        assertTrue(LocalBookFormat.isEpub("foo.epub", "application/octet-stream", header, epub))
        assertTrue(LocalBookFormat.isEpub("unknown.bin", "application/epub+zip", header, epub))
        assertTrue(LocalBookFormat.isEpub("noext", "application/octet-stream", header, epub))

        val txt = tempFolder.newFile("a.txt")
        txt.writeText("hello")
        assertFalse(LocalBookFormat.isEpub("a.txt", "text/plain", txt.readBytes(), txt))

        val zip = tempFolder.newFile("a.zip")
        EpubFixtures.writePlainZip(zip)
        assertTrue(LocalBookFormat.isZipMagic(zip.readBytes().copyOf(4)))
        assertFalse(LocalBookFormat.hasEpubContainer(zip))
        assertFalse(LocalBookFormat.isEpub("a.zip", "application/zip", zip.readBytes().copyOf(4), zip))
    }
}
