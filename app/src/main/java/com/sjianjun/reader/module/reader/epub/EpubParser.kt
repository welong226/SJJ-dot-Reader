package com.sjianjun.reader.module.reader.epub

import org.jsoup.Jsoup
import org.jsoup.nodes.Document
import org.jsoup.nodes.Element
import org.jsoup.parser.Parser
import java.io.Closeable
import java.io.File
import java.io.InputStream
import java.net.URLDecoder
import java.nio.charset.Charset
import java.util.zip.ZipFile
import kotlin.math.min

/**
 * DRM-free EPUB 2 / 3 解析：ZIP + OPF + NCX/NAV + Jsoup 抽正文。
 * 不依赖 Android API，便于 JVM 单测。
 */
object EpubParser {
    const val CHAPTER_CONTENT_MAX_LENGTH = 70_000
    const val DRM_MESSAGE = "该 EPUB 包含加密内容（DRM），无法导入"
    const val CORRUPT_MESSAGE = "EPUB 文件损坏或格式不正确"
    const val EMPTY_MESSAGE = "EPUB 中没有可阅读的章节"

    private val FONT_OBFUSCATION_ALGS = setOf(
        "http://www.idpf.org/2008/embedding",
        "http://ns.adobe.com/pdf/enc#RC"
    )
    private val FONT_EXTS = setOf("otf", "ttf", "woff", "woff2")
    private val HTML_TYPES = setOf(
        "application/xhtml+xml",
        "application/x-dtbook+xml",
        "text/html",
        "text/xml",
        "application/xml"
    )
    private val IMAGE_TYPES = setOf(
        "image/jpeg",
        "image/jpg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/svg+xml"
    )

    fun parse(
        file: File,
        fallbackTitle: String = file.nameWithoutExtension.ifBlank { "未命名" },
        maxChapterLength: Int = CHAPTER_CONTENT_MAX_LENGTH
    ): EpubBook {
        if (!file.isFile) {
            throw EpubParseException(CORRUPT_MESSAGE)
        }
        val header = file.inputStream().use { input ->
            val buf = ByteArray(4)
            val n = input.read(buf)
            if (n < 4) ByteArray(0) else buf
        }
        if (!LocalBookFormat.isZipMagic(header) || !LocalBookFormat.hasEpubContainer(file)) {
            throw EpubParseException(CORRUPT_MESSAGE)
        }
        try {
            EpubArchive(file).use { archive ->
                return parseArchive(archive, fallbackTitle, maxChapterLength)
            }
        } catch (e: EpubParseException) {
            throw e
        } catch (e: Exception) {
            throw EpubParseException(CORRUPT_MESSAGE, e)
        }
    }

    fun parse(
        input: InputStream,
        fallbackTitle: String,
        maxChapterLength: Int = CHAPTER_CONTENT_MAX_LENGTH
    ): EpubBook {
        val tmp = File.createTempFile("epub-import-", ".epub")
        try {
            tmp.outputStream().use { output -> input.copyTo(output) }
            return parse(tmp, fallbackTitle, maxChapterLength)
        } finally {
            tmp.delete()
        }
    }

    fun htmlToPlainText(html: String): String {
        val doc = Jsoup.parse(html)
        doc.outputSettings().prettyPrint(false)
        doc.select("script, style, noscript, svg, iframe, object, head").remove()
        val root = doc.body() ?: doc
        root.select("br").forEach { it.after("\n") }
        root.select(
            "p, div, h1, h2, h3, h4, h5, h6, li, blockquote, pre, tr, section, article, " +
                "header, footer, figcaption, dt, dd, hr"
        ).forEach {
            it.prepend("\n")
            it.append("\n")
        }
        return root.wholeText()
            .replace('\u00A0', ' ')
            .replace(Regex("[ \\t\\x0B\\f\\r]+"), " ")
            .replace(Regex(" *\\n *"), "\n")
            .replace(Regex("\\n{3,}"), "\n\n")
            .trim()
    }

