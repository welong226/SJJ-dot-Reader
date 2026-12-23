package com.sjianjun.reader.module.reader.epub

import java.io.File
import java.util.zip.ZipFile

/**
 * 本地导入文件类型识别：扩展名、MIME、ZIP 魔数 + EPUB 容器。
 */
object LocalBookFormat {
    private val ZIP_MAGIC = byteArrayOf(0x50, 0x4B, 0x03, 0x04)
    private val EPUB_MIMES = setOf(
        "application/epub+zip",
        "application/epub",
        "application/x-epub+zip"
    )

    fun isZipMagic(header: ByteArray): Boolean {
        if (header.size < 4) return false
        return header[0] == ZIP_MAGIC[0] &&
            header[1] == ZIP_MAGIC[1] &&
            header[2] == ZIP_MAGIC[2] &&
            header[3] == ZIP_MAGIC[3]
    }

    fun isEpubHint(fileName: String?, mimeType: String?): Boolean {
        val name = fileName?.substringAfterLast('/')?.substringAfterLast('\\').orEmpty()
        if (name.endsWith(".epub", ignoreCase = true)) return true
        val mime = mimeType?.substringBefore(';')?.trim()?.lowercase().orEmpty()
        return mime in EPUB_MIMES
    }

    fun hasEpubContainer(file: File): Boolean {
        if (!file.isFile || file.length() < 4) return false
        return try {
            ZipFile(file).use { zip ->
                zip.getEntry("META-INF/container.xml") != null ||
                    zip.entries().asSequence().any {
                        it.name.replace('\\', '/').equals("META-INF/container.xml", ignoreCase = true)
                    }
            }
        } catch (_: Exception) {
            false
        }
    }

    /**
     * @param probeFile 已落地的本地文件；用于 ZIP 魔数后确认是否为 EPUB 容器
     */
    fun isEpub(
        fileName: String?,
        mimeType: String?,
        header: ByteArray,
        probeFile: File? = null
    ): Boolean {
        if (isEpubHint(fileName, mimeType)) return true
        if (!isZipMagic(header)) return false
        val file = probeFile ?: return false
        return hasEpubContainer(file)
    }
}
