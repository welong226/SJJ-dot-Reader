package com.sjianjun.reader.module.reader.font

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import com.sjianjun.reader.bean.FontInfo
import java.io.File

object FontImportHelper {
    fun catalog(context: Context): CustomFontCatalog {
        return CustomFontCatalog.fromFilesDir(context.filesDir)
    }

    fun builtinFonts(kaitiResId: Int): List<FontInfo> {
        return listOf(
            FontInfo.DEFAULT,
            FontInfo("楷体", resId = kaitiResId, isAsset = true),
        )
    }

    fun listAllFonts(context: Context, kaitiResId: Int): MutableList<FontInfo> {
        val fonts = builtinFonts(kaitiResId).toMutableList()
        fonts.addAll(catalog(context).listFontInfos())
        return fonts
    }

    fun resolveSourceFileName(context: Context, uri: Uri): String {
        val displayName = queryDisplayName(context, uri)
        return FontNames.resolveSourceFileName(displayName, uri.lastPathSegment)
    }

    fun importFont(context: Context, uri: Uri, customFontName: String?): FontInfo {
        val sourceFileName = resolveSourceFileName(context, uri)
        val displayName = customFontName
            ?.trim()
            ?.substringBeforeLast('.', customFontName.trim())
            .takeUnless { it.isNullOrBlank() }
            ?: FontNames.defaultDisplayName(sourceFileName)
        val catalog = catalog(context)
        val record = catalog.importFont(
            displayName = displayName,
            sourceFileName = sourceFileName,
            write = { dest ->
                context.contentResolver.openInputStream(uri)?.use { input ->
                    dest.outputStream().use { output -> input.copyTo(output) }
                } ?: throw FontLoadException("无法读取字体文件")
            },
            validate = { file ->
                ReaderTypefaceLoader.loadCustom(file)
            },
        )
        return record.toFontInfo(catalog.fontDir())
    }

    fun renameFont(context: Context, fontInfo: FontInfo, newName: String): FontInfo {
        val path = fontInfo.path ?: throw FontLoadException("字体路径无效")
        val record = catalog(context).rename(path, newName)
        return record.toFontInfo(catalog(context).fontDir())
    }

    fun deleteFont(context: Context, fontInfo: FontInfo): Boolean {
        val path = fontInfo.path ?: throw FontLoadException("字体路径无效")
        return catalog(context).delete(path)
    }

    private fun queryDisplayName(context: Context, uri: Uri): String? {
        return try {
            context.contentResolver.query(
                uri,
                arrayOf(OpenableColumns.DISPLAY_NAME),
                null,
                null,
                null,
            )?.use { cursor ->
                val index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
                if (index >= 0 && cursor.moveToFirst()) {
                    cursor.getString(index)?.takeIf { it.isNotBlank() }
                } else {
                    null
                }
            }
        } catch (_: Exception) {
            null
        }
    }

    fun fontDir(context: Context): File = File(context.filesDir, CustomFontCatalog.FONT_DIR_NAME)
}