    private fun parseArchive(
        archive: EpubArchive,
        fallbackTitle: String,
        maxChapterLength: Int
    ): EpubBook {
        val containerXml = archive.readText("META-INF/container.xml")
        val container = parseXml(containerXml)
        val opfPath = container.getElementsByTag("rootfile")
            .map { it.attr("full-path").ifBlank { it.attr("fullPath") } }
            .firstOrNull { it.isNotBlank() }
            ?.let { normalizeZipPath(decodeHref(it)) }
            ?: throw EpubParseException(CORRUPT_MESSAGE)
        if (!archive.has(opfPath)) {
            throw EpubParseException(CORRUPT_MESSAGE)
        }

        val opfDir = parentDir(opfPath)
        val opf = parseXml(archive.readText(opfPath))
        val manifest = readManifest(opf, opfDir)
        val spine = readSpine(opf)
        checkDrm(archive, manifest)

        val title = firstDcText(opf, "title")?.ifBlank { null } ?: fallbackTitle
        val creators = dcTexts(opf, "creator")
        val author = creators.joinToString("、").ifBlank { "佚名" }
        val description = firstDcText(opf, "description")?.let { desc ->
            val plain = htmlToPlainText(desc).ifBlank { Jsoup.parse(desc).text() }
            plain.ifBlank { null }
        }

        val cover = readCover(archive, opf, manifest)
        val toc = readToc(archive, manifest, spine.tocId)
        val chapters = buildChapters(archive, manifest, spine.itemIds, toc)
        if (chapters.isEmpty()) {
            throw EpubParseException(EMPTY_MESSAGE)
        }
        return EpubBook(
            title = title.trim(),
            author = author.trim().ifBlank { "佚名" },
            description = description,
            coverBytes = cover?.first,
            coverMediaType = cover?.second,
            chapters = splitOversized(chapters, maxChapterLength)
        )
    }

    private fun readManifest(opf: Document, opfDir: String): List<ManifestItem> {
        return opf.getElementsByTag("item").mapNotNull { el ->
            val id = el.attr("id").trim()
            val href = el.attr("href").trim()
            if (id.isEmpty() || href.isEmpty()) return@mapNotNull null
            val path = joinPath(opfDir, href)
            ManifestItem(
                id = id,
                href = href,
                path = path,
                mediaType = el.attr("media-type").ifBlank { el.attr("mediaType") }.trim().lowercase(),
                properties = el.attr("properties").trim().lowercase()
                    .split(Regex("\\s+"))
                    .filter { it.isNotEmpty() }
                    .toSet()
            )
        }
    }

    private fun readSpine(opf: Document): Spine {
        val spineEl = opf.getElementsByTag("spine").firstOrNull()
        val tocId = spineEl?.attr("toc")?.trim().orEmpty()
        val itemIds = opf.getElementsByTag("itemref").mapNotNull { el ->
            val idref = el.attr("idref").trim()
            if (idref.isEmpty()) return@mapNotNull null
            val linear = el.attr("linear").trim()
            SpineItem(idref, linear.isEmpty() || linear.equals("yes", true))
        }
        return Spine(tocId, itemIds)
    }

    private fun checkDrm(archive: EpubArchive, manifest: List<ManifestItem>) {
        if (archive.has("META-INF/license.lcpl")) {
            throw EpubParseException(DRM_MESSAGE)
        }
        if (!archive.has("META-INF/encryption.xml")) return
        val xml = archive.readText("META-INF/encryption.xml")
        val doc = parseXml(xml)
        val encrypted = doc.allElements.filter {
            localName(it).equals("EncryptedData", ignoreCase = true)
        }
        if (encrypted.isEmpty()) {
            val uris = doc.allElements.filter {
                localName(it).equals("CipherReference", ignoreCase = true)
            }.map { cipherUri(it) }.filter { it.isNotBlank() }
            if (uris.any { !isFontResource(it, manifest) }) {
                throw EpubParseException(DRM_MESSAGE)
            }
            return
        }
        for (data in encrypted) {
            val alg = data.allElements.firstOrNull {
                localName(it).equals("EncryptionMethod", ignoreCase = true)
            }?.attr("Algorithm").orEmpty()
            val uri = data.allElements.firstOrNull {
                localName(it).equals("CipherReference", ignoreCase = true)
            }?.let { cipherUri(it) }.orEmpty()
            val font = isFontResource(uri, manifest)
            if (alg in FONT_OBFUSCATION_ALGS && font) {
                continue
            }
            throw EpubParseException(DRM_MESSAGE)
        }
    }

