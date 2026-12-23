package com.sjianjun.reader.module.reader.epub

import java.io.File
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

internal object EpubFixtures {
    val PNG_1X1: ByteArray = byteArrayOf(
        0x89.toByte(), 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,
        0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,
        0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
        0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15.toByte(), 0xC4.toByte(),
        0x89.toByte(), 0x00, 0x00, 0x00, 0x0A, 0x49, 0x44, 0x41,
        0x54, 0x78, 0x9C.toByte(), 0x63, 0x00, 0x01, 0x00, 0x00,
        0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4.toByte(), 0x00,
        0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE.toByte(),
        0x42, 0x60, 0x82.toByte()
    )

    fun writeEpub3(file: File, includeCover: Boolean = true) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["OEBPS/content.opf"] = epub3Opf(includeCover).toByteArray()
        entries["OEBPS/nav.xhtml"] = epub3Nav().toByteArray()
        entries["OEBPS/chapter1.xhtml"] = chapterXhtml(
            "第一章",
            "<h1>第一章</h1><p>第一段正文。</p><p>第二段正文。</p>"
        ).toByteArray()
        entries["OEBPS/chapter2.xhtml"] = chapterXhtml(
            "第二章",
            "<h1>第二章</h1><p>后续章节内容。</p>"
        ).toByteArray()
        if (includeCover) {
            entries["OEBPS/cover.png"] = PNG_1X1
        }
        writeZip(file, entries)
    }

    fun writeEpub2(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OPS/package.opf").toByteArray()
        entries["OPS/package.opf"] = epub2Opf().toByteArray()
        entries["OPS/toc.ncx"] = epub2Ncx().toByteArray()
        entries["OPS/chapter1.xhtml"] = chapterXhtml(
            "序章",
            "<h2>序章</h2><p>EPUB2 正文甲。</p>"
        ).toByteArray()
        entries["OPS/chapter2.xhtml"] = chapterXhtml(
            "本篇",
            "<h2>本篇</h2><p>EPUB2 正文乙。</p>"
        ).toByteArray()
        entries["OPS/cover.jpg"] = PNG_1X1
        writeZip(file, entries)
    }

    fun writeFragmentEpub(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["OEBPS/content.opf"] = fragmentOpf().toByteArray()
        entries["OEBPS/nav.xhtml"] = fragmentNav().toByteArray()
        entries["OEBPS/all.xhtml"] = chapterXhtml(
            "合集",
            """
            <h1 id="c1">上篇</h1>
            <p>上篇段落。</p>
            <h1 id="c2">下篇</h1>
            <p>下篇段落。</p>
            """.trimIndent()
        ).toByteArray()
        writeZip(file, entries)
    }

    fun writeFallbackMetaEpub(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["OEBPS/content.opf"] = fallbackOpf().toByteArray()
        entries["OEBPS/chapter1.xhtml"] = chapterXhtml(
            "",
            "<h3>从标题回退</h3><p>没有目录时用标题。</p>"
        ).toByteArray()
        writeZip(file, entries)
    }

    fun writeHtmlNoiseEpub(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["OEBPS/content.opf"] = htmlNoiseOpf().toByteArray()
        entries["OEBPS/chapter1.xhtml"] = """
            <?xml version="1.0" encoding="utf-8"?>
            <html xmlns="http://www.w3.org/1999/xhtml">
            <head>
              <title>噪音页</title>
              <style>p { color: red; }</style>
              <script>alert('x')</script>
            </head>
            <body>
              <script>document.write('hidden')</script>
              <p>可见段落一。</p>
              <p>可见段落二。</p>
            </body>
            </html>
        """.trimIndent().toByteArray()
        writeZip(file, entries)
    }

    fun writeDrmEpub(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["META-INF/encryption.xml"] = """
            <?xml version="1.0" encoding="UTF-8"?>
            <encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"
                        xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
              <enc:EncryptedData>
                <enc:EncryptionMethod Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
                <enc:CipherData>
                  <enc:CipherReference URI="OEBPS/chapter1.xhtml"/>
                </enc:CipherData>
              </enc:EncryptedData>
            </encryption>
        """.trimIndent().toByteArray()
        entries["OEBPS/content.opf"] = htmlNoiseOpf().toByteArray()
        entries["OEBPS/chapter1.xhtml"] = chapterXhtml("加密章", "<p>secret</p>").toByteArray()
        writeZip(file, entries)
    }

    fun writeFontObfuscationEpub(file: File) {
        val entries = linkedMapOf<String, ByteArray>()
        entries["META-INF/container.xml"] = container("OEBPS/content.opf").toByteArray()
        entries["META-INF/encryption.xml"] = """
            <?xml version="1.0" encoding="UTF-8"?>
            <encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"
                        xmlns:enc="http://www.w3.org/2001/04/xmlenc#">
              <enc:EncryptedData>
                <enc:EncryptionMethod Algorithm="http://www.idpf.org/2008/embedding"/>
                <enc:CipherData>
                  <enc:CipherReference URI="OEBPS/fonts/body.otf"/>
                </enc:CipherData>
              </enc:EncryptedData>
            </encryption>
        """.trimIndent().toByteArray()
        entries["OEBPS/content.opf"] = fontOpf().toByteArray()
        entries["OEBPS/chapter1.xhtml"] = chapterXhtml("字体章", "<p>字体混淆仍应可读。</p>").toByteArray()
        entries["OEBPS/fonts/body.otf"] = byteArrayOf(0, 1, 2, 3)
        writeZip(file, entries)
    }

    fun writeCorruptZip(file: File) {
        file.writeBytes(byteArrayOf(0x50, 0x4B, 0x03, 0x04, 0, 1, 2, 3, 4, 5))
    }

    fun writePlainZip(file: File) {
        writeZip(file, mapOf("readme.txt" to "not epub".toByteArray()))
    }

    private fun writeZip(file: File, entries: Map<String, ByteArray>) {
        ZipOutputStream(file.outputStream()).use { zos ->
            val mime = "application/epub+zip".toByteArray()
            val mimeEntry = ZipEntry("mimetype")
            mimeEntry.method = ZipEntry.STORED
            mimeEntry.size = mime.size.toLong()
            mimeEntry.compressedSize = mime.size.toLong()
            mimeEntry.crc = CRC32().apply { update(mime) }.value
            zos.putNextEntry(mimeEntry)
            zos.write(mime)
            zos.closeEntry()
            for ((name, bytes) in entries) {
                zos.putNextEntry(ZipEntry(name))
                zos.write(bytes)
                zos.closeEntry()
            }
        }
    }

    private fun container(opfPath: String) = """
        <?xml version="1.0" encoding="UTF-8"?>
        <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
          <rootfiles>
            <rootfile full-path="$opfPath" media-type="application/oebps-package+xml"/>
          </rootfiles>
        </container>
    """.trimIndent()

    private fun epub3Opf(includeCover: Boolean): String {
        val coverItem = if (includeCover) {
            """<item id="cover" href="cover.png" media-type="image/png" properties="cover-image"/>"""
        } else {
            ""
        }
        return """
            <?xml version="1.0" encoding="UTF-8"?>
            <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
              <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
                <dc:title>测试书名三</dc:title>
                <dc:creator>测试作者</dc:creator>
                <dc:description>这是一本测试简介。</dc:description>
              </metadata>
              <manifest>
                <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
                $coverItem
                <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
                <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
              </manifest>
              <spine>
                <itemref idref="c1"/>
                <itemref idref="c2"/>
              </spine>
            </package>
        """.trimIndent()
    }

    private fun epub3Nav() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
        <head><title>目录</title></head>
        <body>
          <nav epub:type="toc">
            <ol>
              <li><a href="chapter1.xhtml">目录第一章</a></li>
              <li><a href="chapter2.xhtml">目录第二章</a></li>
            </ol>
          </nav>
        </body>
        </html>
    """.trimIndent()

    private fun epub2Opf() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="2.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
            <dc:title>测试书名二</dc:title>
            <dc:creator>二代作者</dc:creator>
            <dc:description>EPUB2 简介</dc:description>
            <meta name="cover" content="cover-image"/>
          </metadata>
          <manifest>
            <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
            <item id="cover-image" href="cover.jpg" media-type="image/jpeg"/>
            <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
            <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
          </manifest>
          <spine toc="ncx">
            <itemref idref="c1"/>
            <itemref idref="c2"/>
          </spine>
        </package>
    """.trimIndent()

    private fun epub2Ncx() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
          <navMap>
            <navPoint id="n1" playOrder="1">
              <navLabel><text>NCX 序章</text></navLabel>
              <content src="chapter1.xhtml"/>
            </navPoint>
            <navPoint id="n2" playOrder="2">
              <navLabel><text>NCX 本篇</text></navLabel>
              <content src="chapter2.xhtml"/>
            </navPoint>
          </navMap>
        </ncx>
    """.trimIndent()

    private fun fragmentOpf() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
            <dc:title>锚点书</dc:title>
            <dc:creator>锚点作者</dc:creator>
          </metadata>
          <manifest>
            <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
            <item id="all" href="all.xhtml" media-type="application/xhtml+xml"/>
          </manifest>
          <spine>
            <itemref idref="all"/>
          </spine>
        </package>
    """.trimIndent()

    private fun fragmentNav() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
        <body>
          <nav epub:type="toc">
            <ol>
              <li><a href="all.xhtml#c1">上篇目录</a></li>
              <li><a href="all.xhtml#c2">下篇目录</a></li>
            </ol>
          </nav>
        </body>
        </html>
    """.trimIndent()

    private fun fallbackOpf() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
          </metadata>
          <manifest>
            <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
          </manifest>
          <spine>
            <itemref idref="c1"/>
          </spine>
        </package>
    """.trimIndent()

    private fun htmlNoiseOpf() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
            <dc:title>噪音书</dc:title>
            <dc:creator>作者</dc:creator>
          </metadata>
          <manifest>
            <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
          </manifest>
          <spine>
            <itemref idref="c1"/>
          </spine>
        </package>
    """.trimIndent()

    private fun fontOpf() = """
        <?xml version="1.0" encoding="UTF-8"?>
        <package xmlns="http://www.idpf.org/2007/opf" unique-identifier="bookid" version="3.0">
          <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
            <dc:title>字体书</dc:title>
            <dc:creator>作者</dc:creator>
          </metadata>
          <manifest>
            <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
            <item id="font" href="fonts/body.otf" media-type="application/vnd.ms-opentype"/>
          </manifest>
          <spine>
            <itemref idref="c1"/>
          </spine>
        </package>
    """.trimIndent()

    private fun chapterXhtml(title: String, body: String) = """
        <?xml version="1.0" encoding="utf-8"?>
        <html xmlns="http://www.w3.org/1999/xhtml">
        <head><title>$title</title></head>
        <body>
        $body
        </body>
        </html>
    """.trimIndent()
}
