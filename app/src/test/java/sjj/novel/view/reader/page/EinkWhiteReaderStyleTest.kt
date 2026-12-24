package sjj.novel.view.reader.page

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class EinkWhiteReaderStyleTest {

    @Test
    fun `pure white style uses solid white background and high contrast text`() {
        assertEquals(0xFFFFFFFF.toInt(), EinkWhiteReaderStyle.BACKGROUND_COLOR)
        assertEquals(0xFF000000.toInt(), EinkWhiteReaderStyle.CONTENT_COLOR)
        assertEquals(0xFF333333.toInt(), EinkWhiteReaderStyle.LABEL_COLOR)
        assertEquals("builtin_eink_white", EinkWhiteReaderStyle.ID)
        assertEquals(0xFF9E9E9E.toInt(), EinkWhiteReaderStyle.SWATCH_BORDER_COLOR)
    }

    @Test
    fun `solid white swatch requires no texture or tint`() {
        assertTrue(
            EinkWhiteReaderStyle.isSolidWhiteSwatch(
                backgroundColor = 0xFFFFFFFF.toInt(),
                backgroundImage = "",
                backgroundResName = "",
            )
        )
        assertFalse(
            EinkWhiteReaderStyle.isSolidWhiteSwatch(
                backgroundColor = 0xFFFFFFFF.toInt(),
                backgroundImage = "",
                backgroundResName = "ic_reader_style1_bg",
            )
        )
        assertFalse(
            EinkWhiteReaderStyle.isSolidWhiteSwatch(
                backgroundColor = 0xFFF5F0E6.toInt(),
                backgroundImage = "",
                backgroundResName = "",
            )
        )
        assertFalse(
            EinkWhiteReaderStyle.isSolidWhiteSwatch(
                backgroundColor = 0x00FFFFFF,
                backgroundImage = "",
                backgroundResName = "",
            )
        )
    }

    @Test
    fun `insertIfMissing places the white style after day and night defaults`() {
        val migrated = EinkWhiteReaderStyle.insertIfMissing(
            items = listOf("day", "night", "custom"),
            idOf = { it },
            create = { EinkWhiteReaderStyle.ID },
        )
        assertEquals(listOf("day", "night", EinkWhiteReaderStyle.ID, "custom"), migrated)
    }

    @Test
    fun `insertIfMissing is idempotent and keeps an existing edited white style`() {
        val original = listOf("day", EinkWhiteReaderStyle.ID)
        val migrated = EinkWhiteReaderStyle.insertIfMissing(
            items = original,
            idOf = { it },
            create = { EinkWhiteReaderStyle.ID },
        )
        assertSame(original, migrated)
    }

    @Test
    fun `insertIfMissing appends when the list is shorter than two items`() {
        val migrated = EinkWhiteReaderStyle.insertIfMissing(
            items = listOf("only"),
            idOf = { it },
            create = { EinkWhiteReaderStyle.ID },
        )
        assertEquals(listOf("only", EinkWhiteReaderStyle.ID), migrated)
    }

    @Test
    fun `pure white theme hides debug layout guides in both debug and release`() {
        assertFalse(
            EinkWhiteReaderStyle.shouldDrawDebugLayoutGuides(
                isDebugBuild = true,
                styleId = EinkWhiteReaderStyle.ID,
            )
        )
        assertFalse(
            EinkWhiteReaderStyle.shouldDrawDebugLayoutGuides(
                isDebugBuild = false,
                styleId = EinkWhiteReaderStyle.ID,
            )
        )
        assertTrue(
            EinkWhiteReaderStyle.shouldDrawDebugLayoutGuides(
                isDebugBuild = true,
                styleId = "builtin_day",
            )
        )
        assertFalse(
            EinkWhiteReaderStyle.shouldDrawDebugLayoutGuides(
                isDebugBuild = false,
                styleId = "builtin_day",
            )
        )
        assertTrue(EinkWhiteReaderStyle.shouldForceSolidWhiteBackground(EinkWhiteReaderStyle.ID))
        assertFalse(EinkWhiteReaderStyle.shouldForceSolidWhiteBackground("other"))
        assertFalse(EinkWhiteReaderStyle.shouldForceSolidWhiteBackground(null))
    }

    @Test
    fun `ensureClean inserts the white style and strips leftover texture`() {
        val paper = CustomPageStyleInfo().apply {
            id = "day"
            backgroundResName = "ic_reader_style1_bg"
        }
        val dirtyWhite = CustomPageStyleInfo().apply {
            id = EinkWhiteReaderStyle.ID
            backgroundColor = 0xFFF5F0E6.toInt()
            backgroundImage = "/sdcard/paper.png"
            backgroundResName = "ic_reader_style8_bg"
        }
        val cleaned = EinkWhiteReaderStyle.ensureClean(listOf(paper, dirtyWhite))
        assertEquals(2, cleaned.size)
        assertEquals("ic_reader_style1_bg", cleaned[0].backgroundResName)
        assertEquals(EinkWhiteReaderStyle.ID, cleaned[1].id)
        assertEquals(EinkWhiteReaderStyle.BACKGROUND_COLOR, cleaned[1].backgroundColor)
        assertEquals("", cleaned[1].backgroundImage)
        assertEquals("", cleaned[1].backgroundResName)
        assertTrue(EinkWhiteReaderStyle.isSolidWhiteSwatch(cleaned[1]))
    }

    @Test
    fun `ensureClean is a no-op when the white style is already clean`() {
        val white = EinkWhiteReaderStyle.createInfo()
        val original = listOf(white)
        val cleaned = EinkWhiteReaderStyle.ensureClean(original)
        assertSame(original, cleaned)
        assertEquals("", white.backgroundImage)
        assertEquals("", white.backgroundResName)
    }

    @Test
    fun `createInfo has no background image or texture resource`() {
        val info = EinkWhiteReaderStyle.createInfo()
        assertEquals("", info.backgroundImage)
        assertEquals("", info.backgroundResName)
        assertEquals(EinkWhiteReaderStyle.BACKGROUND_COLOR, info.backgroundColor)
        assertTrue(EinkWhiteReaderStyle.isEinkWhite(info.id))
    }
}
