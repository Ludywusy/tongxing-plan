package cn.edu.lzu.tongxing_plan

import android.app.Activity
import android.content.ActivityNotFoundException
import android.content.Intent
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.IOException

class MainActivity : FlutterActivity() {
    private val calendarRequest = 6311
    private var pending: Pair<MethodChannel.Result, String>? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "tongxing/calendar")
            .setMethodCallHandler { call, result ->
                if (call.method != "save") {
                    result.notImplemented()
                    return@setMethodCallHandler
                }
                val content = call.argument<String>("content")
                if (pending != null || content.isNullOrEmpty()) {
                    result.error("INVALID_REQUEST", "请重新预览日历。", null)
                    return@setMethodCallHandler
                }
                val picker = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                    addCategory(Intent.CATEGORY_OPENABLE)
                    type = "text/calendar"
                    putExtra(Intent.EXTRA_TITLE, call.argument<String>("filename") ?: "tongxing.ics")
                }
                pending = Pair(result, content)
                try {
                    startActivityForResult(picker, calendarRequest)
                } catch (_: ActivityNotFoundException) {
                    pending = null
                    result.error("NO_PICKER", "没有可用的文件选择器。", null)
                }
            }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode != calendarRequest) {
            super.onActivityResult(requestCode, resultCode, data)
            return
        }
        val (reply, calendar) = pending ?: return
        pending = null
        val uri = data?.data
        if (resultCode != Activity.RESULT_OK || uri == null) {
            reply.success(false)
            return
        }
        // The selected document may be backed by a remote storage provider.
        Thread {
            try {
                val stream = contentResolver.openOutputStream(uri) ?: throw IOException()
                stream.use { it.write(calendar.toByteArray(Charsets.UTF_8)) }
                runOnUiThread { reply.success(true) }
            } catch (_: Exception) {
                runOnUiThread { reply.error("SAVE_FAILED", "日历写入失败，请检查保存位置。", null) }
            }
        }.start()
    }
}
