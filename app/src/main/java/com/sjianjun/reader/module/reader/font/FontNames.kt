package com.sjianjun.reader.module.reader.font

object FontNames {
    private val ILLEGAL = Regex("[\\\\/:*?\"<>|]")

    fun sanitize(name: String?): String {
        return name
            ?.trim()
            ?.replace(ILLEGAL, "_")
            ?.trim()
            ?.ifBlank { null }
            ?: "自定义字体"
    }

    fun defaultDisplayName(sourceFileName: String?): String {
        val raw = sourceFileName?.substringAfterLast('/')?.substringAfterLast('\\').orEmpty()
        val withoutExt = raw.substringBeforeLast('.', raw).ifBlank { raw }
        return sanitize(withoutExt.ifBlank { "自定义字体" })
    }

    fun resolveSourceFileName(displayName: String?, uriLastSegment: String?): String {
        displayName?.trim()?.takeIf { it.isNotBlank() }?.let { return it.substringAfterLast('/') }
        val segment = uriLastSegment
            ?.substringAfterLast('/')
            ?.substringAfterLast(':')
            ?.takeIf { it.isNotBlank() }
        return segment ?: "font.ttf"
    }
}
