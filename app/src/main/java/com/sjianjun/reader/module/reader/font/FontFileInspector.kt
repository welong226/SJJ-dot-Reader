package com.sjianjun.reader.module.reader.font

import java.io.File
import java.io.InputStream

/**
 * Identifies SFNT font containers from magic bytes so import does not depend on
 * a SAF display name or file extension.
 */
object FontFileInspector {
    enum class Format {
        TTF,
        OTF,
        TTC,
        WOFF,
        WOFF2,
        UNKNOWN,
    }

    data class Inspection(
        val format: Format,
        val ttcFontCount: Int = 1,
    ) {
        val supported: Boolean
            get() = format == Format.TTF || format == Format.OTF || format == Format.TTC

        val suggestedExtension: String
            get() = when (format) {
                Format.TTF -> "ttf"
                Format.OTF -> "otf"
                Format.TTC -> "ttc"
                Format.WOFF -> "woff"
                Format.WOFF2 -> "woff2"
                Format.UNKNOWN -> "bin"
            }

        fun userErrorMessage(): String? {
            return when (format) {
                Format.WOFF, Format.WOFF2 ->
                    "暂不支持 WOFF/WOFF2 字体，请改用 TTF、OTF 或 TTC"
                Format.UNKNOWN ->
                    "无法识别该字体文件，请选择 TTF、OTF 或 TTC"
                else -> if (ttcFontCount <= 0) "字体文件损坏或不完整" else null
            }
        }
    }

    fun inspect(file: File): Inspection {
        if (!file.isFile || file.length() < 12L) {
            return Inspection(Format.UNKNOWN, 0)
        }
        file.inputStream().use { input ->
            return inspect(input, file.length())
        }
    }

    fun inspect(input: InputStream, fileSize: Long = -1L): Inspection {
        val header = ByteArray(12)
        val read = readFully(input, header)
        return inspectHeader(header, read, fileSize)
    }

    fun inspectHeader(header: ByteArray, length: Int = header.size, fileSize: Long = -1L): Inspection {
        if (length < 4 || (fileSize in 0 until 12)) {
            return Inspection(Format.UNKNOWN, 0)
        }
        val tag = String(header, 0, 4, Charsets.ISO_8859_1)
        return when {
            tag == "wOFF" -> Inspection(Format.WOFF)
            tag == "wOF2" -> Inspection(Format.WOFF2)
            tag == "ttcf" -> {
                if (length < 12) {
                    Inspection(Format.TTC, 0)
                } else {
                    val count = readUInt32(header, 8)
                    Inspection(Format.TTC, count.coerceAtLeast(0))
                }
            }
            tag == "OTTO" -> Inspection(Format.OTF)
            tag == "true" || tag == "typ1" -> Inspection(Format.TTF)
            header[0] == 0.toByte() && header[1] == 1.toByte() &&
                header[2] == 0.toByte() && header[3] == 0.toByte() -> Inspection(Format.TTF)
            else -> Inspection(Format.UNKNOWN, 0)
        }
    }

    private fun readUInt32(bytes: ByteArray, offset: Int): Int {
        return ((bytes[offset].toInt() and 0xFF) shl 24) or
            ((bytes[offset + 1].toInt() and 0xFF) shl 16) or
            ((bytes[offset + 2].toInt() and 0xFF) shl 8) or
            (bytes[offset + 3].toInt() and 0xFF)
    }

    private fun readFully(input: InputStream, buffer: ByteArray): Int {
        var offset = 0
        while (offset < buffer.size) {
            val read = input.read(buffer, offset, buffer.size - offset)
            if (read < 0) break
            offset += read
        }
        return offset
    }
}
