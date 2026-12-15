package com.myprivatebot.mobile.sync

import android.content.Context
import androidx.glance.appwidget.updateAll
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.reminders.ReminderAlarmScheduler
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import java.util.concurrent.TimeUnit

class YunoSyncWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        val prefs = PrefsStore(applicationContext)
        val url = prefs.serverUrl
        val token = prefs.bearerToken
        if (url.isBlank() || token.isBlank()) {
            return Result.success()
        }

        // 1. Flush any offline queued phone notifications
        val queued = prefs.popAllPendingNotifications()
        if (queued.isNotEmpty()) {
            try {
                YunoApiClient.ingestNotifications(url, token, queued.take(30))
            } catch (_: Throwable) {
                prefs.enqueuePendingNotifications(queued)
                return Result.retry()
            }
        }

        // 2. Poll server reminders / email alerts / proactive outbox for Android
        val brand = LauncherBrandingManager.resolveDisplayBrand(prefs)
        try {
            val outboxItems = YunoApiClient.pollOutbox(url, token)
            outboxItems.forEach { item ->
                if (!prefs.markOutboxShownIfNew(item.id)) return@forEach
                if (item.popup) {
                    YunoAlerts.showReminderNotification(
                        applicationContext,
                        item.reminderId ?: 0,
                        item.title.ifBlank { brand },
                        item.content,
                    )
                } else {
                    YunoAlerts.showImportantSummary(applicationContext, brand, item.content)
                }
            }
        } catch (_: Throwable) {
            // Non-fatal
        }

        // 3. Refresh widget cache & exact local reminder alarms
        return try {
            val st = YunoApiClient.fetchState(url, token)
            prefs.saveCachedWidgetState(st.toCachedWidgetState())
            ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
            YunoGlanceWidget().updateAll(applicationContext)
            Result.success()
        } catch (_: Throwable) {
            Result.retry()
        }
    }
}

object YunoSyncScheduler {
    private const val WORK_NAME = "yuno_periodic_sync"

    fun ensureScheduled(context: Context) {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(NetworkType.CONNECTED)
            .build()
        val req = PeriodicWorkRequestBuilder<YunoSyncWorker>(15, TimeUnit.MINUTES)
            .setConstraints(constraints)
            .build()
        WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
            WORK_NAME,
            ExistingPeriodicWorkPolicy.KEEP,
            req,
        )
    }
}
