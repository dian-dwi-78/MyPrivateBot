package com.myprivatebot.mobile.reminders

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import com.myprivatebot.mobile.MainActivity
import com.myprivatebot.mobile.data.AgendaScheduleItem
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone

object ReminderAlarmScheduler {
    private const val PREF_NAME = "yuno_alarms_cache"
    private const val KEY_LIST = "scheduled_items_json"

    private fun parseUtcMillis(utcStr: String): Long? {
        val clean = utcStr.trim().take(19)
        if (clean.length < 16) return null
        val patterns = listOf("yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd HH:mm")
        for (pat in patterns) {
            try {
                val sdf = SimpleDateFormat(pat, Locale.US).apply {
                    timeZone = TimeZone.getTimeZone("UTC")
                }
                val dt = sdf.parse(clean)
                if (dt != null) return dt.time
            } catch (_: Exception) {
            }
        }
        return null
    }

    fun syncAlarms(context: Context, schedules: List<AgendaScheduleItem>) {
        val prefs = context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
        val oldIds = runCatching {
            val arr = JSONArray(prefs.getString(KEY_LIST, "[]") ?: "[]")
            buildList { for (i in 0 until arr.length()) add(arr.getJSONObject(i).optInt("id", 0)) }
        }.getOrDefault(emptyList())

        val am = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager ?: return
        oldIds.forEach { cancelAlarm(context, am, it) }

        val now = System.currentTimeMillis()
        val arr = JSONArray()
        schedules.filter { it.id > 0 && it.status == "active" }.take(25).forEach { item ->
            val fireMs = parseUtcMillis(item.nextFireAt) ?: return@forEach
            if (fireMs > now + 3_000L) {
                scheduleSingle(context, am, item.id, item.message, fireMs)
                arr.put(
                    JSONObject()
                        .put("id", item.id)
                        .put("message", item.message)
                        .put("fireMs", fireMs)
                )
            }
        }
        prefs.edit().putString(KEY_LIST, arr.toString()).apply()
    }

    fun isAlarmCachedActive(context: Context, reminderId: Int): Boolean {
        if (reminderId <= 0) return false
        val prefs = context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(prefs.getString(KEY_LIST, "[]") ?: "[]") }.getOrDefault(JSONArray())
        for (i in 0 until arr.length()) {
            if (arr.getJSONObject(i).optInt("id", 0) == reminderId) return true
        }
        return false
    }

    fun cancelCachedAlarm(context: Context, reminderId: Int) {
        if (reminderId <= 0) return
        val am = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager
        if (am != null) cancelAlarm(context, am, reminderId)
        val prefs = context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
        val arr = runCatching { JSONArray(prefs.getString(KEY_LIST, "[]") ?: "[]") }.getOrDefault(JSONArray())
        val updated = JSONArray()
        for (i in 0 until arr.length()) {
            val obj = arr.getJSONObject(i)
            if (obj.optInt("id", 0) != reminderId) updated.put(obj)
        }
        prefs.edit().putString(KEY_LIST, updated.toString()).commit()
    }

    fun restoreFromCache(context: Context) {
        val prefs = context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
        val am = context.getSystemService(Context.ALARM_SERVICE) as? AlarmManager ?: return
        val now = System.currentTimeMillis()
        val arr = runCatching { JSONArray(prefs.getString(KEY_LIST, "[]") ?: "[]") }.getOrDefault(JSONArray())
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            val id = o.optInt("id", 0)
            val msg = o.optString("message", "")
            val fireMs = o.optLong("fireMs", 0L)
            if (id > 0 && msg.isNotBlank() && fireMs > now + 3_000L) {
                scheduleSingle(context, am, id, msg, fireMs)
            }
        }
    }

    private fun scheduleSingle(context: Context, am: AlarmManager, reminderId: Int, message: String, fireMs: Long) {
        val intent = Intent(context, ReminderActionReceiver::class.java).apply {
            action = ReminderActionReceiver.ACTION_ALARM_FIRE
            putExtra(ReminderActionReceiver.EXTRA_REMINDER_ID, reminderId)
            putExtra(ReminderActionReceiver.EXTRA_TITLE, "Pengingat Jadwal")
            putExtra(ReminderActionReceiver.EXTRA_BODY, message)
        }
        val pi = PendingIntent.getBroadcast(
            context,
            40000 + (reminderId % 10000),
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val showIntent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(MainActivity.EXTRA_ACTION, "agenda")
        }
        val showPi = PendingIntent.getActivity(
            context,
            45000 + (reminderId % 10000),
            showIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        try {
            // setAlarmClock fires at exact second even in Doze and works when app is closed
            am.setAlarmClock(AlarmManager.AlarmClockInfo(fireMs, showPi), pi)
        } catch (_: Throwable) {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && am.canScheduleExactAlarms()) {
                    am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, fireMs, pi)
                } else {
                    am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, fireMs, pi)
                }
            } catch (_: SecurityException) {
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, fireMs, pi)
            }
        }
    }

    private fun cancelAlarm(context: Context, am: AlarmManager, reminderId: Int) {
        if (reminderId <= 0) return
        val intent = Intent(context, ReminderActionReceiver::class.java).apply {
            action = ReminderActionReceiver.ACTION_ALARM_FIRE
        }
        val pi = PendingIntent.getBroadcast(
            context,
            40000 + (reminderId % 10000),
            intent,
            PendingIntent.FLAG_NO_CREATE or PendingIntent.FLAG_IMMUTABLE,
        )
        if (pi != null) {
            am.cancel(pi)
            pi.cancel()
        }
    }
}
