package com.myprivatebot.mobile.notifications

import android.app.Notification
import android.content.pm.PackageManager
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import androidx.glance.appwidget.updateAll
import com.myprivatebot.mobile.data.IngestNotifPayload
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

class YunoNotificationListenerService : NotificationListenerService() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val bufferLock = Any()
    private val buffer = mutableListOf<IngestNotifPayload>()
    private var flushJob: Job? = null

    companion object {
        private val SENSITIVE_REGEX = Regex(
            """\b(?:otp|one[\s-]*time[\s-]*password|kode\s*(?:verifikasi|keamanan|akses|autentikasi|otp)|verification\s*code|auth\s*code|passcode|pin\s*transaksi|cvv|cvc)\b""",
            RegexOption.IGNORE_CASE,
        )

        private val NOISE_REGEX = Regex(
            """^(?:checking for new messages|memeriksa pesan baru|\d+\s+(?:new\s+)?messages?(?:\s+from\s+\d+\s+chats?)?|\d+\s+pesan(?:\s+baru)?(?:\s+dari\s+\d+\s+chat)?|whatsapp web is currently active|sedang mengunduh.*|downloading.*)$""",
            RegexOption.IGNORE_CASE,
        )

        internal fun isSensitiveOtpText(title: String, body: String): Boolean =
            SENSITIVE_REGEX.containsMatchIn(title) || SENSITIVE_REGEX.containsMatchIn(body)

        internal fun isNoiseNotification(title: String, body: String): Boolean {
            val t = title.trim()
            val b = body.trim()
            if (t.isEmpty() && b.isEmpty()) return true
            if (b.isNotEmpty() && NOISE_REGEX.matches(b)) return true
            if (t.isNotEmpty() && b.isEmpty() && NOISE_REGEX.matches(t)) return true
            return false
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        serviceScope.cancel()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        sbn ?: return
        val pkg = sbn.packageName ?: return
        if (pkg == applicationContext.packageName || pkg == "android" || pkg == "com.android.systemui") return

        val notif = sbn.notification ?: return
        val flags = notif.flags
        if ((flags and Notification.FLAG_ONGOING_EVENT) != 0) return
        if ((flags and Notification.FLAG_GROUP_SUMMARY) != 0) return

        val prefs = PrefsStore(applicationContext)
        if (!prefs.notifEnabled || prefs.bearerToken.isBlank() || prefs.serverUrl.isBlank()) return

        if (pkg in prefs.blockedPackages) return
        if (!prefs.notifAllAppsMode && pkg !in prefs.allowedPackages) return

        val extras = notif.extras ?: return
        val title = extras.getCharSequence(Notification.EXTRA_TITLE)?.toString()?.trim().orEmpty()
        val bigText = extras.getCharSequence(Notification.EXTRA_BIG_TEXT)?.toString()?.trim().orEmpty()
        val body = bigText.ifBlank { extras.getCharSequence(Notification.EXTRA_TEXT)?.toString()?.trim().orEmpty() }
        if (isNoiseNotification(title, body)) return

        if (prefs.blockOtpSensitive && isSensitiveOtpText(title, body)) {
            return
        }

        val appLabel = resolveAppLabel(pkg)
        val item = IngestNotifPayload(
            packageName = pkg,
            appLabel = appLabel,
            title = title,
            body = body,
            postedAtMs = sbn.postTime,
        )

        var shouldFlushNow = false
        synchronized(bufferLock) {
            buffer.add(item)
            if (buffer.size >= 5) {
                shouldFlushNow = true
            }
        }

        if (shouldFlushNow) {
            flushJob?.cancel()
            serviceScope.launch { flushBatch() }
        } else {
            flushJob?.cancel()
            flushJob = serviceScope.launch {
                delay(10_000L)
                flushBatch()
            }
        }
    }

    private fun resolveAppLabel(pkg: String): String {
        return try {
            val info = packageManager.getApplicationInfo(pkg, PackageManager.ApplicationInfoFlags.of(0))
            packageManager.getApplicationLabel(info).toString().ifBlank { pkg }
        } catch (_: Throwable) {
            try {
                @Suppress("DEPRECATION")
                val info = packageManager.getApplicationInfo(pkg, 0)
                packageManager.getApplicationLabel(info).toString().ifBlank { pkg }
            } catch (_: Throwable) {
                pkg
            }
        }
    }

    private suspend fun flushBatch() {
        val currentBatch: List<IngestNotifPayload>
        synchronized(bufferLock) {
            if (buffer.isEmpty()) return
            currentBatch = buffer.toList()
            buffer.clear()
        }

        val prefs = PrefsStore(applicationContext)
        val token = prefs.bearerToken
        val url = prefs.serverUrl
        if (token.isBlank() || url.isBlank()) {
            prefs.enqueuePendingNotifications(currentBatch)
            return
        }

        val retryItems = prefs.popAllPendingNotifications()
        val combined = (retryItems + currentBatch).takeLast(30)

        try {
            YunoApiClient.ingestNotifications(url, token, combined)
            val latestState = YunoApiClient.fetchState(url, token)
            prefs.saveCachedWidgetState(latestState.toCachedWidgetState())
            YunoGlanceWidget().updateAll(applicationContext)
        } catch (_: Throwable) {
            // Re-queue failed batch so notifications sync cleanly when Tailscale reconnects
            prefs.enqueuePendingNotifications(combined)
        }
    }
}
