package com.myprivatebot.mobile.notifications

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.myprivatebot.mobile.MainActivity
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.reminders.ReminderActionReceiver
import com.myprivatebot.mobile.reminders.ReminderAudioController
import com.myprivatebot.mobile.reminders.ReminderOverlayService
import com.myprivatebot.mobile.reminders.ReminderPopupActivity

object YunoAlerts {
    const val CHANNEL_IMPORTANT = "yuno_important_alerts"
    const val CHANNEL_OUTBOX = "yuno_outbox_alerts"
    const val CHANNEL_PUSH_SERVICE = "yuno_push_live"

    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
            val imp = NotificationChannel(
                CHANNEL_IMPORTANT,
                "Assistant Ringkasan & Pengingat",
                NotificationManager.IMPORTANCE_HIGH,
            ).apply {
                description = "Pengingat jadwal & alert penting dari Assistant"
            }
            val out = NotificationChannel(
                CHANNEL_OUTBOX,
                "Assistant Info & Outbox",
                NotificationManager.IMPORTANCE_DEFAULT,
            ).apply {
                description = "Pesan pengingat dan sinkronisasi info dari Assistant"
            }
            val push = NotificationChannel(
                CHANNEL_PUSH_SERVICE,
                "Layanan Push Instan",
                NotificationManager.IMPORTANCE_MIN,
            ).apply {
                description = "Koneksi SSE langsung tanpa Firebase"
            }
            nm.createNotificationChannel(imp)
            nm.createNotificationChannel(out)
            nm.createNotificationChannel(push)
        }
    }

    fun hasPostNotificationPermission(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return true
        return ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
    }

    fun isNotificationListenerEnabled(context: Context): Boolean {
        val cn = ComponentName(context, YunoNotificationListenerService::class.java)
        val flat = Settings.Secure.getString(context.contentResolver, "enabled_notification_listeners") ?: return false
        return flat.split(":").any { ComponentName.unflattenFromString(it) == cn }
    }

    fun dismissNotification(context: Context, notificationId: Int) {
        if (notificationId != 0) {
            NotificationManagerCompat.from(context).cancel(notificationId)
        }
    }

    fun showImportantSummary(context: Context, title: String, summary: String) {
        if (!hasPostNotificationPermission(context) || summary.isBlank()) return
        ensureChannels(context)

        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(MainActivity.EXTRA_ACTION, "chat")
        }
        val pi = PendingIntent.getActivity(
            context,
            2001,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )

        val notif = NotificationCompat.Builder(context, CHANNEL_IMPORTANT)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(summary.lineSequence().firstOrNull().orEmpty())
            .setStyle(NotificationCompat.BigTextStyle().bigText(summary))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setContentIntent(pi)
            .setAutoCancel(true)
            .build()

        NotificationManagerCompat.from(context).notify((System.currentTimeMillis() and 0x7FFF).toInt(), notif)
    }

    fun showReminderNotification(
        context: Context,
        reminderId: Int,
        title: String,
        body: String,
    ) {
        val prefs = PrefsStore(context)
        if (!prefs.markReminderAlertShownIfNew(reminderId, title, body)) {
            return
        }
        val notifId = if (reminderId > 0) {
            30000 + (reminderId % 10000)
        } else {
            35000 + (("${title.trim()}|${body.trim().take(60)}".hashCode() and 0x7FFF) % 10000)
        }
        val popupIntent = ReminderPopupActivity.createIntent(context, reminderId, notifId, title, body)

        // Play custom ringtone if enabled
        ReminderAudioController.playIfEnabled(context, forcePreview = false)

        // Show overlay pop-up first so notification doesn't spawn duplicate fullScreen Activity
        var shownOverlay = false
        if (prefs.reminderPopupEnabled) {
            shownOverlay = runCatching {
                ReminderOverlayService.show(context, reminderId, notifId, title, body)
            }.getOrDefault(false)
        }

        if (hasPostNotificationPermission(context)) {
            ensureChannels(context)
            val fullScreenPi = PendingIntent.getActivity(
                context,
                notifId + 50000,
                popupIntent,
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )

            val builder = NotificationCompat.Builder(context, CHANNEL_IMPORTANT)
                .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
                .setContentTitle(title.ifBlank { "Pengingat" })
                .setContentText(body.lineSequence().firstOrNull().orEmpty().ifBlank { title })
                .setStyle(NotificationCompat.BigTextStyle().bigText(body.ifBlank { title }))
                .setPriority(if (shownOverlay) NotificationCompat.PRIORITY_HIGH else NotificationCompat.PRIORITY_MAX)
                .setCategory(NotificationCompat.CATEGORY_ALARM)
                .setContentIntent(fullScreenPi)
                .setAutoCancel(true)

            if (prefs.reminderPopupEnabled && !shownOverlay) {
                builder.setFullScreenIntent(fullScreenPi, true)
            }

            if (reminderId > 0) {
                val doneIntent = Intent(context, ReminderActionReceiver::class.java).apply {
                    action = ReminderActionReceiver.ACTION_DONE
                    putExtra(ReminderActionReceiver.EXTRA_REMINDER_ID, reminderId)
                    putExtra(ReminderActionReceiver.EXTRA_NOTIF_ID, notifId)
                }
                val donePi = PendingIntent.getBroadcast(
                    context,
                    notifId * 10 + 1,
                    doneIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                )

                val snoozeIntent = Intent(context, ReminderActionReceiver::class.java).apply {
                    action = ReminderActionReceiver.ACTION_SNOOZE
                    putExtra(ReminderActionReceiver.EXTRA_REMINDER_ID, reminderId)
                    putExtra(ReminderActionReceiver.EXTRA_NOTIF_ID, notifId)
                }
                val snoozePi = PendingIntent.getBroadcast(
                    context,
                    notifId * 10 + 2,
                    snoozeIntent,
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
                )

                builder.addAction(0, "Selesai", donePi)
                builder.addAction(0, "Snooze 15m", snoozePi)
            }

            NotificationManagerCompat.from(context).notify(notifId, builder.build())
        }

        if (prefs.reminderPopupEnabled && !shownOverlay) {
            runCatching { context.startActivity(popupIntent) }
        }
    }
}
