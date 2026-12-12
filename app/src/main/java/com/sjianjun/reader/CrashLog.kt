package com.sjianjun.reader

import android.content.Context
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 本地崩溃记录：闪退时把堆栈写到 externalFilesDir/last-crash.txt，
 * 下次启动 MainActivity 读出来弹窗展示（可复制），读完即删。
 * Bugly 初始化函数存在但从未被调用，线上崩溃一直没有记录可查。
 */
object CrashLog {

    private fun file(context: Context): File =
        File(context.getExternalFilesDir(null), "last-crash.txt")

    fun install(context: Context) {
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            try {
                val sw = StringWriter()
                throwable.printStackTrace(PrintWriter(sw))
                val time = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.getDefault()).format(Date())
                file(context).writeText(
                    "time: $time\nthread: ${thread.name}\n$sw"
                )
            } catch (_: Throwable) {
                // 记录失败不能影响原本的崩溃流程
            }
            previous?.uncaughtException(thread, throwable)
        }
    }

    /** 读取并删除上次崩溃记录，没有则返回 null。 */
    fun consume(context: Context): String? {
        val f = file(context)
        if (!f.exists()) return null
        val text = runCatching { f.readText() }.getOrNull()
        f.delete()
        return text?.takeIf { it.isNotBlank() }
    }
}
