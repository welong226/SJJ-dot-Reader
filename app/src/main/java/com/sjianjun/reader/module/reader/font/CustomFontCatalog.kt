package com.sjianjun.reader.module.reader.font

import com.google.gson.reflect.TypeToken
import com.sjianjun.reader.bean.FontInfo
import com.sjianjun.reader.utils.gson
import java.io.File
import java.util.UUID

data class CustomFontRecord(
    var id: String = "",
    var displayName: String = "",
    var fileName: String = "",
)

/**
 * App-private imported fonts plus a display-name catalog.
 * Listing used to be "every file in filesDir/font"; metadata now survives rename.
 */
class CustomFontCatalog(private val fontDir: File) {

    private val catalogFile: File
        get() = File(fontDir, CATALOG_FILE_NAME)

    fun fontDir(): File = fontDir

    @Synchronized
    fun list(): List<CustomFontRecord> {
        ensureDir()
        migrateLooseFiles()
        return readRecords()
            .filter { record ->
                record.fileName.isNotBlank() && File(fontDir, record.fileName).isFile
            }
            .sortedBy { it.displayName.lowercase() }
    }

    @Synchronized
    fun listFontInfos(): List<FontInfo> {
        return list().map { it.toFontInfo(fontDir) }
    }

    @Synchronized
    fun findByPath(path: String?): CustomFontRecord? {
        if (path.isNullOrBlank()) return null
        val target = File(path)
        return list().firstOrNull { File(fontDir, it.fileName).absolutePath == target.absolutePath }
    }

    @Synchronized
    fun importFont(
        displayName: String,
        @Suppress("UNUSED_PARAMETER") sourceFileName: String? = null,
        write: (File) -> Unit,
        validate: (File) -> Unit,
    ): CustomFontRecord {
        ensureDir()
        val temp = File(fontDir, ".importing-${UUID.randomUUID()}.tmp")
        try {
            write(temp)
            val inspection = FontFileInspector.inspect(temp)
            inspection.userErrorMessage()?.let { throw FontLoadException(it) }
            if (!inspection.supported) {
                throw FontLoadException("无法识别该字体文件，请选择 TTF、OTF 或 TTC")
            }
            validate(temp)
            val id = UUID.randomUUID().toString()
            val fileName = "$id.${inspection.suggestedExtension}"
            val dest = File(fontDir, fileName)
            if (!temp.renameTo(dest)) {
                temp.copyTo(dest, overwrite = true)
                temp.delete()
            }
            val record = CustomFontRecord(
                id = id,
                displayName = uniqueDisplayName(FontNames.sanitize(displayName)),
                fileName = fileName,
            )
            val records = readRecords().toMutableList()
            records.removeAll { it.fileName == fileName }
            records.add(record)
            writeRecords(records)
            return record
        } catch (e: Exception) {
            temp.delete()
            throw e
        }
    }

    @Synchronized
    fun rename(path: String, newDisplayName: String): CustomFontRecord {
        val sanitized = FontNames.sanitize(newDisplayName)
        val records = readRecords().toMutableList()
        val index = records.indexOfFirst { File(fontDir, it.fileName).absolutePath == File(path).absolutePath }
        if (index < 0) {
            throw FontLoadException("字体不存在，无法重命名")
        }
        val current = records[index]
        val renamed = current.copy(displayName = uniqueDisplayName(sanitized, exceptId = current.id))
        records[index] = renamed
        writeRecords(records)
        return renamed
    }

    @Synchronized
    fun delete(path: String): Boolean {
        val target = File(path)
        val records = readRecords().toMutableList()
        val removed = records.removeAll {
            File(fontDir, it.fileName).absolutePath == target.absolutePath
        }
        if (target.isFile) {
            target.delete()
        }
        writeRecords(records)
        File(fontDir, target.name).takeIf { it.isFile && it.absolutePath == target.absolutePath }?.delete()
        return removed || !target.exists()
    }

    @Synchronized
    fun migrateLooseFiles() {
        ensureDir()
        val records = readRecords().toMutableList()
        val known = records.map { it.fileName }.toMutableSet()
        val files = fontDir.listFiles().orEmpty()
        var changed = false
        for (file in files) {
            if (!file.isFile) continue
            if (file.name == CATALOG_FILE_NAME) continue
            if (file.name.startsWith(".importing-")) {
                file.delete()
                continue
            }
            if (file.name in known) continue
            val inspection = FontFileInspector.inspect(file)
            if (!inspection.supported) continue
            val record = CustomFontRecord(
                id = UUID.randomUUID().toString(),
                displayName = uniqueDisplayName(
                    FontNames.defaultDisplayName(file.name),
                    existing = records,
                ),
                fileName = file.name,
            )
            records.add(record)
            known.add(file.name)
            changed = true
        }
        val pruned = records.filter { File(fontDir, it.fileName).isFile }
        if (changed || pruned.size != records.size || !catalogFile.exists()) {
            writeRecords(pruned)
        }
    }

    private fun uniqueDisplayName(
        desired: String,
        exceptId: String? = null,
        existing: List<CustomFontRecord> = readRecords(),
    ): String {
        val taken = existing
            .filter { exceptId == null || it.id != exceptId }
            .map { it.displayName }
            .toMutableSet()
        if (desired !in taken) return desired
        var index = 2
        while ("$desired ($index)" in taken) {
            index++
        }
        return "$desired ($index)"
    }

    private fun ensureDir() {
        if (!fontDir.exists()) {
            fontDir.mkdirs()
        }
    }

    private fun readRecords(): List<CustomFontRecord> {
        if (!catalogFile.isFile) return emptyList()
        val json = catalogFile.readText()
        if (json.isBlank()) return emptyList()
        return try {
            val type = object : TypeToken<List<CustomFontRecord>>() {}.type
            gson.fromJson<List<CustomFontRecord>>(json, type).orEmpty()
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun writeRecords(records: List<CustomFontRecord>) {
        ensureDir()
        catalogFile.writeText(gson.toJson(records))
    }

    companion object {
        const val CATALOG_FILE_NAME = "catalog.json"
        const val FONT_DIR_NAME = "font"

        fun fromFilesDir(filesDir: File): CustomFontCatalog {
            return CustomFontCatalog(File(filesDir, FONT_DIR_NAME))
        }
    }
}

fun CustomFontRecord.toFontInfo(fontDir: File): FontInfo {
    return FontInfo(
        name = displayName,
        path = File(fontDir, fileName).absolutePath,
        resId = 0,
        isAsset = false,
    )
}

fun FontInfo.isCustomFont(): Boolean = !isAsset && !path.isNullOrBlank()

fun FontInfo.sameSelection(other: FontInfo?): Boolean {
    if (other == null) return false
    return if (isCustomFont() || other.isCustomFont()) {
        isCustomFont() && other.isCustomFont() && path == other.path
    } else {
        isAsset == other.isAsset && resId == other.resId
    }
}

fun selectionAfterDeleting(current: FontInfo?, deletedPath: String?): FontInfo? {
    if (current == null || deletedPath.isNullOrBlank()) return current
    return if (current.isCustomFont() && current.path == deletedPath) {
        FontInfo.DEFAULT
    } else {
        current
    }
}