    private fun isFontResource(uri: String, manifest: List<ManifestItem>): Boolean {
        val path = normalizeZipPath(decodeHref(uri.substringBefore('#')))
        val ext = path.substringAfterLast('.', "").lowercase()
        if (ext in FONT_EXTS) return true
        val item = manifest.find { it.path.equals(path, true) }
        val type = item?.mediaType.orEmpty()
        return type.contains("font") || type.contains("opentype") || type.contains("truetype")
    }

    private fun cipherUri(el: Element): String {
        return el.attr("URI").ifBlank { el.attr("uri") }.ifBlank { el.attr("Uri") }
    }

    private fun readCover(
        archive: EpubArchive,
        opf: Document,
        manifest: List<ManifestItem>
    ): Pair<ByteArray, String>? {
        val byId = manifest.associateBy { it.id }
        val epub3 = manifest.firstOrNull { "cover-image" in it.properties }
        val coverId = opf.getElementsByTag("meta").firstOrNull {
            it.attr("name").equals("cover", ignoreCase = true)
        }?.attr("content")?.trim()
        val epub2 = coverId?.let { byId[it] }
        val named = manifest.firstOrNull { item ->
            isImage(item) && (
                item.path.substringAfterLast('/').contains("cover", ignoreCase = true) ||
                    item.id.contains("cover", ignoreCase = true)
                )
        }
        val item = epub3 ?: epub2 ?: named ?: return null
        if (!archive.has(item.path)) return null
        val bytes = archive.readBytes(item.path)
        if (bytes.isEmpty()) return null
        val media = item.mediaType.ifBlank { guessImageMediaType(item.path) }
        return bytes to media
    }

    private fun readToc(
        archive: EpubArchive,
        manifest: List<ManifestItem>,
        spineTocId: String
    ): List<TocItem> {
        val nav = manifest.firstOrNull { "nav" in it.properties }
        if (nav != null && archive.has(nav.path)) {
            val items = parseNav(archive.readText(nav.path), parentDir(nav.path))
            if (items.isNotEmpty()) return items
        }
        val ncx = manifest.firstOrNull { it.id == spineTocId }
            ?: manifest.firstOrNull { it.mediaType.contains("ncx") || it.path.endsWith(".ncx", true) }
        if (ncx != null && archive.has(ncx.path)) {
            val items = parseNcx(archive.readText(ncx.path), parentDir(ncx.path))
            if (items.isNotEmpty()) return items
        }
        return emptyList()
    }

    private fun parseNav(html: String, navDir: String): List<TocItem> {
        val doc = Jsoup.parse(html)
        val tocNav = doc.select("nav").firstOrNull { nav ->
            val type = nav.attr("epub:type") + " " + nav.attr("type") + " " + nav.attr("role")
            type.contains("toc", ignoreCase = true) || nav.attr("role").equals("doc-toc", true)
        } ?: doc.selectFirst("nav")
        val anchors = (tocNav ?: doc).select("a[href]")
        return anchors.mapNotNull { a ->
            val href = a.attr("href").trim()
            if (href.isEmpty() || href.startsWith("http", true)) return@mapNotNull null
            val title = a.text().trim()
            if (title.isEmpty()) return@mapNotNull null
            toTocItem(title, href, navDir)
        }
    }

