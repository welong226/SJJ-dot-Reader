package com.sjianjun.reader.module.reader.font

import android.content.Context
import android.text.InputType
import android.widget.EditText
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.sjianjun.reader.bean.FontInfo
import com.sjianjun.reader.utils.toast

object FontManageDialogs {
    fun showImportNameDialog(
        context: Context,
        defaultName: String,
        onImport: (String) -> Unit,
    ) {
        val editText = nameEditText(context, defaultName)
        MaterialAlertDialogBuilder(context)
            .setTitle("设置字体名称")
            .setView(editText)
            .setPositiveButton("导入") { _, _ ->
                onImport(editText.text?.toString().orEmpty())
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    fun showManageMenu(
        context: Context,
        fontInfo: FontInfo,
        onRename: () -> Unit,
        onDelete: () -> Unit,
    ) {
        if (!fontInfo.isCustomFont()) {
            toast("内置字体无法重命名或删除:${fontInfo.name}")
            return
        }
        MaterialAlertDialogBuilder(context)
            .setTitle(fontInfo.name ?: "自定义字体")
            .setItems(arrayOf("重命名", "删除")) { _, which ->
                if (which == 0) onRename() else onDelete()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    fun showRenameDialog(
        context: Context,
        fontInfo: FontInfo,
        onRename: (String) -> Unit,
    ) {
        if (!fontInfo.isCustomFont()) {
            toast("内置字体无法重命名:${fontInfo.name}")
            return
        }
        val editText = nameEditText(context, fontInfo.name.orEmpty())
        MaterialAlertDialogBuilder(context)
            .setTitle("重命名字体")
            .setView(editText)
            .setPositiveButton("保存") { _, _ ->
                onRename(editText.text?.toString().orEmpty())
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    fun showDeleteConfirm(
        context: Context,
        fontInfo: FontInfo,
        onDelete: () -> Unit,
    ) {
        if (!fontInfo.isCustomFont()) {
            toast("内置字体无法删除:${fontInfo.name}")
            return
        }
        MaterialAlertDialogBuilder(context)
            .setTitle("删除字体")
            .setMessage("确定删除字体“${fontInfo.name}”吗？删除后无法恢复。")
            .setPositiveButton("删除") { _, _ -> onDelete() }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    fun showImportedFontPicker(
        context: Context,
        fonts: List<FontInfo>,
        onPick: (FontInfo) -> Unit,
    ) {
        if (fonts.isEmpty()) {
            toast("还没有导入的字体")
            return
        }
        val names = fonts.map { it.name ?: "自定义字体" }.toTypedArray()
        MaterialAlertDialogBuilder(context)
            .setTitle("管理导入字体")
            .setItems(names) { _, which ->
                fonts.getOrNull(which)?.let(onPick)
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun nameEditText(context: Context, value: String): EditText {
        return EditText(context).apply {
            setText(value)
            setSelection(text?.length ?: 0)
            hint = "字体名称"
            inputType = InputType.TYPE_CLASS_TEXT
        }
    }
}
