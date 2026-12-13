package com.sjianjun.reader.module.search

import com.sjianjun.reader.bean.SearchResult
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 搜索相关性：简繁归一、分层排序、junk 字符交集过滤。
 */
class SearchRankingTest {

    private fun group(title: String, author: String = "", sources: Int = 1): List<SearchResult> {
        return List(sources) { i ->
            SearchResult().apply {
                bookTitle = title
                bookAuthor = author
                bookUrl = "https://example.com/${title.hashCode()}/$i"
            }
        }
    }

    private fun titles(sorted: List<List<SearchResult>>): List<String> =
        sorted.map { it.first().bookTitle }

    @Test
    fun `normalize trad and simp to same key`() {
        val simp = SearchRanking.normalizeForCompare("骗子厨神上节目")
        val trad = SearchRanking.normalizeForCompare("騙子廚神上節目")
        assertEquals(simp, trad)
        assertEquals("骗子厨神上节目", simp)
    }

    @Test
    fun `normalize strips spaces and punctuation`() {
        assertEquals(
            "以前我是骗子但现在叫我厨神",
            SearchRanking.normalizeForCompare("《以前我是騙子，但現在叫我廚神！》"),
        )
    }

    @Test
    fun `simp query puts matching titles in tier2 front`() {
        val query = "骗子厨神上节目"
        val sorted = SearchRanking.filterAndSort(
            query,
            listOf(
                group("南宋一代目"),
                group("骗子从良系统", sources = 5),
                group("骗子厨神上节目，一不小心成真了", sources = 2),
                group("騙子廚神上節目，一不小心成真了", sources = 1),
                group("我真不是骗子", sources = 4),
                group("607室的性奴隶+番外"),
            ),
        )
        val front = titles(sorted).take(2)
        assertTrue(front.contains("骗子厨神上节目，一不小心成真了"))
        assertTrue(front.contains("騙子廚神上節目，一不小心成真了"))
        // tier2 contains；startsWith 优先，两本都以 query 开头且简繁归一后相同，
        // 书源数多的在前
        assertEquals("骗子厨神上节目，一不小心成真了", front[0])
        assertEquals("騙子廚神上節目，一不小心成真了", front[1])
    }

    @Test
    fun `trad query same tier2 ordering`() {
        val query = "騙子廚神上節目"
        val sorted = SearchRanking.filterAndSort(
            query,
            listOf(
                group("我真不是骗子", sources = 3),
                group("骗子厨神上节目，一不小心成真了", sources = 2),
                group("騙子廚神上節目，一不小心成真了", sources = 1),
                group("骗子从良系统", sources = 5),
            ),
        )
        val front = titles(sorted).take(2)
        assertEquals("骗子厨神上节目，一不小心成真了", front[0])
        assertEquals("騙子廚神上節目，一不小心成真了", front[1])
    }

    @Test
    fun `partial title beats weak char hits`() {
        val query = "骗子厨神"
        val sorted = SearchRanking.filterAndSort(
            query,
            listOf(
                group("骗子从良系统", sources = 8),
                group("我真不是骗子", sources = 7),
                group("以前我是騙子，但現在叫我廚神！", sources = 1),
            ),
        )
        assertEquals("以前我是騙子，但現在叫我廚神！", titles(sorted).first())
    }

    @Test
    fun `filter drops zero-overlap junk titles`() {
        val query = "骗子厨神上节目"
        val sorted = SearchRanking.filterAndSort(
            query,
            listOf(
                group("骗子厨神上节目，一不小心成真了"),
                group("607室的性奴隶+番外"),
                group("同坠[HE]+番外"),
                group("南宋一代目"),
                group("骗子从良系统"),
            ),
        )
        val out = titles(sorted)
        assertFalse(out.contains("607室的性奴隶+番外"))
        assertFalse(out.contains("同坠[HE]+番外"))
        // 「南宋一代目」与 query 仅偶然共字「目」，按零有效交集策略：
        // 实现为字面零交集才丢；「目」相交时仍可能保留，但不得排到 contains 之前。
        // 用更干净的零交集 query 再验一次纯 junk：
        val onlyJunk = SearchRanking.filterAndSort(
            "厨神上节目",
            listOf(
                group("607室的性奴隶+番外"),
                group("同坠[HE]+番外"),
                // 无「目」时：
                group("南宋一代"),
            ),
        )
        // 全被判 junk 时保留原集合，避免搜空
        assertEquals(3, onlyJunk.size)

        val mixed = SearchRanking.filterAndSort(
            "厨神上节目",
            listOf(
                group("607室的性奴隶+番外"),
                group("同坠[HE]+番外"),
                group("南宋一代"),
                group("厨神上节目之旅"),
            ),
        )
        assertEquals(listOf("厨神上节目之旅"), titles(mixed))
    }

    @Test
    fun `filter drops listed junk against chef query when no shared chars`() {
        // 「骗子厨神」与三本 junk 无字符交集（「上节目」才与「目」相交）
        val sorted = SearchRanking.filterAndSort(
            "骗子厨神",
            listOf(
                group("以前我是騙子，但現在叫我廚神！"),
                group("607室的性奴隶+番外"),
                group("同坠[HE]+番外"),
                group("南宋一代目"),
            ),
        )
        val out = titles(sorted)
        assertEquals(listOf("以前我是騙子，但現在叫我廚神！"), out)
        assertFalse(out.contains("607室的性奴隶+番外"))
        assertFalse(out.contains("同坠[HE]+番外"))
        assertFalse(out.contains("南宋一代目"))
    }

    @Test
    fun `author search keeps egg burger trad and simp`() {
        val tradAuthor = "來個雞蛋漢堡"
        val simpAuthor = "来个鸡蛋汉堡"
        for (query in listOf(tradAuthor, simpAuthor)) {
            val sorted = SearchRanking.filterAndSort(
                query,
                listOf(
                    group("无关书名A", author = "张三", sources = 9),
                    group("某本小说", author = tradAuthor, sources = 1),
                    group("另一本", author = simpAuthor, sources = 2),
                    group("607室的性奴隶+番外"),
                ),
            )
            val out = titles(sorted)
            assertTrue(out.contains("某本小说"))
            assertTrue(out.contains("另一本"))
            assertFalse(out.contains("607室的性奴隶+番外"))
            // tier3 作者命中应排在无命中之前
            assertTrue(out.indexOf("另一本") < out.indexOf("无关书名A") || !out.contains("无关书名A"))
        }
    }

    @Test
    fun `tier1 exact title before contains`() {
        val sorted = SearchRanking.filterAndSort(
            "骗子厨神上节目",
            listOf(
                group("骗子厨神上节目，一不小心成真了", sources = 9),
                group("骗子厨神上节目", sources = 1),
            ),
        )
        assertEquals("骗子厨神上节目", titles(sorted).first())
    }

    @Test
    fun `empty filter fallback keeps all when nothing overlaps`() {
        val groups = listOf(
            group("607室的性奴隶+番外"),
            group("同坠[HE]+番外"),
        )
        val sorted = SearchRanking.filterAndSort("骗子厨神", groups)
        assertEquals(2, sorted.size)
    }
}