    private fun parseNcx(xml: String, ncxDir: String): List<TocItem> {
        val doc = parseXml(xml)
        val points = doc.allElements.filter { localName(it).equals("navPoint", true) }
        val items = mutableListOf<TocItem>()
        for (point in points) {
            val title = point.allElements.firstOrNull { localName(it).equals("text", true) }
                ?.text()?.trim().orEmpty()
            val src = point.allElements.firstOrNull { localName(it).equals("content", true) }
                ?.attr("src")?.trim().orEmpty()
            if (title.isEmpty() || src.isEmpty()) continue
            items += toTocItem(title, src, ncxDir)
        }
        return items
    }

    private fun toTocItem(title: String, href: String, baseDir: String): TocItem {
        val fragment = href.substringAfter('#', missingDelimiterValue = "").ifBlank { null }
        val path = joinPath(baseDir, href)
        return TocItem(title, path, fragment)
    }

    private fun buildChapters(
        archive: EpubArchive,
        manifest: List<ManifestItem>,
        spine: List<SpineItem>,
        toc: List<TocItem>
    ): List<EpubChapter> {
        val byId = manifest.associateBy { it.id }
        val tocByPath = toc.groupBy { it.path.lowercase() }
        val linear = spine.filter { it.linear }
        val spineItems = if (linear.isNotEmpty()) linear else spine
        val chapters = mutableListOf<EpubChapter>()
        for (spineItem in spineItems) {
            val item = byId[spineItem.idref] ?: continue
            if (!isHtml(item) || "nav" in item.properties) continue
            if (!archive.has(item.path)) continue
            val html = archive.readText(item.path)
            val entries = tocByPath[item.path.lowercase()].orEmpty()
            val split = splitByFragments(html, entries)
            if (split != null) {
                chapters += split
                continue
            }
            val title = entries.firstOrNull()?.title?.ifBlank { null }
                ?: fallbackChapterTitle(html, chapters.size + 1)
            val text = htmlToPlainText(html)
            chapters += EpubChapter(title, text.ifBlank { title })
        }
        return chapters
    }

    private fun splitByFragments(html: String, entries: List<TocItem>): List<EpubChapter>? {
        val withFrag = entries.filter { !it.fragment.isNullOrBlank() }
        if (withFrag.size < 2) return null
        val doc = Jsoup.parse(html)
        doc.outputSettings().prettyPrint(false)
        val resolved = withFrag.mapNotNull { entry ->
            val id = entry.fragment ?: return@mapNotNull null
            val el = doc.getElementById(id) ?: return@mapNotNull null
            ResolvedAnchor(entry.title, el)
        }
        if (resolved.size < 2) return null
        val ordered = resolved.sortedBy { documentOrder(doc, it.element) }
        ordered.forEachIndexed { index, anchor ->
            anchor.element.before("\u0001EPUBSPLIT${index}\u0001")
        }
        val plain = htmlToPlainText(doc.outerHtml())
        val marker = Regex("\u0001EPUBSPLIT\\d+\u0001")
        val parts = plain.split(marker)
        if (parts.size < 2) return null
        val prefix = parts.first().trim()
        val result = mutableListOf<EpubChapter>()
        ordered.forEachIndexed { index, anchor ->
            val body = parts.getOrNull(index + 1)?.trim().orEmpty()
            val text = if (index == 0 && prefix.isNotEmpty()) {
                listOf(prefix, body).filter { it.isNotEmpty() }.joinToString("\n")
            } else {
                body
            }
            result += EpubChapter(anchor.title, text.ifBlank { anchor.title })
        }
        return result
    }

    private fun documentOrder(doc: Document, target: Element): Int {
        doc.allElements.forEachIndexed { index, el ->
            if (el === target) return index
        }
        return Int.MAX_VALUE
    }

