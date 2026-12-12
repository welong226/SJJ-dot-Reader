package com.sjianjun.reader.repository.dao

import androidx.room.Dao
import androidx.room.Delete
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.Query
import com.sjianjun.reader.bean.BookSource

@Dao
interface BookSourceDao {

    @Query("select * from BookSource where id = (select bookSourceId from Book where id=:bookId)")
    fun getBookSourceByBookId(bookId: String): BookSource?

    @Query("select * from BookSource order by id")
    fun getAllBookSource(): List<BookSource>

    @Query("select * from BookSource where id=:id")
    fun getBookSourceById(id: String): BookSource?

    /**
     * 批量取多个书源。一次性 IN 查询，替代按书源 id 逐本查询。
     */
    @Query("select * from BookSource where id in (:ids)")
    fun getBookSourcesByIds(ids: List<String>): List<BookSource>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    fun insertBookSource(source: List<BookSource>)

    @Delete
    fun deleteBookSource(source: List<BookSource>)

    /**
     * 删除脚本异常巨大的书源（例如误把 GitHub 网页 HTML 当脚本导入，单行超过
     * CursorWindow 上限后，任何全表查询都会抛 Row too big，列表和导入全部卡死）。
     * 用 length() 在 SQL 端过滤，不把大字段读进 CursorWindow。
     * 返回删除行数。
     */
    @Query("DELETE FROM BookSource WHERE length(js) > :maxChars")
    fun deleteOversizedBookSource(maxChars: Int): Int
}