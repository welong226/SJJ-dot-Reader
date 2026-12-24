package com.sjianjun.reader.module.reader.font

import android.content.Context
import android.graphics.Paint
import android.graphics.Typeface
import android.os.Build
import androidx.core.content.res.ResourcesCompat
import com.sjianjun.reader.bean.FontInfo
import java.io.File

/**
 * Loads imported fonts with Typeface.Builder (API 26+) so API 27 P10 and newer
 * phones share one path. createFromFile() is intentionally not used:
 * - API 28+ returns Typeface.DEFAULT when the file exists but cannot be parsed
 * - TTC collections need an explicit ttcIndex; index 0 is often a Latin face
 */
object ReaderTypefaceLoader {
    private val CJK_PROBES = charArrayOf('中', '永', '國', '国')

    fun resolve(context: Context, fontInfo: FontInfo?): Typeface? {
        if (fontInfo == null || fontInfo.isAsset) {
            if (fontInfo == null || fontInfo.resId == 0) {
                return null
            }
            return ResourcesCompat.getFont(context, fontInfo.resId)
                ?: throw FontLoadException("无法加载内置字体")
        }
        val path = fontInfo.path ?: throw FontLoadException("字体路径无效")
        return loadCustom(File(path))
    }

    fun loadCustom(file: File): Typeface {
        if (!file.isFile) {
            throw FontLoadException("字体文件不存在")
        }
        val inspection = FontFileInspector.inspect(file)
        inspection.userErrorMessage()?.let { throw FontLoadException(it) }
        if (!inspection.supported) {
            throw FontLoadException("系统无法加载该字体")
        }
        val indices = if (inspection.format == FontFileInspector.Format.TTC) {
            0 until inspection.ttcFontCount.coerceAtLeast(1)
        } else {
            0..0
        }
        var firstLoaded: Typeface? = null
        var lastError: Exception? = null
        for (index in indices) {
            try {
                val typeface = loadIndex(file, index) ?: continue
                if (isSystemDefault(typeface)) continue
                if (firstLoaded == null) {
                    firstLoaded = typeface
                }
                if (hasCjkGlyph(typeface)) {
                    return typeface
                }
            } catch (e: Exception) {
                lastError = e
            }
        }
        firstLoaded?.let { return it }
        val detail = lastError?.message?.takeIf { it.isNotBlank() }
        throw FontLoadException(
            if (detail != null) "系统无法加载该字体：$detail" else "系统无法加载该字体，文件可能已损坏或不被支持"
        )
    }

    private fun loadIndex(file: File, ttcIndex: Int): Typeface? {
        val builder = Typeface.Builder(file)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            builder.setTtcIndex(ttcIndex)
        }
        return builder.build()
    }

    private fun isSystemDefault(typeface: Typeface): Boolean {
        return typeface === Typeface.DEFAULT || typeface == Typeface.DEFAULT
    }

    private fun hasCjkGlyph(typeface: Typeface): Boolean {
        val paint = Paint()
        paint.typeface = typeface
        return CJK_PROBES.any { probe -> paint.hasGlyph(probe.toString()) }
    }
}
