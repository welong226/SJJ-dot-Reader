package com.sjianjun.reader.module.reader.font

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class FontFileInspectorTest {

    @get:Rule
    val tempFolder = TemporaryFolder()

    @Test
    fun `detects ttf otf ttc and rejects woff`() {
        assertEquals(FontFileInspector.Format.TTF, inspectBytes(ttfHeader()).format)
        assertEquals(FontFileInspector.Format.OTF, inspectBytes(otfHeader()).format)
        val ttc = inspectBytes(ttcHeader(fontCount = 3))
        assertEquals(FontFileInspector.Format.TTC, ttc.format)
        assertEquals(3, ttc.ttcFontCount)
        assertEquals(FontFileInspector.Format.WOFF, inspectBytes(woffHeader()).format)
        assertFalse(inspectBytes(woffHeader()).supported)
        assertTrue(inspectBytes(ttfHeader()).supported)
    }

    @Test
    fun `unknown or truncated files are rejected`() {
        val unknown = inspectBytes(byteArrayOf(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12))
        assertEquals(FontFileInspector.Format.UNKNOWN, unknown.format)
        assertEquals("无法识别该字体文件，请选择 TTF、OTF 或 TTC", unknown.userErrorMessage())

        val tiny = tempFolder.newFile("tiny.ttf")
        tiny.writeBytes(byteArrayOf(0, 1, 0, 0))
        assertEquals(FontFileInspector.Format.UNKNOWN, FontFileInspector.inspect(tiny).format)
    }

    @Test
    fun `woff reports a clear unsupported message`() {
        assertEquals(
            "暂不支持 WOFF/WOFF2 字体，请改用 TTF、OTF 或 TTC",
            inspectBytes(woffHeader()).userErrorMessage(),
        )
    }

    private fun inspectBytes(bytes: ByteArray): FontFileInspector.Inspection {
        val file = tempFolder.newFile()
        file.writeBytes(bytes)
        return FontFileInspector.inspect(file)
    }

    companion object {
        fun ttfHeader(): ByteArray = ByteArray(64).also {
            it[0] = 0
            it[1] = 1
            it[2] = 0
            it[3] = 0
        }

        fun otfHeader(): ByteArray = ByteArray(64).also {
            "OTTO".toByteArray(Charsets.ISO_8859_1).copyInto(it)
        }

        fun ttcHeader(fontCount: Int): ByteArray = ByteArray(64).also {
            "ttcf".toByteArray(Charsets.ISO_8859_1).copyInto(it)
            it[8] = ((fontCount ushr 24) and 0xFF).toByte()
            it[9] = ((fontCount ushr 16) and 0xFF).toByte()
            it[10] = ((fontCount ushr 8) and 0xFF).toByte()
            it[11] = (fontCount and 0xFF).toByte()
        }

        fun woffHeader(): ByteArray = ByteArray(64).also {
            "wOFF".toByteArray(Charsets.ISO_8859_1).copyInto(it)
        }
    }
}
