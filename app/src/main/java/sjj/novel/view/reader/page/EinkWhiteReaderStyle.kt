package sjj.novel.view.reader.page

/**
 * Pure-white e-ink reader style: solid #FFFFFF, no paper texture,
 * no column/grid/border lines, crisp black body text, and
 * high-contrast header/footer labels.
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

    /**
     * Insert the white style if missing, and strip any texture / off-white
     * fill that may have been saved on that builtin id.
     */
    fun ensureClean(infos: List<CustomPageStyleInfo>): List<CustomPageStyleInfo> {
        val present = ensurePresent(infos)
        var changed = present !== infos
        val result = present.toMutableList()
        for (info in result) {
            if (stripBackgroundTexture(info)) {
                changed = true
            }
        }
        return if (changed) result else infos
    }

    /** @return true if [info] was an e-ink white style that needed cleaning. */
    fun stripBackgroundTexture(info: CustomPageStyleInfo): Boolean {
        if (info.id != ID) {
            return false
        }
        var changed = false
        if (info.backgroundColor != BACKGROUND_COLOR) {
            info.backgroundColor = BACKGROUND_COLOR
            changed = true
        }
        if (info.backgroundImage.isNotEmpty()) {
            info.backgroundImage = ""
            changed = true
        }
        if (info.backgroundResName.isNotBlank()) {
            info.backgroundResName = ""
            changed = true
        }
        return changed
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

    fun isEinkWhite(styleId: String?): Boolean {
        return styleId == ID
    }

    /**
     * Debug layout guides (content-box borders and per-line/column rules)
     * are drawn with no user setting. Pure white e-ink pages must stay
     * unlined even in debug builds.
     */
    fun shouldDrawDebugLayoutGuides(isDebugBuild: Boolean, styleId: String?): Boolean {
        return isDebugBuild && !isEinkWhite(styleId)
    }

    /**
     * The e-ink white page is a solid #FFFFFF fill: ignore any leftover
     * texture path or resource name on that style id.
     */
    fun shouldForceSolidWhiteBackground(styleId: String?): Boolean {
        return isEinkWhite(styleId)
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
