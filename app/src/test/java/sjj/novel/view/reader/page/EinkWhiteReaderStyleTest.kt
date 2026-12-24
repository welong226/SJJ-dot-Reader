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
}
