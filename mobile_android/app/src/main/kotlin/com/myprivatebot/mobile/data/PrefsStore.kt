package com.myprivatebot.mobile.data

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

data class TodoItem(
    val todoId: Int,
    val title: String,
    val priority: String = "MEDIUM",
    val project: String = "General",
    val done: Boolean = false,
)

data class CachedWidgetState(
    val sleepActive: Boolean = false,
    val busyActive: Boolean = false,
    val replyMode: String = "auto",
    val activePersonaSlug: String = "assistant",
    val activePersonaName: String = "MyPrivateBot",
    val pendingApprovalsCount: Int = 0,
    val firstApprovalId: String = "",
    val firstApprovalHash: String = "",
    val firstApprovalRisk: String = "R2",
    val firstApprovalSummary: String = "",
    val importantNotifCount: Int = 0,
    val latestNotifSummary: String = "",
    val todosActiveCount: Int = 0,
    val todosTop: List<TodoItem> = emptyList(),
    val upcomingScheduleId: Int = 0,
    val upcomingScheduleSummary: String = "",
    val upcomingScheduleAt: String = "",
)

data class LocalChatMsg(
    val role: String,
    val text: String,
    val id: Long = 0L,
    val hasFullPayload: Boolean = false,
    val fullChars: Int = 0,
)

class PrefsStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences("yuno_mobile_prefs", Context.MODE_PRIVATE)
    private val queueLock = Any()

    companion object {
        val DEFAULT_ALLOWED_PACKAGES = setOf(
            "com.whatsapp",
            "com.whatsapp.w4b",
            "org.telegram.messenger",
            "org.telegram.plus",
            "com.discord",
            "com.google.android.gm",
            "com.google.android.calendar",
            "com.google.android.apps.messaging",
            "com.android.mms",
            "com.slack",
            "com.microsoft.teams",
        )
    }

    var serverUrl: String
        get() = prefs.getString("server_url", "http://127.0.0.1:8000").orEmpty().trim().trimEnd('/')
        set(value) = prefs.edit().putString("server_url", value.trim().trimEnd('/')).apply()

    var bearerToken: String
        get() = prefs.getString("bearer_token", "").orEmpty().trim()
        set(value) = prefs.edit().putString("bearer_token", value.trim()).apply()

    val deviceId: String
        get() {
            val existing = prefs.getString("device_id", null)
            if (!existing.isNullOrBlank()) return existing
            val created = "android_${UUID.randomUUID().toString().take(8)}"
            prefs.edit().putString("device_id", created).apply()
            return created
        }

    var notifEnabled: Boolean
        get() = prefs.getBoolean("notif_enabled", true)
        set(value) = prefs.edit().putBoolean("notif_enabled", value).apply()

    var notifAllAppsMode: Boolean
        get() = prefs.getBoolean("notif_all_apps_mode", false)
        set(value) = prefs.edit().putBoolean("notif_all_apps_mode", value).apply()

    var blockOtpSensitive: Boolean
        get() = prefs.getBoolean("block_otp_sensitive", true)
        set(value) = prefs.edit().putBoolean("block_otp_sensitive", value).apply()

    var finBlurActive: Boolean
        get() = prefs.getBoolean("fin_blur_active", true)
        set(value) = prefs.edit().putBoolean("fin_blur_active", value).apply()

    var voiceTtsAutoSpeak: Boolean
        get() = prefs.getBoolean("voice_tts_auto_speak", false)
        set(value) = prefs.edit().putBoolean("voice_tts_auto_speak", value).apply()

    var launcherPreset: String
        get() = prefs.getString("launcher_preset", "mpb").orEmpty().ifBlank { "mpb" }
        set(value) = prefs.edit().putString("launcher_preset", value).apply()

    var customBrandName: String
        get() = prefs.getString("custom_brand_name", "").orEmpty()
        set(value) = prefs.edit().putString("custom_brand_name", value.trim()).apply()

    var customAvatarPath: String
        get() = prefs.getString("custom_avatar_path", "").orEmpty()
        set(value) = prefs.edit().putString("custom_avatar_path", value.trim()).apply()

    var ssePushEnabled: Boolean
        get() = prefs.getBoolean("sse_push_enabled", true)
        set(value) = prefs.edit().putBoolean("sse_push_enabled", value).apply()

    var customWallpaperPath: String
        get() = prefs.getString("custom_wallpaper_path", "").orEmpty()
        set(value) = prefs.edit().putString("custom_wallpaper_path", value.trim()).apply()

    var wallpaperBlurDp: Float
        get() = prefs.getFloat("wallpaper_blur_dp", 10f)
        set(value) = prefs.edit().putFloat("wallpaper_blur_dp", value.coerceIn(0f, 28f)).apply()

    var wallpaperDimAlpha: Float
        get() = prefs.getFloat("wallpaper_dim_alpha", 0.62f)
        set(value) = prefs.edit().putFloat("wallpaper_dim_alpha", value.coerceIn(0.15f, 0.90f)).apply()

    var reminderRingtoneEnabled: Boolean
        get() = prefs.getBoolean("reminder_ringtone_enabled", true)
        set(value) = prefs.edit().putBoolean("reminder_ringtone_enabled", value).apply()

    var reminderRingtoneUri: String
        get() = prefs.getString("reminder_ringtone_uri", "").orEmpty()
        set(value) = prefs.edit().putString("reminder_ringtone_uri", value.trim()).apply()

    var reminderRingtoneTitle: String
        get() = prefs.getString("reminder_ringtone_title", "Nada Alarm Default").orEmpty().ifBlank { "Nada Alarm Default" }
        set(value) = prefs.edit().putString("reminder_ringtone_title", value.trim()).apply()

    var reminderPopupEnabled: Boolean
        get() = prefs.getBoolean("reminder_popup_enabled", true)
        set(value) = prefs.edit().putBoolean("reminder_popup_enabled", value).apply()

    var autoClipboardSync: Boolean
        get() = prefs.getBoolean("auto_clipboard_sync", true)
        set(value) = prefs.edit().putBoolean("auto_clipboard_sync", value).apply()

    var lastSyncedClipboardHash: String
        get() = prefs.getString("last_synced_clipboard_hash", "").orEmpty()
        set(value) = prefs.edit().putString("last_synced_clipboard_hash", value.trim()).apply()

    var markdownEnabled: Boolean
        get() = prefs.getBoolean("markdown_enabled", true)
        set(value) = prefs.edit().putBoolean("markdown_enabled", value).apply()

    var themeMode: String
        get() = prefs.getString("theme_mode", "light").orEmpty().ifBlank { "light" }
        set(value) = prefs.edit().putString("theme_mode", value.lowercase()).apply()

    var onboardingCompleted: Boolean
        get() = prefs.getBoolean("onboarding_completed", bearerToken.isNotBlank())
        set(value) = prefs.edit().putBoolean("onboarding_completed", value).apply()

    var allowedPackages: Set<String>
        get() = prefs.getStringSet("allowed_packages", DEFAULT_ALLOWED_PACKAGES)?.toSet() ?: DEFAULT_ALLOWED_PACKAGES
        set(value) = prefs.edit().putStringSet("allowed_packages", value.toSet()).apply()

    var blockedPackages: Set<String>
        get() = prefs.getStringSet("blocked_packages", emptySet())?.toSet() ?: emptySet()
        set(value) = prefs.edit().putStringSet("blocked_packages", value.toSet()).apply()

    fun markOutboxShownIfNew(outboxId: Int): Boolean {
        if (outboxId <= 0) return true
        synchronized(queueLock) {
            val raw = prefs.getString("seen_outbox_ids_json", null)
            val ids = mutableListOf<Int>()
            if (!raw.isNullOrBlank()) {
                runCatching {
                    val arr = JSONArray(raw)
                    for (i in 0 until arr.length()) ids.add(arr.optInt(i, 0))
                }
            }
            if (ids.contains(outboxId)) return false
            ids.add(outboxId)
            val trimmed = ids.takeLast(60)
            val outArr = JSONArray()
            trimmed.forEach { outArr.put(it) }
            prefs.edit().putString("seen_outbox_ids_json", outArr.toString()).commit()
            return true
        }
    }

    fun markReminderAlertShownIfNew(
        reminderId: Int,
        title: String,
        body: String,
        windowMs: Long = 90_000L,
    ): Boolean {
        val normTitle = title.trim().lowercase().take(60)
        val normBody = body.trim().lowercase().take(120)
        val fp = if (reminderId > 0) "rem:$reminderId:$normTitle" else "txt:$normTitle:$normBody"
        val now = System.currentTimeMillis()
        synchronized(queueLock) {
            val raw = prefs.getString("recent_alert_fps_json", null)
            val entries = mutableListOf<Pair<String, Long>>()
            if (!raw.isNullOrBlank()) {
                runCatching {
                    val arr = JSONArray(raw)
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        val k = obj.optString("fp", "")
                        val ts = obj.optLong("ts", 0L)
                        if (k.isNotBlank() && (now - ts) < windowMs) {
                            entries.add(k to ts)
                        }
                    }
                }
            }
            if (entries.any { it.first == fp }) return false
            entries.add(fp to now)
            val outArr = JSONArray()
            entries.takeLast(30).forEach { (k, ts) ->
                outArr.put(JSONObject().put("fp", k).put("ts", ts))
            }
            prefs.edit().putString("recent_alert_fps_json", outArr.toString()).commit()
            return true
        }
    }

    fun enqueuePendingNotifications(items: List<IngestNotifPayload>) {
        if (items.isEmpty()) return
        synchronized(queueLock) {
            val current = readPendingQueueUnsafe().toMutableList()
            current.addAll(items)
            val trimmed = current.takeLast(80)
            writePendingQueueUnsafe(trimmed)
        }
    }

    fun popAllPendingNotifications(): List<IngestNotifPayload> {
        synchronized(queueLock) {
            val items = readPendingQueueUnsafe()
            if (items.isNotEmpty()) {
                prefs.edit().remove("pending_notif_queue_json").apply()
            }
            return items
        }
    }

    private fun readPendingQueueUnsafe(): List<IngestNotifPayload> {
        val raw = prefs.getString("pending_notif_queue_json", null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    add(
                        IngestNotifPayload(
                            packageName = o.optString("packageName", ""),
                            appLabel = o.optString("appLabel", ""),
                            title = o.optString("title", ""),
                            body = o.optString("body", ""),
                            postedAtMs = o.optLong("postedAtMs", 0L),
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    private fun writePendingQueueUnsafe(items: List<IngestNotifPayload>) {
        val arr = JSONArray()
        items.forEach {
            arr.put(
                JSONObject()
                    .put("packageName", it.packageName)
                    .put("appLabel", it.appLabel)
                    .put("title", it.title)
                    .put("body", it.body)
                    .put("postedAtMs", it.postedAtMs)
            )
        }
        prefs.edit().putString("pending_notif_queue_json", arr.toString()).apply()
    }

    fun saveCachedWidgetState(state: CachedWidgetState) {
        val todosArr = JSONArray()
        state.todosTop.forEach { t ->
            todosArr.put(
                JSONObject()
                    .put("todoId", t.todoId)
                    .put("title", t.title)
                    .put("priority", t.priority)
                    .put("project", t.project)
                    .put("done", t.done)
            )
        }
        val obj = JSONObject()
            .put("sleepActive", state.sleepActive)
            .put("busyActive", state.busyActive)
            .put("replyMode", state.replyMode)
            .put("activePersonaSlug", state.activePersonaSlug)
            .put("activePersonaName", state.activePersonaName)
            .put("pendingApprovalsCount", state.pendingApprovalsCount)
            .put("firstApprovalId", state.firstApprovalId)
            .put("firstApprovalHash", state.firstApprovalHash)
            .put("firstApprovalRisk", state.firstApprovalRisk)
            .put("firstApprovalSummary", state.firstApprovalSummary)
            .put("importantNotifCount", state.importantNotifCount)
            .put("latestNotifSummary", state.latestNotifSummary)
            .put("todosActiveCount", state.todosActiveCount)
            .put("todosTop", todosArr)
            .put("upcomingScheduleId", state.upcomingScheduleId)
            .put("upcomingScheduleSummary", state.upcomingScheduleSummary)
            .put("upcomingScheduleAt", state.upcomingScheduleAt)
        prefs.edit().putString("cached_widget_state", obj.toString()).apply()
    }

    fun getCachedWidgetState(): CachedWidgetState {
        val raw = prefs.getString("cached_widget_state", null) ?: return CachedWidgetState()
        return try {
            val o = JSONObject(raw)
            val todosArr = o.optJSONArray("todosTop") ?: JSONArray()
            val todos = buildList {
                for (i in 0 until todosArr.length()) {
                    val t = todosArr.getJSONObject(i)
                    add(
                        TodoItem(
                            todoId = t.optInt("todoId", 0),
                            title = t.optString("title", ""),
                            priority = t.optString("priority", "MEDIUM"),
                            project = t.optString("project", "General"),
                            done = t.optBoolean("done", false),
                        )
                    )
                }
            }
            CachedWidgetState(
                sleepActive = o.optBoolean("sleepActive", false),
                busyActive = o.optBoolean("busyActive", false),
                replyMode = o.optString("replyMode", "auto"),
                activePersonaSlug = o.optString("activePersonaSlug", "assistant"),
                activePersonaName = o.optString("activePersonaName", "MyPrivateBot"),
                pendingApprovalsCount = o.optInt("pendingApprovalsCount", 0),
                firstApprovalId = o.optString("firstApprovalId", ""),
                firstApprovalHash = o.optString("firstApprovalHash", ""),
                firstApprovalRisk = o.optString("firstApprovalRisk", "R2"),
                firstApprovalSummary = o.optString("firstApprovalSummary", ""),
                importantNotifCount = o.optInt("importantNotifCount", 0),
                latestNotifSummary = o.optString("latestNotifSummary", ""),
                todosActiveCount = o.optInt("todosActiveCount", todos.size),
                todosTop = todos,
                upcomingScheduleId = o.optInt("upcomingScheduleId", 0),
                upcomingScheduleSummary = o.optString("upcomingScheduleSummary", ""),
                upcomingScheduleAt = o.optString("upcomingScheduleAt", ""),
            )
        } catch (_: Exception) {
            CachedWidgetState()
        }
    }

    fun getChatClearBeforeId(personaSlug: String): Long {
        val slug = personaSlug.trim().lowercase().ifBlank { "default" }
        return prefs.getLong("chat_clear_before_$slug", 0L)
    }

    fun setChatClearBeforeId(personaSlug: String, msgId: Long) {
        val slug = personaSlug.trim().lowercase().ifBlank { "default" }
        val cur = getChatClearBeforeId(slug)
        if (msgId > cur) {
            prefs.edit().putLong("chat_clear_before_$slug", msgId).apply()
        }
    }

    fun loadChatHistory(): List<LocalChatMsg> {
        val raw = prefs.getString("chat_history_json", null) ?: return emptyList()
        return try {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    add(
                        LocalChatMsg(
                            role = o.optString("role", "model"),
                            text = o.optString("text", ""),
                            id = o.optLong("id", 0L),
                            hasFullPayload = o.optBoolean("has_full_payload", false),
                            fullChars = o.optInt("full_chars", 0),
                        )
                    )
                }
            }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun saveChatHistory(messages: List<LocalChatMsg>) {
        val trimmed = messages.takeLast(50)
        val arr = JSONArray()
        trimmed.forEach {
            arr.put(
                JSONObject()
                    .put("role", it.role)
                    .put("text", it.text)
                    .put("id", it.id)
                    .put("has_full_payload", it.hasFullPayload)
                    .put("full_chars", it.fullChars)
            )
        }
        prefs.edit().putString("chat_history_json", arr.toString()).apply()
    }
}
