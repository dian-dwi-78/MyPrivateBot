package com.myprivatebot.mobile.reminders

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.glance.appwidget.updateAll
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

class ReminderActionReceiver : BroadcastReceiver() {
    companion object {
        const val ACTION_ALARM_FIRE = "com.myprivatebot.mobile.ACTION_ALARM_FIRE"
        const val ACTION_DONE = "com.myprivatebot.mobile.ACTION_REMINDER_DONE"
        const val ACTION_SNOOZE = "com.myprivatebot.mobile.ACTION_REMINDER_SNOOZE"

        const val EXTRA_REMINDER_ID = "reminder_id"
        const val EXTRA_NOTIF_ID = "notif_id"
        const val EXTRA_TITLE = "title"
        const val EXTRA_BODY = "body"
    }

    override fun onReceive(context: Context, intent: Intent?) {
        val action = intent?.action ?: return
        if (action == Intent.ACTION_BOOT_COMPLETED) {
            ReminderAlarmScheduler.restoreFromCache(context)
            return
        }

        val reminderId = intent.getIntExtra(EXTRA_REMINDER_ID, 0)
        val notifId = intent.getIntExtra(EXTRA_NOTIF_ID, 0)
        val prefs = PrefsStore(context)
        val brand = LauncherBrandingManager.resolveDisplayBrand(prefs)

        if (action == ACTION_ALARM_FIRE) {
            val title = intent.getStringExtra(EXTRA_TITLE)?.ifBlank { brand } ?: brand
            val body = intent.getStringExtra(EXTRA_BODY).orEmpty()
            if (body.isNotBlank()) {
                YunoAlerts.showReminderNotification(context, reminderId, "$brand • $title", body)
            }
            val pending = goAsync()
            CoroutineScope(Dispatchers.IO).launch {
                try {
                    val u = prefs.serverUrl
                    val t = prefs.bearerToken
                    if (u.isNotBlank() && t.isNotBlank()) {
                        runCatching { YunoApiClient.pollOutbox(u, t) }
                        val st = YunoApiClient.fetchState(u, t)
                        prefs.saveCachedWidgetState(st.toCachedWidgetState())
                        ReminderAlarmScheduler.syncAlarms(context, st.upcomingSchedules)
                        YunoGlanceWidget().updateAll(context)
                    }
                } catch (_: Throwable) {
                } finally {
                    pending.finish()
                }
            }
            return
        }

        if (reminderId <= 0) return
        ReminderAudioController.stop()
        if (notifId != 0) {
            YunoAlerts.dismissNotification(context, notifId)
        }

        val pending = goAsync()
        CoroutineScope(Dispatchers.IO).launch {
            try {
                val u = prefs.serverUrl
                val t = prefs.bearerToken
                if (u.isNotBlank() && t.isNotBlank()) {
                    when (action) {
                        ACTION_DONE -> YunoApiClient.markAgendaDone(u, t, reminderId)
                        ACTION_SNOOZE -> YunoApiClient.snoozeAgenda(u, t, reminderId, "15m")
                    }
                    val st = YunoApiClient.fetchState(u, t)
                    prefs.saveCachedWidgetState(st.toCachedWidgetState())
                    ReminderAlarmScheduler.syncAlarms(context, st.upcomingSchedules)
                    YunoGlanceWidget().updateAll(context)
                }
            } catch (_: Throwable) {
            } finally {
                pending.finish()
            }
        }
    }
}