    fun fallbackChapterTitle(html: String, index: Int): String {
        val doc = Jsoup.parse(html)
        val title = doc.title().trim()
        if (title.isNotEmpty() && !title.equals("untitled", true) && title != "未知") {
            return title
        }
        for (tag in listOf("h1", "h2", "h3")) {
            val heading = doc.selectFirst(tag)?.text()?.trim().orEmpty()
            if (heading.isNotEmpty()) return heading
        }
        return "第${index}章"
    }

    fun splitOversized(
        chapters: List<EpubChapter>,
        maxLength: Int = CHAPTER_CONTENT_MAX_LENGTH
    ): List<EpubChapter> {
        if (maxLength <= 0) return chapters
        val out = mutableListOf<EpubChapter>()
        for (chapter in chapters) {
            val content = chapter.content
            if (content.length <= maxLength) {
                out += chapter
                continue
            }
            var remaining = content
            var part = 1
            while (remaining.length > maxLength) {
                var cut = remaining.lastIndexOf('\n', maxLength)
                if (cut < maxLength / 2) cut = maxLength
                val piece = remaining.substring(0, cut).trim()
                val title = if (part == 1) chapter.title else "${chapter.title}（$part）"
                out += EpubChapter(title, piece.ifBlank { title })
                remaining = remaining.substring(cut).trim()
                part++
            }
            if (remaining.isNotBlank()) {
                val title = if (part == 1) chapter.title else "${chapter.title}（$part）"
                out += EpubChapter(title, remaining)
            }
        }
        return out
    }

    private fun isHtml(item: ManifestItem): Boolean {
        if (item.mediaType in HTML_TYPES) return true
        val path = item.path.lowercase()
        return path.endsWith(".xhtml") || path.endsWith(".html") || path.endsWith(".htm") ||
            path.endsWith(".xml")
    }

    private fun isImage(item: ManifestItem): Boolean {
        if (item.mediaType in IMAGE_TYPES || item.mediaType.startsWith("image/")) return true
        val path = item.path.lowercase()
        return path.endsWith(".jpg") || path.endsWith(".jpeg") || path.endsWith(".png") ||
            path.endsWith(".gif") || path.endsWith(".webp")
    }

    private fun guessImageMediaType(path: String): String {
        return when (path.substringAfterLast('.', "").lowercase()) {
            "png" -> "image/png"
            "gif" -> "image/gif"
            "webp" -> "image/webp"
            "svg" -> "image/svg+xml"
            else -> "image/jpeg"
        }
    }

    private fun firstDcText(doc: Document, local: String): String? {
        return dcTexts(doc, local).firstOrNull()
    }

    private fun dcTexts(doc: Document, local: String): List<String> {
        return doc.allElements.mapNotNull { el ->
            if (!localName(el).equals(local, ignoreCase = true)) return@mapNotNull null
            val text = el.text().trim()
            text.takeIf { it.isNotEmpty() }
        }
    }

    private fun parseXml(xml: String): Document {
        return Jsoup.parse(xml, "", Parser.xmlParser())
    }

    private fun localName(el: Element): String {
        return el.tagName().substringAfter(':')
    }

    internal fun decodeHref(href: String): String {
        val cleaned = href.substringBefore('#').substringBefore('?')
        return try {
            URLDecoder.decode(cleaned.replace("+", "%2B"), Charsets.UTF_8.name())
        } catch (_: Exception) {
            cleaned
        }
    }

    internal fun normalizeZipPath(path: String): String {
        val parts = mutableListOf<String>()
        for (part in path.replace('\\', '/').split('/')) {
            when (part) {
                "", "." -> Unit
                ".." -> if (parts.isNotEmpty()) parts.removeAt(parts.lastIndex)
                else -> parts.add(part)
            }
        }
        return parts.joinToString("/")
    }

    internal fun parentDir(path: String): String {
        val normalized = path.replace('\\', '/').trimEnd('/')
        val index = normalized.lastIndexOf('/')
        return if (index < 0) "" else normalized.substring(0, index)
    }

