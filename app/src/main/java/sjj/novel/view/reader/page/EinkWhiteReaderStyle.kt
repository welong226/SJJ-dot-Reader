package sjj.novel.view.reader.page

/**
 * Pure-white e-ink reader style: solid #FFFFFF, no paper texture,
 * crisp black body text, and high-contrast header/footer labels.
 *
 * Colors are integer ARGB values so list merge/swatch checks can run
 * without Android framework color parsing.
 */
object EinkWhiteReaderStyle {
    const val ID = "builtin_eink_white"

    /** #FFFFFF */
    const val BACKGROUND_COLOR: Int = 0xFFFFFFFF.toInt()

    /** #000000 body and chapter title */
    const val CONTENT_COLOR: Int = 0xFF000000.toInt()

    /** #333333 header/footer/status labels */
    const val LABEL_COLOR: Int = 0xFF333333.toInt()

    /** Subtle gray border so a white swatch stays visible on light panels. */
    const val SWATCH_BORDER_COLOR: Int = 0xFF9E9E9E.toInt()

    fun createInfo(): CustomPageStyleInfo {
        return CustomPageStyleInfo().apply {
            id = ID
            labelColor = LABEL_COLOR
            chapterTitleColor = CONTENT_COLOR
            chapterContentColor = CONTENT_COLOR
            backgroundColor = BACKGROUND_COLOR
            backgroundImage = ""
            backgroundResName = ""
            isDark = false
            isBuiltin = true
        }
    }

    /**
     * Keep the e-ink white style in the persisted picker list.
     * Existing lists are migrated so the option appears after update and survives restart.
     */
    fun ensurePresent(infos: List<CustomPageStyleInfo>): List<CustomPageStyleInfo> {
        return insertIfMissing(infos, idOf = { it.id }, create = { createInfo() })
    }

    fun <T> insertIfMissing(
        items: List<T>,
        idOf: (T) -> String,
        create: () -> T,
    ): List<T> {
        if (items.any { idOf(it) == ID }) {
            return items
        }
        val result = items.toMutableList()
        val insertAt = minOf(2, result.size)
        result.add(insertAt, create())
        return result
    }

    fun isSolidWhiteSwatch(info: CustomPageStyleInfo): Boolean {
        return isSolidWhiteSwatch(info.backgroundColor, info.backgroundImage, info.backgroundResName)
    }

    fun isSolidWhiteSwatch(
        backgroundColor: Int,
        backgroundImage: String,
        backgroundResName: String,
    ): Boolean {
        if (backgroundImage.isNotEmpty() || backgroundResName.isNotBlank()) {
            return false
        }
        val rgb = backgroundColor and 0x00FFFFFF
        val alpha = backgroundColor ushr 24
        return rgb == 0x00FFFFFF && alpha != 0
    }
}
