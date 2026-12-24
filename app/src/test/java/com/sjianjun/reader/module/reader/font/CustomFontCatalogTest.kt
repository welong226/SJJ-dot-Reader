package com.sjianjun.reader.module.reader.font

import com.sjianjun.reader.bean.FontInfo
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class CustomFontCatalogTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `import copies a valid ttf and lists it by display name`() {
        val catalog = newCatalog()
        val record = catalog.importFont("霞鹜文楷", "lxgw.ttf", write = { dest ->
            dest.writeBytes(FontFileInspectorTest.ttfHeader())
        }, validate = { })

        assertEquals("霞鹜文楷", record.displayName)
        assertTrue(record.fileName.endsWith(".ttf"))
        val listed = catalog.listFontInfos()
        assertEquals(1, listed.size)
        assertEquals("霞鹜文楷", listed[0].name)
        assertTrue(File(listed[0].path!!).isFile)
        assertFalse(listed[0].isAsset)
    }

    @Test
    fun `import uses magic bytes when the source name has no extension`() {
        val catalog = newCatalog()
        val record = catalog.importFont("无后缀字体", "document-id", write = { dest ->
            dest.writeBytes(FontFileInspectorTest.otfHeader())
        }, validate = { })
        assertTrue(record.fileName.endsWith(".otf"))
    }

    @Test
    fun `import rejects woff and does not keep a leftover file`() {
        val catalog = newCatalog()
        try {
            catalog.importFont("网页字体", "demo.woff", write = { dest ->
                dest.writeBytes(FontFileInspectorTest.woffHeader())
            }, validate = { fail("validate should not run for WOFF") })
            fail("WOFF import should fail")
        } catch (e: FontLoadException) {
            assertTrue(e.message!!.contains("WOFF"))
        }
        assertTrue(catalog.list().isEmpty())
        val leftovers = catalog.fontDir().listFiles().orEmpty().filter { it.name != CustomFontCatalog.CATALOG_FILE_NAME }
        assertTrue(leftovers.isEmpty())
    }

    @Test
    fun `failed typeface validation deletes the copied file`() {
        val catalog = newCatalog()
        try {
            catalog.importFont("坏字体", "bad.ttf", write = { dest ->
                dest.writeBytes(FontFileInspectorTest.ttfHeader())
            }, validate = { throw FontLoadException("系统无法加载该字体") })
            fail("validation failure should abort import")
        } catch (e: FontLoadException) {
            assertEquals("系统无法加载该字体", e.message)
        }
        assertTrue(catalog.list().isEmpty())
    }

    @Test
    fun `rename updates display name without moving the file`() {
        val catalog = newCatalog()
        val record = importTtf(catalog, "原名")
        val path = File(catalog.fontDir(), record.fileName).absolutePath
        val renamed = catalog.rename(path, "新名称")
        assertEquals("新名称", renamed.displayName)
        assertEquals(record.fileName, renamed.fileName)
        assertEquals("新名称", catalog.listFontInfos().single().name)
        assertTrue(File(path).isFile)
    }

    @Test
    fun `delete removes file and metadata`() {
        val catalog = newCatalog()
        val record = importTtf(catalog, "待删除")
        val path = File(catalog.fontDir(), record.fileName).absolutePath
        assertTrue(catalog.delete(path))
        assertFalse(File(path).exists())
        assertTrue(catalog.list().isEmpty())
    }

    @Test
    fun `deleting the active imported font falls back to the system font`() {
        val catalog = newCatalog()
        val record = importTtf(catalog, "正在使用")
        val active = record.toFontInfo(catalog.fontDir())
        catalog.delete(active.path!!)
        val next = selectionAfterDeleting(active, active.path)
        assertEquals(FontInfo.DEFAULT, next)
        assertTrue(next!!.isAsset)
    }

    @Test
    fun `deleting a different font keeps the current selection`() {
        val current = FontInfo("楷体", resId = 12, isAsset = true)
        val next = selectionAfterDeleting(current, "/tmp/other.ttf")
        assertEquals(current, next)
    }

    @Test
    fun `rename is blocked for missing fonts`() {
        val catalog = newCatalog()
        try {
            catalog.rename("/tmp/missing.ttf", "x")
            fail("missing font should not rename")
        } catch (e: FontLoadException) {
            assertTrue(e.message!!.contains("无法重命名"))
        }
    }

    @Test
    fun `migrates previously imported loose font files`() {
        val dir = tempFolder.newFolder("font")
        val loose = File(dir, "旧字体.ttf")
        loose.writeBytes(FontFileInspectorTest.ttfHeader())
        File(dir, "notes.txt").writeText("not a font")
        val catalog = CustomFontCatalog(dir)
        val listed = catalog.listFontInfos()
        assertEquals(1, listed.size)
        assertEquals("旧字体", listed[0].name)
        assertEquals(loose.absolutePath, listed[0].path)
    }

    @Test
    fun `duplicate display names get a numeric suffix`() {
        val catalog = newCatalog()
        importTtf(catalog, "重复")
        val second = importTtf(catalog, "重复")
        assertEquals("重复 (2)", second.displayName)
        assertEquals(2, catalog.list().size)
        assertNotEquals(catalog.list()[0].fileName, catalog.list()[1].fileName)
    }

    @Test
    fun `selection match uses path for imported fonts even after rename`() {
        val selected = FontInfo("旧名", path = "/data/font/a.ttf", isAsset = false)
        val listed = FontInfo("新名", path = "/data/font/a.ttf", isAsset = false)
        assertTrue(selected.sameSelection(listed))
        assertFalse(selected.sameSelection(FontInfo.DEFAULT))
    }

    @Test
    fun `source file names handle SAF document ids`() {
        assertEquals(
            "MyFont.ttf",
            FontNames.resolveSourceFileName("MyFont.ttf", "primary:Download/ignored.ttf"),
        )
        assertEquals(
            "MyFont.ttf",
            FontNames.resolveSourceFileName(null, "primary:Download/MyFont.ttf"),
        )
        assertEquals("霞鹜文楷", FontNames.defaultDisplayName("霞鹜文楷.ttf"))
        assertEquals("a_b", FontNames.sanitize("a/b"))
    }

    private fun newCatalog(): CustomFontCatalog {
        return CustomFontCatalog(tempFolder.newFolder("font-${System.nanoTime()}"))
    }

    private fun importTtf(catalog: CustomFontCatalog, name: String): CustomFontRecord {
        return catalog.importFont(name, "$name.ttf", write = { dest ->
            dest.writeBytes(FontFileInspectorTest.ttfHeader())
        }, validate = { })
    }
}
