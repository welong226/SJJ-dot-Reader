package com.sjianjun.reader.utils

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class GithubReleaseParserTest {
    private val json = """
        [
          {
            "tag_name": "2.2.159-debug",
            "draft": false,
            "prerelease": true,
            "body": "debug notes",
            "assets": [
              {"name": "debug.apk", "browser_download_url": "https://example.com/debug-159.apk"}
            ]
          },
          {
            "tag_name": "cf-bridge-2.2.148",
            "draft": false,
            "prerelease": false,
            "body": "old",
            "assets": [
              {"name": "old.apk", "browser_download_url": "https://example.com/old.apk"}
            ]
          },
          {
            "tag_name": "2.2.134",
            "draft": false,
            "prerelease": false,
            "body": "release notes",
            "assets": [
              {"name": "release.apk", "browser_download_url": "https://example.com/release-134.apk"}
            ]
          }
        ]
    """.trimIndent()

    @Test
    fun `debug 建置挑選最新 debug tag`() {
        val info = GithubReleaseParser.pickRelease(json, debugBuild = true)!!
        assertEquals("2.2.159", info.lastVersion)
        assertEquals("https://example.com/debug-159.apk", info.downloadApkUrl)
        assertEquals("debug notes", info.updateContent)
    }

    @Test
    fun `正式建置略過 debug 與非正式 tag`() {
        val info = GithubReleaseParser.pickRelease(json, debugBuild = false)!!
        assertEquals("2.2.134", info.lastVersion)
        assertEquals("https://example.com/release-134.apk", info.downloadApkUrl)
    }

    @Test
    fun `非正式 tag 不會被當成版本號`() {
        assertNull(GithubReleaseParser.parseVersionTag("cf-bridge-2.2.148"))
        assertEquals("2.2.159", GithubReleaseParser.parseVersionTag("2.2.159-debug")!!.version)
    }
}
