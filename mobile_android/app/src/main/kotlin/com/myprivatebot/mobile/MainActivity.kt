package com.myprivatebot.mobile

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.sync.YunoSyncScheduler
import com.myprivatebot.mobile.ui.YunoMobileApp
import com.myprivatebot.mobile.ui.theme.YunoMobileTheme

data class SharedIncomingPayload(
    val text: String = "",
    val imageB64: String? = null,
    val imageMime: String = "image/jpeg",
    val seq: Long = 0L,
)

class MainActivity : ComponentActivity() {
    companion object {
        const val EXTRA_ACTION = "yuno_action"
    }

    private var widgetActionState by mutableStateOf<String?>(null)
    private var sharedPayloadState by mutableStateOf<SharedIncomingPayload?>(null)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        YunoAlerts.ensureChannels(this)
        YunoSyncScheduler.ensureScheduled(this)
        handleIncomingIntent(intent)

        enableEdgeToEdge()
        setContent {
            var themeMode by remember { mutableStateOf(PrefsStore(this).themeMode) }
            val darkTheme = when (themeMode) {
                "light" -> false
                "system" -> isSystemInDarkTheme()
                else -> true
            }
            YunoMobileTheme(darkTheme = darkTheme) {
                YunoMobileApp(
                    initialAction = widgetActionState,
                    sharedPayload = sharedPayloadState,
                    onConsumeShared = { sharedPayloadState = null },
                    themeMode = themeMode,
                    onThemeModeChanged = { themeMode = it },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(intent: Intent?) {
        intent ?: return
        val act = intent.getStringExtra(EXTRA_ACTION)
        if (!act.isNullOrBlank()) {
            widgetActionState = act
        }
        if (intent.action == Intent.ACTION_SEND) {
            val sharedTxt = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
            val streamUri: Uri? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                intent.getParcelableExtra(Intent.EXTRA_STREAM)
            }
            var imgB64: String? = null
            var imgMime = "image/jpeg"
            if (streamUri != null) {
                try {
                    contentResolver.getType(streamUri)?.let { imgMime = it }
                    val bytes = contentResolver.openInputStream(streamUri)?.use { it.readBytes() }
                    if (bytes != null && bytes.isNotEmpty() && bytes.size <= 6 * 1024 * 1024) {
                        imgB64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
                    }
                } catch (_: Throwable) {
                }
            }
            if (sharedTxt.isNotBlank() || !imgB64.isNullOrBlank()) {
                widgetActionState = "chat"
                sharedPayloadState = SharedIncomingPayload(
                    text = sharedTxt,
                    imageB64 = imgB64,
                    imageMime = imgMime,
                    seq = System.currentTimeMillis(),
                )
            }
        }
    }
}
