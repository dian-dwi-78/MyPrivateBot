package com.myprivatebot.mobile.sync

import android.app.PendingIntent
import android.app.Service
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.glance.appwidget.updateAll
import com.myprivatebot.mobile.MainActivity
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.reminders.ReminderAlarmScheduler
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

class YunoPushService : Service() {
    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private var sseJob: Job? = null

    companion object {
        private const val FG_NOTIF_ID = 7101

        fun syncServiceState(context: Context) {
            val prefs = PrefsStore(context)
            val shouldRun = prefs.ssePushEnabled && prefs.serverUrl.isNotBlank() && prefs.bearerToken.isNotBlank()
            val intent = Intent(context, YunoPushService::class.java)
            if (shouldRun) {
                runCatching {
                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                        context.startForegroundService(intent)
                    } else {
                        context.startService(intent)
                    }
                }
            } else {
                runCatching { context.stopService(intent) }
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        YunoAlerts.ensureChannels(this)
        val openPi = PendingIntent.getActivity(
            this,
            FG_NOTIF_ID,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val brand = LauncherBrandingManager.resolveDisplayBrand(PrefsStore(this))
        val notif = NotificationCompat.Builder(this, YunoAlerts.CHANNEL_PUSH_SERVICE)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("$brand Push Instan Aktif")
            .setContentText("Mendengarkan event real-time via SSE")
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .setContentIntent(openPi)
            .build()

        val fgStarted = runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(FG_NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_REMOTE_MESSAGING)
            } else {
                startForeground(FG_NOTIF_ID, notif)
            }
            true
        }.getOrElse {
            runCatching {
                startForeground(FG_NOTIF_ID, notif)
                true
            }.getOrDefault(false)
        }

        if (!fgStarted) {
            stopSelf()
            return START_NOT_STICKY
        }

        if (sseJob?.isActive != true) {
            sseJob = serviceScope.launch { streamLoop() }
        }
        return START_STICKY
    }

    override fun onTimeout(startId: Int, fgsType: Int) {
        sseJob?.cancel()
        stopSelf()
    }

    private suspend fun streamLoop() {
        val prefs = PrefsStore(applicationContext)
        var reconnectDelayMs = 5_000L
        while (serviceScope.isActive && prefs.ssePushEnabled) {
            val baseUrl = prefs.serverUrl
            val token = prefs.bearerToken
            if (baseUrl.isBlank() || token.isBlank()) {
                delay(15_000L)
                continue
            }
            var conn: HttpURLConnection? = null
            var connectedThisAttempt = false
            try {
                conn = (URL("$baseUrl/v1/mobile/events/stream").openConnection() as HttpURLConnection).apply {
                    requestMethod = "GET"
                    connectTimeout = 10_000
                    readTimeout = 45_000
                    setRequestProperty("Accept", "text/event-stream")
                    setRequestProperty("Authorization", "Bearer $token")
                }
                if (conn.responseCode in 200..299) {
                    connectedThisAttempt = true
                    reconnectDelayMs = 5_000L
                    val reader = BufferedReader(InputStreamReader(conn.inputStream, Charsets.UTF_8))
                    while (serviceScope.isActive && prefs.ssePushEnabled) {
                        val line = reader.readLine() ?: break
                        if (line.startsWith("data:")) {
                            val rawJson = line.removePrefix("data:").trim()
                            handleEventJson(rawJson, baseUrl, token)
                        }
                    }
                } else {
                    delay(reconnectDelayMs)
                    reconnectDelayMs = (reconnectDelayMs * 2).coerceAtMost(60_000L)
                }
            } catch (_: Throwable) {
                delay(if (connectedThisAttempt) 5_000L else reconnectDelayMs)
                if (!connectedThisAttempt) {
                    reconnectDelayMs = (reconnectDelayMs * 2).coerceAtMost(60_000L)
                }
            } finally {
                runCatching { conn?.disconnect() }
            }
        }
    }

    private suspend fun handleEventJson(rawJson: String, baseUrl: String, token: String) {
        val obj = runCatching { JSONObject(rawJson) }.getOrNull() ?: return
        val type = obj.optString("type", "")
        val title = obj.optString("title", "Assistant")
        val body = obj.optString("body", "")
        val rid = obj.optInt("reminder_id", 0)
        val outboxId = obj.optInt("outbox_id", 0)
        val isPopup = obj.optBoolean("popup", false)

        when (type) {
            "reminder", "proactive_popup" -> {
                if (body.isNotBlank() && PrefsStore(applicationContext).markOutboxShownIfNew(outboxId)) {
                    YunoAlerts.showReminderNotification(applicationContext, rid, title, body)
                }
                refreshWidgetState(baseUrl, token)
            }
            "email_urgent", "finance_alert", "outbox", "system_health", "automation" -> {
                if (body.isNotBlank() && (outboxId <= 0 || PrefsStore(applicationContext).markOutboxShownIfNew(outboxId))) {
                    if (isPopup) {
                        YunoAlerts.showReminderNotification(applicationContext, rid, title, body)
                    } else {
                        YunoAlerts.showImportantSummary(applicationContext, title, body)
                    }
                }
                refreshWidgetState(baseUrl, token)
            }
            "clipboard_updated" -> {
                val src = obj.optString("source_device", "")
                val prefs = PrefsStore(applicationContext)
                if (prefs.autoClipboardSync && src != "android") {
                    runCatching {
                        val latest = YunoApiClient.fetchClipboard(baseUrl, token, 1).firstOrNull()
                        if (latest != null && latest.content.isNotBlank() && latest.contentHash != prefs.lastSyncedClipboardHash) {
                            prefs.lastSyncedClipboardHash = latest.contentHash
                            withContext(Dispatchers.Main) {
                                val cm = applicationContext.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                                cm?.setPrimaryClip(ClipData.newPlainText("MyPrivateBot Clipboard", latest.content))
                            }
                        }
                    }
                }
            }
            "state_changed" -> refreshWidgetState(baseUrl, token)
        }
    }

    private suspend fun refreshWidgetState(baseUrl: String, token: String) {
        runCatching {
            val prefs = PrefsStore(applicationContext)
            val st = YunoApiClient.fetchState(baseUrl, token)
            prefs.saveCachedWidgetState(st.toCachedWidgetState())
            ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
            YunoGlanceWidget().updateAll(applicationContext)
        }
    }

    override fun onDestroy() {
        sseJob?.cancel()
        serviceScope.cancel()
        super.onDestroy()
    }
}