    internal fun joinPath(dir: String, href: String): String {
        val decoded = decodeHref(href)
        return if (decoded.startsWith("/")) {
            normalizeZipPath(decoded.removePrefix("/"))
        } else {
            normalizeZipPath(if (dir.isEmpty()) decoded else "$dir/$decoded")
        }
    }

    private data class ManifestItem(
        val id: String,
        val href: String,
        val path: String,
        val mediaType: String,
        val properties: Set<String>
    )

    private data class Spine(val tocId: String, val itemIds: List<SpineItem>)
    private data class SpineItem(val idref: String, val linear: Boolean)
    private data class TocItem(val title: String, val path: String, val fragment: String?)
    private data class ResolvedAnchor(val title: String, val element: Element)

    private class EpubArchive(file: File) : Closeable {
        private val zip = ZipFile(file)
        private val entries: Map<String, java.util.zip.ZipEntry> = zip.entries().asSequence()
            .filter { !it.isDirectory }
            .associateBy { normalizeZipPath(it.name) }

        fun has(path: String): Boolean = find(path) != null

        fun readBytes(path: String): ByteArray {
            val entry = find(path) ?: throw EpubParseException(CORRUPT_MESSAGE)
            return zip.getInputStream(entry).use { it.readBytes() }
        }

        fun readText(path: String): String = decodeXmlBytes(readBytes(path))

        private fun find(path: String): java.util.zip.ZipEntry? {
            val normalized = normalizeZipPath(path)
            entries[normalized]?.let { return it }
            return entries.entries.firstOrNull { it.key.equals(normalized, ignoreCase = true) }?.value
        }

        override fun close() {
            zip.close()
        }
    }

    private fun decodeXmlBytes(bytes: ByteArray): String {
        if (bytes.size >= 3 &&
            bytes[0] == 0xEF.toByte() &&
            bytes[1] == 0xBB.toByte() &&
            bytes[2] == 0xBF.toByte()
        ) {
            return String(bytes, 3, bytes.size - 3, Charsets.UTF_8)
        }
        if (bytes.size >= 2 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xFE.toByte()) {
            return String(bytes, Charsets.UTF_16LE)
        }
        if (bytes.size >= 2 && bytes[0] == 0xFE.toByte() && bytes[1] == 0xFF.toByte()) {
            return String(bytes, Charsets.UTF_16BE)
        }
        val head = String(bytes, 0, min(240, bytes.size), Charsets.ISO_8859_1)
        val encoding = Regex(
            """encoding\s*=\s*["']([^"']+)["']""",
            RegexOption.IGNORE_CASE
        ).find(head)?.groupValues?.getOrNull(1)
        val charset = try {
            if (encoding.isNullOrBlank()) Charsets.UTF_8 else Charset.forName(encoding)
        } catch (_: Exception) {
            Charsets.UTF_8
        }
        return String(bytes, charset)
    }
}

data class EpubBook(
    val title: String,
    val author: String,
    val description: String?,
    val coverBytes: ByteArray?,
    val coverMediaType: String?,
    val chapters: List<EpubChapter>
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is EpubBook) return false
        return title == other.title &&
            author == other.author &&
            description == other.description &&
            coverMediaType == other.coverMediaType &&
            chapters == other.chapters &&
            coverBytes.contentEquals(other.coverBytes)
    }

    override fun hashCode(): Int {
        var result = title.hashCode()
        result = 31 * result + author.hashCode()
        result = 31 * result + (description?.hashCode() ?: 0)
        result = 31 * result + (coverBytes?.contentHashCode() ?: 0)
        result = 31 * result + (coverMediaType?.hashCode() ?: 0)
        result = 31 * result + chapters.hashCode()
        return result
    }
}

data class EpubChapter(
    val title: String,
    val content: String
)

class EpubParseException(message: String, cause: Throwable? = null) : Exception(message, cause)
