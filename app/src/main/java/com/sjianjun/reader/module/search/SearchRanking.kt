package com.sjianjun.reader.module.search

import com.sjianjun.reader.bean.SearchResult
import com.sjianjun.reader.utils.ChineseUtils

/**
 * 搜索结果相关性排序与 junk 过滤。
 *
 * 简繁/大小写/空白标点归一化仅用于比较与打分，不改写展示标题或入库 book.title。
 */
object SearchRanking {

    private val stripCharsRegex = Regex("""[\s\p{Punct}\u3000-\u303F\uFF00-\uFFEF\u2000-\u206F「」『』【】《》〈〉（）()\[\]{}<>·…—_\-+=|\\/@#$%^&*~`"'‘’“”、，。！？；：]+""")

    /** 归一化：转简体、小写、去掉空白与常见标点。仅用于 compare/score。 */
    fun normalizeForCompare(text: String): String {
        if (text.isEmpty()) return ""
        val simplified = ChineseUtils.t2s(text)
        return stripCharsRegex.replace(simplified.lowercase(), "")
    }

    /**
     * 过滤无字符交集的 junk（query 有效字符 ≥ 2 时），再按层级排序。
     * 若过滤后为空则保留原集合（避免搜空）。
     */
    fun filterAndSort(
        query: String,
        groups: Collection<List<SearchResult>>,
    ): List<List<SearchResult>> {
        if (groups.isEmpty()) return emptyList()
        val normQuery = normalizeForCompare(query)
        val filtered = filterJunk(normQuery, groups)
        return filtered.sortedWith(groupComparator(normQuery))
    }

    internal fun filterJunk(
        normQuery: String,
        groups: Collection<List<SearchResult>>,
    ): List<List<SearchResult>> {
        if (normQuery.length < 2) return groups.toList()
        val queryChars = normQuery.toSet()
        val kept = groups.filter { group ->
            val sample = group.first()
            val haystack = normalizeForCompare(sample.bookTitle) + normalizeForCompare(sample.bookAuthor)
            queryChars.any { it in haystack }
        }
        return if (kept.isEmpty()) groups.toList() else kept
    }

    internal fun groupComparator(normQuery: String): Comparator<List<SearchResult>> {
        return Comparator { a, b ->
            val ra = rankKey(normQuery, a)
            val rb = rankKey(normQuery, b)
            ra.compareTo(rb)
        }
    }

    /**
     * 越小越靠前。打包为可比较的多级键：
     * tier → startsWith(0/1) → -partialScore → -sourceCount → titleLenDelta
     *
     * Tier1–3 的 partialScore 恒为 0，因此仍按书源数 / 标题长度决胜；
     * Tier4 先比部分命中分，再比书源数（避免弱字命中仅因书源多压过强语义命中）。
     */
    internal fun rankKey(normQuery: String, group: List<SearchResult>): RankKey {
        val sample = group.first()
        val normTitle = normalizeForCompare(sample.bookTitle)
        val normAuthor = normalizeForCompare(sample.bookAuthor)
        val sourceCount = group.size

        when {
            normQuery.isNotEmpty() && normTitle == normQuery -> {
                return RankKey(
                    tier = 1,
                    startsWith = 0,
                    negSourceCount = -sourceCount,
                    titleLenDelta = 0,
                    negPartialScore = 0,
                )
            }
            normQuery.isNotEmpty() && normTitle.contains(normQuery) -> {
                val starts = if (normTitle.startsWith(normQuery)) 0 else 1
                val lenDelta = kotlin.math.abs(normTitle.length - normQuery.length)
                return RankKey(
                    tier = 2,
                    startsWith = starts,
                    negSourceCount = -sourceCount,
                    titleLenDelta = lenDelta,
                    negPartialScore = 0,
                )
            }
            normQuery.isNotEmpty() && (normAuthor == normQuery || normAuthor.contains(normQuery)) -> {
                return RankKey(
                    tier = 3,
                    startsWith = if (normAuthor == normQuery) 0 else 1,
                    negSourceCount = -sourceCount,
                    titleLenDelta = 0,
                    negPartialScore = 0,
                )
            }
            else -> {
                val partial = partialScore(normQuery, normTitle, normAuthor)
                return RankKey(
                    tier = 4,
                    startsWith = 1,
                    negSourceCount = -sourceCount,
                    titleLenDelta = Int.MAX_VALUE / 4,
                    negPartialScore = -partial,
                )
            }
        }
    }

    /**
     * Tier4 部分命中分：bigram 命中 + 唯一字符覆盖 + 有序子序列，放大到整数。
     */
    internal fun partialScore(normQuery: String, normTitle: String, normAuthor: String): Int {
        if (normQuery.isEmpty()) return 0
        val haystack = normTitle + normAuthor
        if (haystack.isEmpty()) return 0

        val bigramScore = bigramHitRate(normQuery, haystack)
        val charScore = uniqueCharOverlap(normQuery, haystack)
        val subseqScore = orderedSubsequenceHitRate(normQuery, haystack)
        // 权重：bigram 最能区分「骗子厨神」类连续语义，其次字符覆盖，再次有序子序列
        return (bigramScore * 1000 + charScore * 100 + subseqScore * 10).toInt()
    }

    private fun bigramHitRate(query: String, haystack: String): Double {
        if (query.length < 2) {
            return if (query.isNotEmpty() && haystack.contains(query)) 1.0 else 0.0
        }
        var hits = 0
        val total = query.length - 1
        for (i in 0 until total) {
            val bg = query.substring(i, i + 2)
            if (haystack.contains(bg)) hits++
        }
        return hits.toDouble() / total
    }

    private fun uniqueCharOverlap(query: String, haystack: String): Double {
        val q = query.toSet()
        if (q.isEmpty()) return 0.0
        val h = haystack.toSet()
        return q.count { it in h }.toDouble() / q.size
    }

    private fun orderedSubsequenceHitRate(query: String, haystack: String): Double {
        if (query.isEmpty()) return 0.0
        var qi = 0
        for (c in haystack) {
            if (qi < query.length && c == query[qi]) qi++
        }
        return qi.toDouble() / query.length
    }

    data class RankKey(
        val tier: Int,
        val startsWith: Int,
        val negSourceCount: Int,
        val titleLenDelta: Int,
        val negPartialScore: Int,
    ) : Comparable<RankKey> {
        override fun compareTo(other: RankKey): Int {
            val c1 = tier.compareTo(other.tier)
            if (c1 != 0) return c1
            val c2 = startsWith.compareTo(other.startsWith)
            if (c2 != 0) return c2
            val c3 = negPartialScore.compareTo(other.negPartialScore)
            if (c3 != 0) return c3
            val c4 = negSourceCount.compareTo(other.negSourceCount)
            if (c4 != 0) return c4
            return titleLenDelta.compareTo(other.titleLenDelta)
        }
    }
}
