package com.sjianjun.reader.utils

import com.google.gson.JsonParser
import com.sjianjun.reader.bean.ReleasesInfo

/**
 * 解析 GitHub Releases JSON，挑出這個 fork 實際發佈的 APK。
 *
 * Debug 建置走 `x.y.z-debug` 預發佈；正式建置走 `x.y.z`。
 * `cf-bridge-*` 這類非正式 tag 會略過。
 */
object GithubReleaseParser {
    const val RELEASES_API =
        "https://api.github.com/repos/welong226/SJJ-dot-Reader/releases?per_page=30"

    private val VERSION_TAG = Regex("""^v?(\d+(?:\.\d+){1,3})(-debug)?$""", RegexOption.IGNORE_CASE)

    data class ParsedRelease(
        val version: String,
        val debugTag: Boolean,
        val notes: String,
        val apkUrl: String
    )

    fun parseVersionTag(tag: String?): ParsedReleaseTag? {
        val match = VERSION_TAG.matchEntire(tag?.trim().orEmpty()) ?: return null
        return ParsedReleaseTag(match.groupValues[1], match.groupValues[2].isNotEmpty())
    }

    data class ParsedReleaseTag(val version: String, val debugTag: Boolean)

    fun pickRelease(json: String, debugBuild: Boolean): ReleasesInfo? {
        val root = runCatching { JsonParser.parseString(json) }.getOrNull() ?: return null
        if (!root.isJsonArray) return null
        val candidates = root.asJsonArray.mapNotNull { element ->
            if (!element.isJsonObject) return@mapNotNull null
            val obj = element.asJsonObject
            if (obj.get("draft")?.asBoolean == true) return@mapNotNull null
            val tag = obj.get("tag_name")?.asString ?: return@mapNotNull null
            val parsed = parseVersionTag(tag) ?: return@mapNotNull null
            val apkUrl = obj.getAsJsonArray("assets")
                ?.mapNotNull { asset ->
                    if (!asset.isJsonObject) return@mapNotNull null
                    val a = asset.asJsonObject
                    val name = a.get("name")?.asString.orEmpty()
                    val url = a.get("browser_download_url")?.asString.orEmpty()
                    if (name.endsWith(".apk", ignoreCase = true) && url.isNotBlank()) url else null
                }
                ?.firstOrNull()
                ?: return@mapNotNull null
            ParsedRelease(
                version = parsed.version,
                debugTag = parsed.debugTag,
                notes = obj.get("body")?.asString.orEmpty(),
                apkUrl = apkUrl
            )
        }
        val preferred = candidates.filter { it.debugTag == debugBuild }
        val pool = preferred.ifEmpty { candidates }
        val best = pool.maxWithOrNull { a, b -> compareVersions(a.version, b.version) } ?: return null
        return ReleasesInfo().apply {
            channel = "GITHUB"
            lastVersion = best.version
            updateContent = best.notes.ifBlank { "請至 GitHub Releases 下載更新" }
            downloadApkUrl = best.apkUrl
        }
    }

    internal fun compareVersions(left: String, right: String): Int {
        val a = left.split('.').map { it.toIntOrNull() ?: 0 }
        val b = right.split('.').map { it.toIntOrNull() ?: 0 }
        val n = maxOf(a.size, b.size)
        for (i in 0 until n) {
            val d = (a.getOrElse(i) { 0 }) - (b.getOrElse(i) { 0 })
            if (d != 0) return d
        }
        return 0
    }
}
