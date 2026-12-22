package com.myprivatebot.mobile.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.security.MessageDigest

data class PersonaOption(
    val slug: String,
    val displayName: String,
    val isActive: Boolean,
)

data class ApprovalItem(
    val approvalId: String,
    val toolName: String,
    val riskLevel: String,
    val codeSummary: String,
    val payloadHash: String,
    val argsJson: String,
    val status: String,
)

data class NotifItem(
    val notifId: Long,
    val packageName: String,
    val appLabel: String,
    val title: String,
    val body: String,
    val priority: String,
    val isImportant: Boolean,
    val summary: String,
    val category: String,
    val surfacedToUser: Boolean,
)

data class MobileStateResponse(
    val sleepActive: Boolean,
    val busyActive: Boolean,
    val replyMode: String,
    val activePersonaSlug: String,
    val activePersonaName: String,
    val personas: List<PersonaOption>,
    val pendingApprovalsCount: Int,
    val pendingApprovals: List<ApprovalItem>,
    val importantNotifCount: Int,
    val importantNotifs: List<NotifItem>,
    val todosActiveCount: Int,
    val todosTop: List<TodoItem>,
    val upcomingSchedules: List<AgendaScheduleItem>,
    val cpuPercent: Double,
    val ramPercent: Double,
)

data class IngestNotifPayload(
    val packageName: String,
    val appLabel: String,
    val title: String,
    val body: String,
    val postedAtMs: Long,
)

data class IngestResult(
    val ingestedCount: Int,
    val importantAlerts: List<NotifItem>,
    val batchSummary: String,
)

data class MediaOptionItem(
    val id: String,
    val label: String,
    val kind: String,
    val ext: String,
    val estSizeLabel: String,
)

data class MediaDownloadResult(
    val filename: String,
    val label: String,
    val sizeLabel: String,
    val downloadPath: String,
    val downloadUrl: String,
)

data class MediaCardData(
    val mediaId: String,
    val title: String,
    val uploader: String,
    val durationLabel: String,
    val source: String,
    val maxSizeMb: Int,
    val options: List<MediaOptionItem>,
    val downloadResult: MediaDownloadResult? = null,
)

data class ChatReply(
    val reply: String,
    val ttsText: String,
    val mode: String,
    val personaName: String,
    val hasApprovals: Boolean,
    val mediaCard: MediaCardData? = null,
)

data class MobileHistoryPage(
    val messages: List<LocalChatMsg>,
    val hasOlder: Boolean,
    val oldestMsgId: Long,
    val latestMsgId: Long,
)

data class OutboxMessageItem(
    val id: Int,
    val content: String,
    val popup: Boolean,
    val title: String,
    val kind: String,
    val reminderId: Int?,
    val ruleId: Int?,
)

data class ProactiveRuleItem(
    val ruleId: Int,
    val slug: String,
    val name: String,
    val popupTitle: String = "",
    val triggerType: String,
    val timeHhmm: String?,
    val weekdays: List<Int>,
    val idleHours: Double?,
    val contextPrompt: String,
    val includeBriefingCard: Boolean,
    val enabled: Boolean,
    val isBuiltin: Boolean,
    val lastFiredAt: String?,
)

data class ProactiveTestResult(
    val title: String,
    val message: String,
    val outboxId: Int,
)

data class ProactiveSettingsData(
    val quietEnabled: Boolean = false,
    val quietStart: String = "23:00",
    val quietEnd: String = "06:00",
    val respectSleepMode: Boolean = true,
)

data class FinAccountItem(
    val accountId: Int,
    val name: String,
    val type: String,
    val balanceFormatted: String,
    val isDefault: Boolean,
)

data class FinCategoryItem(
    val categoryId: Int,
    val name: String,
    val kind: String,
)

data class FinTxnItem(
    val txnId: Int,
    val kind: String,
    val amountFormatted: String,
    val accountName: String,
    val categoryName: String,
    val note: String,
    val ts: String,
)

data class FinanceSummaryData(
    val totalBalanceFormatted: String,
    val period: String,
    val incomeFormatted: String,
    val expenseFormatted: String,
    val netFormatted: String,
    val accounts: List<FinAccountItem>,
    val categories: List<FinCategoryItem>,
    val recentTransactions: List<FinTxnItem>,
)

data class AgendaScheduleItem(
    val id: Int,
    val message: String,
    val status: String,
    val freq: String,
    val nextFireAt: String,
    val kind: String = "reminder",
    val summary: String = "",
    val startTime: String = "",
    val anchorDate: String = "",
    val byWeekday: List<Int> = emptyList(),
    val nagIntervalMin: Int = 10,
    val nagMax: Int = 6,
)

data class AgendaData(
    val agendaText: String,
    val schedules: List<AgendaScheduleItem>,
)

data class PushConfigData(
    val ntfyUrl: String = "",
    val hasToken: Boolean = false,
    val ntfyEnabled: Boolean = false,
)

data class ClipboardSyncItem(
    val itemId: Int,
    val content: String,
    val contentHash: String,
    val sourceDevice: String,
    val contentKind: String,
    val createdAt: String,
)

data class ClipboardSyncResponse(
    val enabled: Boolean,
    val limit: Int,
    val items: List<ClipboardSyncItem>,
)

data class AutomationRuleItem(
    val ruleId: Int,
    val name: String,
    val eventType: String,
    val conditionSummary: String,
    val actionMode: String,
    val deliveryTargets: List<String>,
    val cooldownMin: Int,
    val enabled: Boolean,
    val lastTriggeredAt: String = "",
    val createdAt: String = "",
)

data class AutomationsResponse(
    val enabled: Boolean,
    val rules: List<AutomationRuleItem>,
)

data class MobileUiDocument(
    val widgetId: String,
    val title: String,
    val height: Int,
    val allowSend: Boolean,
    val srcdoc: String,
    val bridgeToken: String,
)

data class FeatureSettings(
    val clipboardSyncEnabled: Boolean = true,
    val clipboardHistoryLimit: Int = 50,
    val automationsEnabled: Boolean = true,
    val uiSandboxEnabled: Boolean = true,
    val uiSandboxDefaultTheme: String = "auto",
    val uiSandboxAllowSend: Boolean = false,
)

object YunoApiClient {
    private suspend fun requestJson(
        baseUrl: String,
        path: String,
        method: String = "GET",
        token: String? = null,
        body: JSONObject? = null,
        timeoutMs: Int = 30000,
    ): JSONObject = withContext(Dispatchers.IO) {
        val cleanBase = baseUrl.trim().trimEnd('/')
        require(cleanBase.startsWith("http://") || cleanBase.startsWith("https://")) {
            "URL server harus diawali http:// atau https://"
        }
        val conn = (URL("$cleanBase$path").openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 8000
            readTimeout = timeoutMs
            setRequestProperty("Accept", "application/json")
            if (!token.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $token")
            }
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
            }
        }
        try {
            if (body != null) {
                OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                    writer.write(body.toString())
                }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
            if (code !in 200..299) {
                val detail = try {
                    JSONObject(text).optString("detail", text)
                } catch (_: Exception) {
                    text
                }
                throw IllegalStateException("HTTP $code: ${detail.ifBlank { conn.responseMessage }}")
            }
            if (text.isBlank()) JSONObject() else JSONObject(text)
        } finally {
            conn.disconnect()
        }
    }

    private fun parseApproval(o: JSONObject): ApprovalItem = ApprovalItem(
        approvalId = o.optString("approval_id", ""),
        toolName = o.optString("tool_name", ""),
        riskLevel = o.optString("risk_level", "R2"),
        codeSummary = o.optString("code_summary", ""),
        payloadHash = o.optString("payload_hash", ""),
        argsJson = o.optString("args_json", "{}"),
        status = o.optString("status", "pending"),
    )

    private fun parseNotif(o: JSONObject): NotifItem = NotifItem(
        notifId = o.optLong("notif_id", 0L),
        packageName = o.optString("package_name", ""),
        appLabel = o.optString("app_label", ""),
        title = o.optString("title", ""),
        body = o.optString("body", ""),
        priority = o.optString("priority", "normal"),
        isImportant = o.optInt("is_important", if (o.optBoolean("is_important", false)) 1 else 0) == 1 || o.optBoolean("is_important", false),
        summary = o.optString("summary", ""),
        category = o.optString("category", "general"),
        surfacedToUser = o.optInt("surfaced_to_user", 0) == 1,
    )

    private fun parseMobileState(o: JSONObject): MobileStateResponse {
        val activeP = o.optJSONObject("active_persona") ?: JSONObject()
        val perArr = o.optJSONArray("personas") ?: JSONArray()
        val personas = buildList {
            for (i in 0 until perArr.length()) {
                val p = perArr.getJSONObject(i)
                add(
                    PersonaOption(
                        slug = p.optString("slug", ""),
                        displayName = p.optString("display_name", ""),
                        isActive = p.optBoolean("is_active", false),
                    )
                )
            }
        }
        val aprArr = o.optJSONArray("pending_approvals") ?: JSONArray()
        val approvals = buildList {
            for (i in 0 until aprArr.length()) add(parseApproval(aprArr.getJSONObject(i)))
        }
        val notifArr = o.optJSONArray("important_notifications") ?: JSONArray()
        val notifs = buildList {
            for (i in 0 until notifArr.length()) add(parseNotif(notifArr.getJSONObject(i)))
        }
        val todosArr = o.optJSONArray("todos_top") ?: JSONArray()
        val todosTop = buildList {
            for (i in 0 until todosArr.length()) add(parseTodo(todosArr.getJSONObject(i)))
        }
        val schedArr = o.optJSONArray("upcoming_schedules") ?: JSONArray()
        val scheds = buildList {
            for (i in 0 until schedArr.length()) add(parseSchedule(schedArr.getJSONObject(i)))
        }
        val metrics = o.optJSONObject("system_metrics") ?: JSONObject()
        return MobileStateResponse(
            sleepActive = o.optBoolean("sleep_active", false),
            busyActive = o.optBoolean("busy_active", false),
            replyMode = o.optString("mobile_reply_mode", "auto"),
            activePersonaSlug = activeP.optString("slug", "assistant"),
            activePersonaName = activeP.optString("display_name", "MyPrivateBot"),
            personas = personas,
            pendingApprovalsCount = o.optInt("pending_approvals_count", approvals.size),
            pendingApprovals = approvals,
            importantNotifCount = o.optInt("important_notifications_count", notifs.size),
            importantNotifs = notifs,
            todosActiveCount = o.optInt("todos_active_count", todosTop.size),
            todosTop = todosTop,
            upcomingSchedules = scheds,
            cpuPercent = metrics.optDouble("cpu_percent", 0.0),
            ramPercent = metrics.optDouble("ram_percent", 0.0),
        )
    }

    private fun parseTodo(o: JSONObject): TodoItem = TodoItem(
        todoId = o.optInt("todo_id", o.optInt("id", 0)),
        title = o.optString("title", ""),
        priority = o.optString("priority", "MEDIUM"),
        project = o.optString("project", "General"),
        done = o.optInt("done", 0) == 1 || o.optBoolean("done", false),
    )

    private fun parseSchedule(s: JSONObject): AgendaScheduleItem {
        val wdArr = s.optJSONArray("by_weekday") ?: JSONArray()
        val wds = buildList {
            for (i in 0 until wdArr.length()) add(wdArr.optInt(i, -1))
        }.filter { it in 0..6 }
        return AgendaScheduleItem(
            id = s.optInt("id", 0),
            message = s.optString("message", ""),
            status = s.optString("status", "active"),
            freq = s.optString("freq", "once"),
            nextFireAt = s.optString("next_fire_at", s.optString("remind_at", "")),
            kind = s.optString("kind", "reminder"),
            summary = s.optString("summary", ""),
            startTime = s.optString("start_time", ""),
            anchorDate = s.optString("anchor_date", ""),
            byWeekday = wds,
            nagIntervalMin = s.optInt("nag_interval_min", 10),
            nagMax = s.optInt("nag_max", 6),
        )
    }

    fun MobileStateResponse.toCachedWidgetState(): CachedWidgetState {
        val firstApr = pendingApprovals.firstOrNull()
        val firstNotif = importantNotifs.firstOrNull()
        val firstSched = upcomingSchedules.firstOrNull()
        return CachedWidgetState(
            sleepActive = sleepActive,
            busyActive = busyActive,
            replyMode = replyMode,
            activePersonaSlug = activePersonaSlug,
            activePersonaName = activePersonaName,
            pendingApprovalsCount = pendingApprovalsCount,
            firstApprovalId = firstApr?.approvalId.orEmpty(),
            firstApprovalHash = firstApr?.payloadHash.orEmpty(),
            firstApprovalRisk = firstApr?.riskLevel ?: "R2",
            firstApprovalSummary = firstApr?.codeSummary.orEmpty(),
            importantNotifCount = importantNotifCount,
            latestNotifSummary = firstNotif?.summary?.ifBlank { "${firstNotif.appLabel}: ${firstNotif.title}" }.orEmpty(),
            todosActiveCount = todosActiveCount,
            todosTop = todosTop,
            upcomingScheduleId = firstSched?.id ?: 0,
            upcomingScheduleSummary = firstSched?.message.orEmpty(),
            upcomingScheduleAt = firstSched?.nextFireAt.orEmpty(),
        )
    }

    suspend fun pairDevice(
        baseUrl: String,
        pairingCode: String,
        deviceId: String,
        deviceName: String,
    ): Pair<String, MobileStateResponse> {
        val payload = JSONObject()
            .put("pairing_code", pairingCode.trim())
            .put("device_id", deviceId)
            .put("device_name", deviceName)
        val res = requestJson(baseUrl, "/v1/mobile/pair", "POST", null, payload)
        val token = res.getString("token")
        val st = parseMobileState(res.getJSONObject("state"))
        return token to st
    }

    suspend fun fetchState(baseUrl: String, token: String): MobileStateResponse {
        val res = requestJson(baseUrl, "/v1/mobile/state", "GET", token)
        return parseMobileState(res)
    }

    suspend fun fetchHistoryPage(
        baseUrl: String,
        token: String,
        limit: Int = 40,
        beforeId: Long? = null,
    ): MobileHistoryPage {
        val path = buildString {
            append("/v1/mobile/history?limit=$limit")
            if (beforeId != null && beforeId > 0L) {
                append("&before_id=$beforeId")
            }
        }
        val res = requestJson(baseUrl, path, "GET", token)
        val arr = res.optJSONArray("messages") ?: JSONArray()
        val msgs = buildList {
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                add(
                    LocalChatMsg(
                        role = o.optString("role", "model"),
                        text = o.optString("content", ""),
                        id = o.optLong("id", 0L),
                        hasFullPayload = o.optBoolean("has_full_payload", false),
                        fullChars = o.optInt("full_chars", 0),
                    )
                )
            }
        }
        return MobileHistoryPage(
            messages = msgs,
            hasOlder = res.optBoolean("has_older", false),
            oldestMsgId = res.optLong("oldest_msg_id", 0L),
            latestMsgId = res.optLong("latest_msg_id", 0L),
        )
    }

    suspend fun fetchHistory(baseUrl: String, token: String, limit: Int = 40): List<LocalChatMsg> {
        return fetchHistoryPage(baseUrl, token, limit).messages
    }

    suspend fun updateMode(
        baseUrl: String,
        token: String,
        action: String,
        value: String? = null,
    ): MobileStateResponse {
        val payload = JSONObject().put("action", action)
        if (value != null) payload.put("value", value)
        val res = requestJson(baseUrl, "/v1/mobile/mode", "POST", token, payload)
        return parseMobileState(res.getJSONObject("state"))
    }

    suspend fun sendChat(
        baseUrl: String,
        token: String,
        text: String,
        mode: String? = null,
        imageB64: String? = null,
        imageMime: String = "image/jpeg",
        audioB64: String? = null,
        audioMime: String = "audio/mp4",
    ): ChatReply {
        val payload = JSONObject().put("text", text)
        if (!mode.isNullOrBlank()) payload.put("mode", mode)
        if (!imageB64.isNullOrBlank()) {
            payload.put("image_b64", imageB64).put("image_mime", imageMime)
        }
        if (!audioB64.isNullOrBlank()) {
            payload.put("audio_b64", audioB64).put("audio_mime", audioMime)
        }
        val res = requestJson(baseUrl, "/v1/mobile/chat", "POST", token, payload, timeoutMs = 60000)
        val pObj = res.optJSONObject("persona") ?: JSONObject()
        val aprs = res.optJSONArray("approval_requests") ?: JSONArray()
        val mcObj = res.optJSONObject("media_card")
        return ChatReply(
            reply = res.optString("reply", ""),
            ttsText = res.optString("tts_text", ""),
            mode = res.optString("mode", ""),
            personaName = pObj.optString("display_name", "MyPrivateBot"),
            hasApprovals = aprs.length() > 0,
            mediaCard = mcObj?.let { parseMediaCard(it) },
        )
    }

    private fun parseMediaCard(o: JSONObject): MediaCardData {
        val optsArr = o.optJSONArray("options") ?: JSONArray()
        val opts = buildList {
            for (i in 0 until optsArr.length()) {
                val x = optsArr.optJSONObject(i) ?: continue
                add(
                    MediaOptionItem(
                        id = x.optString("id", ""),
                        label = x.optString("label", ""),
                        kind = x.optString("kind", "video"),
                        ext = x.optString("ext", "mp4"),
                        estSizeLabel = x.optString("est_size_label", ""),
                    )
                )
            }
        }
        val drObj = o.optJSONObject("download_result")
        val dr = drObj?.let {
            MediaDownloadResult(
                filename = it.optString("filename", "media"),
                label = it.optString("label", ""),
                sizeLabel = it.optString("size_label", ""),
                downloadPath = it.optString("download_path", ""),
                downloadUrl = it.optString("download_url", ""),
            )
        }
        return MediaCardData(
            mediaId = o.optString("media_id", ""),
            title = o.optString("title", "Media"),
            uploader = o.optString("uploader", ""),
            durationLabel = o.optString("duration_label", "-"),
            source = o.optString("source", "web"),
            maxSizeMb = o.optInt("max_size_mb", 100),
            options = opts,
            downloadResult = dr,
        )
    }

    suspend fun downloadMediaJob(
        baseUrl: String,
        token: String,
        mediaId: String,
        optionId: String,
    ): MediaDownloadResult {
        val payload = JSONObject().put("media_id", mediaId).put("option_id", optionId)
        val res = requestJson(baseUrl, "/v1/mobile/media/download-job", "POST", token, payload, timeoutMs = 190000)
        return MediaDownloadResult(
            filename = res.optString("filename", "media"),
            label = res.optString("label", ""),
            sizeLabel = res.optString("size_label", ""),
            downloadPath = res.optString("download_path", ""),
            downloadUrl = res.optString("download_url", ""),
        )
    }

    suspend fun listApprovals(baseUrl: String, token: String, status: String = "pending"): List<ApprovalItem> {
        val res = requestJson(baseUrl, "/v1/mobile/approvals?status=$status", "GET", token)
        val arr = res.optJSONArray("approvals") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) add(parseApproval(arr.getJSONObject(i)))
        }
    }

    suspend fun decideApproval(
        baseUrl: String,
        token: String,
        approvalId: String,
        decision: String,
        payloadHash: String,
        totpCode: String? = null,
    ): String {
        val payload = JSONObject()
            .put("decision", decision)
            .put("payload_hash", payloadHash)
        if (!totpCode.isNullOrBlank()) payload.put("totp_code", totpCode.trim())
        val res = requestJson(baseUrl, "/v1/mobile/approvals/$approvalId/decision", "POST", token, payload)
        return res.optString("message", "Selesai.")
    }

    suspend fun editApprovalDraft(
        baseUrl: String,
        token: String,
        approvalId: String,
        toEmail: String,
        cc: String,
        subject: String,
        bodyText: String,
    ): ApprovalItem {
        val payload = JSONObject()
            .put("to_email", toEmail)
            .put("cc", cc)
            .put("subject", subject)
            .put("body_text", bodyText)
        val res = requestJson(baseUrl, "/v1/mobile/approvals/$approvalId", "PATCH", token, payload)
        return ApprovalItem(
            approvalId = approvalId,
            toolName = "gmail_send_email",
            riskLevel = "R2",
            codeSummary = res.optString("summary", ""),
            payloadHash = res.optString("payload_hash", ""),
            argsJson = res.optJSONObject("args")?.toString() ?: "{}",
            status = "pending",
        )
    }

    suspend fun ingestNotifications(
        baseUrl: String,
        token: String,
        items: List<IngestNotifPayload>,
    ): IngestResult {
        val arr = JSONArray()
        items.forEach {
            arr.put(
                JSONObject()
                    .put("package_name", it.packageName)
                    .put("app_label", it.appLabel)
                    .put("title", it.title)
                    .put("body", it.body)
                    .put("posted_at_ms", it.postedAtMs)
            )
        }
        val res = requestJson(
            baseUrl,
            "/v1/mobile/notifications/ingest",
            "POST",
            token,
            JSONObject().put("notifications", arr),
            timeoutMs = 20000,
        )
        val impArr = res.optJSONArray("important_alerts") ?: JSONArray()
        val alerts = buildList {
            for (i in 0 until impArr.length()) add(parseNotif(impArr.getJSONObject(i)))
        }
        return IngestResult(
            ingestedCount = res.optInt("ingested_count", 0),
            importantAlerts = alerts,
            batchSummary = res.optString("batch_summary", ""),
        )
    }

    suspend fun fetchNotificationsSummary(
        baseUrl: String,
        token: String,
        onlyImportant: Boolean = false,
    ): List<NotifItem> {
        val res = requestJson(
            baseUrl,
            "/v1/mobile/notifications/summary?only_important=$onlyImportant&limit=40",
            "GET",
            token,
        )
        val arr = res.optJSONArray("notifications") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) add(parseNotif(arr.getJSONObject(i)))
        }
    }

    suspend fun ackNotifications(baseUrl: String, token: String, ids: List<Long>) {
        if (ids.isEmpty()) return
        val arr = JSONArray()
        ids.forEach { arr.put(it) }
        requestJson(baseUrl, "/v1/mobile/notifications/ack", "POST", token, JSONObject().put("notif_ids", arr))
    }

    suspend fun pollOutbox(baseUrl: String, token: String): List<OutboxMessageItem> {
        val res = requestJson(baseUrl, "/v1/mobile/outbox/poll", "POST", token, JSONObject())
        val arr = res.optJSONArray("items") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val msg = o.optString("content", "").trim()
                if (msg.isNotBlank()) {
                    add(
                        OutboxMessageItem(
                            id = o.optInt("id", 0),
                            content = msg,
                            popup = o.optBoolean("popup", false),
                            title = o.optString("title", "Assistant").ifBlank { "Assistant" },
                            kind = o.optString("kind", "outbox"),
                            reminderId = if (o.isNull("reminder_id")) null else o.optInt("reminder_id"),
                            ruleId = if (o.isNull("rule_id")) null else o.optInt("rule_id"),
                        )
                    )
                }
            }
        }
    }

    suspend fun fetchFinanceSummary(baseUrl: String, token: String, period: String = "ini"): FinanceSummaryData {
        val res = requestJson(baseUrl, "/v1/mobile/finance/summary?period=$period", "GET", token)
        val rep = res.optJSONObject("report") ?: JSONObject()
        val accArr = res.optJSONArray("accounts") ?: JSONArray()
        val catArr = res.optJSONArray("categories") ?: JSONArray()
        val txArr = res.optJSONArray("recent_transactions") ?: JSONArray()

        val accounts = buildList {
            for (i in 0 until accArr.length()) {
                val a = accArr.getJSONObject(i)
                add(
                    FinAccountItem(
                        accountId = a.optInt("account_id", 0),
                        name = a.optString("name", ""),
                        type = a.optString("type", "cash"),
                        balanceFormatted = a.optString("balance_formatted", "Rp0"),
                        isDefault = a.optInt("is_default", 0) == 1 || a.optBoolean("is_default", false),
                    )
                )
            }
        }
        val categories = buildList {
            for (i in 0 until catArr.length()) {
                val c = catArr.getJSONObject(i)
                add(
                    FinCategoryItem(
                        categoryId = c.optInt("category_id", 0),
                        name = c.optString("name", ""),
                        kind = c.optString("kind", "expense"),
                    )
                )
            }
        }
        val txns = buildList {
            for (i in 0 until txArr.length()) {
                val t = txArr.getJSONObject(i)
                add(
                    FinTxnItem(
                        txnId = t.optInt("txn_id", 0),
                        kind = t.optString("kind", "expense"),
                        amountFormatted = t.optString("amount_formatted", "Rp0"),
                        accountName = t.optString("account_name", ""),
                        categoryName = t.optString("category_name", ""),
                        note = t.optString("note", ""),
                        ts = t.optString("ts", ""),
                    )
                )
            }
        }
        return FinanceSummaryData(
            totalBalanceFormatted = res.optString("total_balance_formatted", "Rp0"),
            period = rep.optString("period", "-"),
            incomeFormatted = rep.optString("total_income_formatted", "Rp0"),
            expenseFormatted = rep.optString("total_expense_formatted", "Rp0"),
            netFormatted = rep.optString("net_formatted", "Rp0"),
            accounts = accounts,
            categories = categories,
            recentTransactions = txns,
        )
    }

    suspend fun recordFinanceTransaction(
        baseUrl: String,
        token: String,
        kind: String,
        amountRaw: String,
        accountId: Int,
        toAccountId: Int?,
        categoryId: Int?,
        note: String,
    ) {
        val payload = JSONObject()
            .put("kind", kind)
            .put("amount_raw", amountRaw.trim())
            .put("account_id", accountId)
            .put("note", note.trim())
        if (toAccountId != null) payload.put("to_account_id", toAccountId)
        if (categoryId != null) payload.put("category_id", categoryId)
        requestJson(baseUrl, "/v1/mobile/finance/transactions", "POST", token, payload)
    }

    suspend fun fetchAgenda(baseUrl: String, token: String): AgendaData {
        val res = requestJson(baseUrl, "/v1/mobile/agenda", "GET", token)
        val arr = res.optJSONArray("schedules") ?: JSONArray()
        val items = buildList {
            for (i in 0 until arr.length()) add(parseSchedule(arr.getJSONObject(i)))
        }
        return AgendaData(agendaText = res.optString("agenda_text", ""), schedules = items)
    }

    suspend fun markAgendaDone(baseUrl: String, token: String, reminderId: Int) {
        requestJson(baseUrl, "/v1/mobile/agenda/$reminderId/done", "POST", token, JSONObject())
    }

    suspend fun snoozeAgenda(baseUrl: String, token: String, reminderId: Int, duration: String = "15m") {
        requestJson(baseUrl, "/v1/mobile/agenda/$reminderId/snooze", "POST", token, JSONObject().put("duration", duration))
    }

    suspend fun fetchTodos(baseUrl: String, token: String, includeDone: Boolean = true): List<TodoItem> {
        val res = requestJson(baseUrl, "/v1/mobile/todos?include_done=$includeDone", "GET", token)
        val arr = res.optJSONArray("todos") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) add(parseTodo(arr.getJSONObject(i)))
        }
    }

    suspend fun createTodo(baseUrl: String, token: String, title: String, priority: String = "MEDIUM", project: String = "General") {
        requestJson(
            baseUrl,
            "/v1/mobile/todos",
            "POST",
            token,
            JSONObject().put("title", title.trim()).put("priority", priority).put("project", project),
        )
    }

    suspend fun toggleTodo(baseUrl: String, token: String, todoId: Int, done: Boolean) {
        requestJson(baseUrl, "/v1/mobile/todos/$todoId/toggle?done=$done", "POST", token, JSONObject())
    }

    suspend fun deleteTodo(baseUrl: String, token: String, todoId: Int) {
        requestJson(baseUrl, "/v1/mobile/todos/$todoId", "DELETE", token)
    }

    suspend fun createSchedule(
        baseUrl: String,
        token: String,
        title: String,
        mode: String,
        kind: String,
        freq: String,
        startTime: String,
        anchorDate: String?,
        byWeekday: List<Int>?,
    ): String {
        val payload = JSONObject()
            .put("title", title.trim())
            .put("mode", mode)
            .put("kind", kind)
            .put("freq", freq)
            .put("start_time", startTime)
        if (!anchorDate.isNullOrBlank()) payload.put("anchor_date", anchorDate)
        if (!byWeekday.isNullOrEmpty()) {
            val arr = JSONArray()
            byWeekday.forEach { arr.put(it) }
            payload.put("by_weekday", arr)
        }
        val res = requestJson(baseUrl, "/v1/mobile/schedules", "POST", token, payload)
        return res.optString("summary", "Jadwal tersimpan.")
    }

    suspend fun updateSchedule(
        baseUrl: String,
        token: String,
        reminderId: Int,
        title: String,
        kind: String,
        freq: String,
        startTime: String,
        anchorDate: String?,
        byWeekday: List<Int>?,
    ): String {
        val payload = JSONObject()
            .put("title", title.trim())
            .put("kind", kind)
            .put("freq", freq)
            .put("start_time", startTime)
        if (!anchorDate.isNullOrBlank()) payload.put("anchor_date", anchorDate)
        if (!byWeekday.isNullOrEmpty()) {
            val arr = JSONArray()
            byWeekday.forEach { arr.put(it) }
            payload.put("by_weekday", arr)
        }
        val res = requestJson(baseUrl, "/v1/mobile/schedules/$reminderId", "PATCH", token, payload)
        return res.optString("summary", "Jadwal diperbarui.")
    }

    suspend fun setScheduleStatus(baseUrl: String, token: String, reminderId: Int, status: String) {
        requestJson(baseUrl, "/v1/mobile/schedules/$reminderId/status", "POST", token, JSONObject().put("status", status))
    }

    suspend fun deleteSchedule(baseUrl: String, token: String, reminderId: Int) {
        requestJson(baseUrl, "/v1/mobile/schedules/$reminderId", "DELETE", token)
    }

    suspend fun fetchPushConfig(baseUrl: String, token: String): PushConfigData {
        val res = requestJson(baseUrl, "/v1/mobile/push/config", "GET", token)
        return PushConfigData(
            ntfyUrl = res.optString("ntfy_url", ""),
            hasToken = res.optBoolean("has_token", false),
            ntfyEnabled = res.optBoolean("ntfy_enabled", false),
        )
    }

    suspend fun savePushConfig(
        baseUrl: String,
        token: String,
        ntfyUrl: String?,
        ntfyToken: String?,
        ntfyEnabled: Boolean,
        testPush: Boolean,
    ): Pair<PushConfigData, String?> {
        val payload = JSONObject().put("ntfy_enabled", ntfyEnabled).put("test_push", testPush)
        if (ntfyUrl != null) payload.put("ntfy_url", ntfyUrl.trim())
        if (!ntfyToken.isNullOrBlank()) payload.put("ntfy_token", ntfyToken.trim())
        val res = requestJson(baseUrl, "/v1/mobile/push/config", "POST", token, payload)
        val cfg = PushConfigData(
            ntfyUrl = res.optString("ntfy_url", ""),
            hasToken = res.optBoolean("has_token", false),
            ntfyEnabled = res.optBoolean("ntfy_enabled", false),
        )
        val tr = res.optJSONObject("test_result")
        val msg = tr?.let { if (it.optBoolean("ok")) "Tes ntfy terkirim!" else "Gagal tes ntfy: ${it.optString("detail")}" }
        return cfg to msg
    }

    private fun parseProactiveRule(o: JSONObject): ProactiveRuleItem {
        val wArr = o.optJSONArray("weekdays") ?: JSONArray()
        val wds = buildList {
            for (i in 0 until wArr.length()) add(wArr.optInt(i, -1))
        }.filter { it in 0..6 }
        return ProactiveRuleItem(
            ruleId = o.optInt("rule_id", 0),
            slug = o.optString("slug", ""),
            name = o.optString("name", ""),
            popupTitle = o.optString("popup_title", ""),
            triggerType = o.optString("trigger_type", "schedule"),
            timeHhmm = if (o.isNull("time_hhmm")) null else o.optString("time_hhmm", ""),
            weekdays = wds,
            idleHours = if (o.isNull("idle_hours")) null else o.optDouble("idle_hours", 6.0),
            contextPrompt = o.optString("context_prompt", ""),
            includeBriefingCard = o.optBoolean("include_briefing_card", false),
            enabled = o.optBoolean("enabled", true),
            isBuiltin = o.optBoolean("is_builtin", false),
            lastFiredAt = if (o.isNull("last_fired_at")) null else o.optString("last_fired_at", ""),
        )
    }

    suspend fun fetchProactiveRules(baseUrl: String, token: String): List<ProactiveRuleItem> {
        val res = requestJson(baseUrl, "/v1/mobile/proactive-rules", "GET", token)
        val arr = res.optJSONArray("rules") ?: JSONArray()
        return buildList {
            for (i in 0 until arr.length()) add(parseProactiveRule(arr.getJSONObject(i)))
        }
    }

    suspend fun createProactiveRule(
        baseUrl: String,
        token: String,
        name: String,
        triggerType: String,
        timeHhmm: String?,
        weekdays: List<Int>,
        idleHours: Double?,
        contextPrompt: String,
        includeBriefingCard: Boolean,
        popupTitle: String = "",
    ): ProactiveRuleItem {
        val wArr = JSONArray()
        weekdays.forEach { wArr.put(it) }
        val payload = JSONObject()
            .put("name", name.trim())
            .put("popup_title", popupTitle.trim())
            .put("trigger_type", triggerType)
            .put("weekdays", wArr)
            .put("context_prompt", contextPrompt.trim())
            .put("include_briefing_card", includeBriefingCard)
            .put("enabled", true)
        if (!timeHhmm.isNullOrBlank()) payload.put("time_hhmm", timeHhmm)
        if (idleHours != null) payload.put("idle_hours", idleHours)
        val res = requestJson(baseUrl, "/v1/mobile/proactive-rules", "POST", token, payload)
        return parseProactiveRule(res.getJSONObject("rule"))
    }

    suspend fun updateProactiveRule(
        baseUrl: String,
        token: String,
        ruleId: Int,
        name: String,
        triggerType: String,
        timeHhmm: String?,
        weekdays: List<Int>,
        idleHours: Double?,
        contextPrompt: String,
        includeBriefingCard: Boolean,
        popupTitle: String = "",
    ): ProactiveRuleItem {
        val wArr = JSONArray()
        weekdays.forEach { wArr.put(it) }
        val payload = JSONObject()
            .put("name", name.trim())
            .put("popup_title", popupTitle.trim())
            .put("trigger_type", triggerType)
            .put("weekdays", wArr)
            .put("context_prompt", contextPrompt.trim())
            .put("include_briefing_card", includeBriefingCard)
        if (!timeHhmm.isNullOrBlank()) payload.put("time_hhmm", timeHhmm)
        if (idleHours != null) payload.put("idle_hours", idleHours)
        val res = requestJson(baseUrl, "/v1/mobile/proactive-rules/$ruleId", "PATCH", token, payload)
        return parseProactiveRule(res.getJSONObject("rule"))
    }

    suspend fun toggleProactiveRule(baseUrl: String, token: String, ruleId: Int, enabled: Boolean): ProactiveRuleItem {
        val res = requestJson(
            baseUrl,
            "/v1/mobile/proactive-rules/$ruleId/toggle",
            "POST",
            token,
            JSONObject().put("enabled", enabled),
        )
        return parseProactiveRule(res.getJSONObject("rule"))
    }

    suspend fun testProactiveRule(baseUrl: String, token: String, ruleId: Int): ProactiveTestResult {
        val res = requestJson(baseUrl, "/v1/mobile/proactive-rules/$ruleId/test", "POST", token, JSONObject())
        return ProactiveTestResult(
            title = res.optString("title", "Check-in AI").ifBlank { "Check-in AI" },
            message = res.optString("message", "Pop-up tes dikirim."),
            outboxId = res.optInt("outbox_id", 0),
        )
    }

    suspend fun deleteProactiveRule(baseUrl: String, token: String, ruleId: Int) {
        requestJson(baseUrl, "/v1/mobile/proactive-rules/$ruleId", "DELETE", token)
    }

    suspend fun fetchProactiveSettings(baseUrl: String, token: String): ProactiveSettingsData {
        val o = requestJson(baseUrl, "/v1/mobile/proactive-settings", "GET", token)
        return ProactiveSettingsData(
            quietEnabled = o.optBoolean("quiet_enabled", false),
            quietStart = o.optString("quiet_start", "23:00").ifBlank { "23:00" },
            quietEnd = o.optString("quiet_end", "06:00").ifBlank { "06:00" },
            respectSleepMode = o.optBoolean("respect_sleep_mode", true),
        )
    }

    suspend fun updateProactiveSettings(
        baseUrl: String,
        token: String,
        quietEnabled: Boolean,
        quietStart: String,
        quietEnd: String,
        respectSleepMode: Boolean,
    ): ProactiveSettingsData {
        val payload = JSONObject()
            .put("quiet_enabled", quietEnabled)
            .put("quiet_start", quietStart.trim())
            .put("quiet_end", quietEnd.trim())
            .put("respect_sleep_mode", respectSleepMode)
        val o = requestJson(baseUrl, "/v1/mobile/proactive-settings", "POST", token, payload)
        return ProactiveSettingsData(
            quietEnabled = o.optBoolean("quiet_enabled", quietEnabled),
            quietStart = o.optString("quiet_start", quietStart).ifBlank { quietStart },
            quietEnd = o.optString("quiet_end", quietEnd).ifBlank { quietEnd },
            respectSleepMode = o.optBoolean("respect_sleep_mode", respectSleepMode),
        )
    }

    suspend fun fetchClearWatermarks(baseUrl: String, token: String): Map<String, Long> {
        val o = requestJson(baseUrl, "/v1/mobile/chat/clear-watermark", "GET", token)
        val wms = o.optJSONObject("watermarks") ?: return emptyMap()
        val out = mutableMapOf<String, Long>()
        val keys = wms.keys()
        while (keys.hasNext()) {
            val k = keys.next()
            val v = wms.optLong(k, 0L)
            if (v > 0L) out[k] = v
        }
        return out
    }

    suspend fun setClearWatermark(baseUrl: String, token: String, personaSlug: String, clearBeforeId: Long) {
        val payload = JSONObject()
            .put("persona_slug", personaSlug)
            .put("clear_before_id", clearBeforeId)
        requestJson(baseUrl, "/v1/mobile/chat/clear-watermark", "POST", token, payload)
    }

    private fun sha256Hex(text: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
        return bytes.joinToString("") { "%02x".format(it) }
    }

    private fun parseClipboardItem(o: JSONObject): ClipboardSyncItem {
        val content = o.optString("content", "")
        val rawHash = o.optString("content_hash", "")
        return ClipboardSyncItem(
            itemId = o.optInt("item_id", 0),
            content = content,
            contentHash = if (rawHash.isNotBlank()) rawHash else if (content.isNotBlank()) sha256Hex(content) else "",
            sourceDevice = o.optString("source_device", "unknown"),
            contentKind = o.optString("content_kind", "text"),
            createdAt = o.optString("created_at", ""),
        )
    }

    suspend fun fetchClipboardResponse(baseUrl: String, token: String, limit: Int = 15): ClipboardSyncResponse {
        val o = requestJson(baseUrl, "/v1/mobile/clipboard?limit=$limit", "GET", token)
        val arr = o.optJSONArray("items") ?: JSONArray()
        val items = buildList {
            for (i in 0 until arr.length()) add(parseClipboardItem(arr.getJSONObject(i)))
        }
        return ClipboardSyncResponse(
            enabled = o.optBoolean("enabled", true),
            limit = o.optInt("limit", limit),
            items = items,
        )
    }

    suspend fun fetchClipboard(baseUrl: String, token: String, limit: Int = 15): List<ClipboardSyncItem> {
        return fetchClipboardResponse(baseUrl, token, limit).items
    }

    suspend fun pushClipboard(
        baseUrl: String,
        token: String,
        content: String,
        sourceDevice: String = "android",
    ): ClipboardSyncItem? {
        val payload = JSONObject().put("content", content).put("source_device", sourceDevice)
        val o = requestJson(baseUrl, "/v1/mobile/clipboard", "POST", token, payload)
        val itemObj = o.optJSONObject("item") ?: return null
        return parseClipboardItem(itemObj)
    }

    suspend fun clearClipboard(baseUrl: String, token: String) {
        requestJson(baseUrl, "/v1/mobile/clipboard", "DELETE", token)
    }

    suspend fun fetchAutomationsResponse(baseUrl: String, token: String): AutomationsResponse {
        val o = requestJson(baseUrl, "/v1/mobile/automations", "GET", token)
        val arr = o.optJSONArray("rules") ?: JSONArray()
        val rules = buildList {
            for (i in 0 until arr.length()) {
                val r = arr.getJSONObject(i)
                val cond = r.optJSONObject("condition") ?: JSONObject()
                val ev = r.optString("event_type", "phone_notif")
                val cSum = if (ev == "desktop_battery") {
                    "<= ${cond.optInt("max_pct", 20)}%"
                } else {
                    listOf(
                        cond.optString("keywords", "").takeIf { it.isNotBlank() }?.let { "kw: $it" } ?: "",
                        cond.optString("apps", "").ifBlank { cond.optString("senders", "") },
                    ).filter { it.isNotBlank() }.joinToString(" | ").ifBlank { "penting" }
                }
                val tArr = r.optJSONArray("delivery_targets") ?: JSONArray()
                val targets = buildList { for (j in 0 until tArr.length()) add(tArr.optString(j)) }
                add(
                    AutomationRuleItem(
                        ruleId = r.optInt("rule_id", 0),
                        name = r.optString("name", ""),
                        eventType = ev,
                        conditionSummary = cSum,
                        actionMode = r.optString("action_mode", "notify"),
                        deliveryTargets = targets,
                        cooldownMin = r.optInt("cooldown_min", 15),
                        enabled = r.optBoolean("enabled", true),
                        lastTriggeredAt = if (r.isNull("last_triggered_at")) "" else r.optString("last_triggered_at", ""),
                        createdAt = if (r.isNull("created_at")) "" else r.optString("created_at", ""),
                    )
                )
            }
        }
        return AutomationsResponse(
            enabled = o.optBoolean("enabled", true),
            rules = rules,
        )
    }

    suspend fun fetchAutomations(baseUrl: String, token: String): List<AutomationRuleItem> {
        return fetchAutomationsResponse(baseUrl, token).rules
    }

    suspend fun createAutomation(
        baseUrl: String,
        token: String,
        name: String,
        eventType: String,
        keywordsOrPct: String,
        appsOrSenders: String,
        aiSummarize: Boolean,
        targets: List<String>,
        cooldownMin: Int,
        enabled: Boolean = true,
    ) {
        val cond = JSONObject()
        when (eventType) {
            "desktop_battery" -> cond.put("max_pct", keywordsOrPct.toIntOrNull() ?: 20).put("discharging_only", true)
            "phone_notif" -> cond.put("keywords", keywordsOrPct).put("apps", appsOrSenders)
            else -> cond.put("keywords", keywordsOrPct).put("senders", appsOrSenders)
        }
        val tArr = JSONArray()
        targets.forEach { tArr.put(it) }
        val payload = JSONObject()
            .put("name", name)
            .put("event_type", eventType)
            .put("condition", cond)
            .put("action_mode", if (aiSummarize) "ai_summarize" else "notify")
            .put("delivery_targets", tArr)
            .put("cooldown_min", cooldownMin.coerceIn(1, 1440))
            .put("enabled", enabled)
        requestJson(baseUrl, "/v1/mobile/automations", "POST", token, payload)
    }

    suspend fun toggleAutomation(baseUrl: String, token: String, ruleId: Int, enabled: Boolean) {
        requestJson(
            baseUrl,
            "/v1/mobile/automations/$ruleId/toggle",
            "POST",
            token,
            JSONObject().put("enabled", enabled),
        )
    }

    suspend fun deleteAutomation(baseUrl: String, token: String, ruleId: Int) {
        requestJson(baseUrl, "/v1/mobile/automations/$ruleId", "DELETE", token)
    }

    suspend fun fetchUiWidgetDocument(
        baseUrl: String,
        token: String,
        widgetId: String,
        theme: String = "dark",
    ): MobileUiDocument {
        val cleanTheme = if (theme.trim().lowercase() == "light") "light" else "dark"
        val encodedId = URLEncoder.encode(widgetId.trim(), "UTF-8")
        val o = requestJson(baseUrl, "/v1/mobile/ui/$encodedId/document?theme=$cleanTheme", "GET", token)
        return MobileUiDocument(
            widgetId = o.optString("widget_id", widgetId),
            title = o.optString("title", "Widget").ifBlank { "Widget" },
            height = o.optInt("height", 360),
            allowSend = o.optBoolean("allow_send", false),
            srcdoc = o.optString("srcdoc", ""),
            bridgeToken = o.optString("bridge_token", ""),
        )
    }

    private fun parseFeatureSettings(o: JSONObject): FeatureSettings = FeatureSettings(
        clipboardSyncEnabled = o.optBoolean("clipboard_sync_enabled", true),
        clipboardHistoryLimit = o.optInt("clipboard_history_limit", 50).coerceIn(10, 200),
        automationsEnabled = o.optBoolean("automations_enabled", true),
        uiSandboxEnabled = o.optBoolean("ui_sandbox_enabled", true),
        uiSandboxDefaultTheme = o.optString("ui_sandbox_default_theme", "auto").lowercase().let {
            if (it in setOf("auto", "dark", "light")) it else "auto"
        },
        uiSandboxAllowSend = o.optBoolean("ui_sandbox_allow_send", false),
    )

    suspend fun fetchFeatureSettings(baseUrl: String, token: String): FeatureSettings {
        val o = requestJson(baseUrl, "/v1/mobile/features", "GET", token)
        return parseFeatureSettings(o)
    }

    suspend fun updateFeatureSettings(
        baseUrl: String,
        token: String,
        settings: FeatureSettings,
    ): FeatureSettings {
        val payload = JSONObject()
            .put("clipboard_sync_enabled", settings.clipboardSyncEnabled)
            .put("clipboard_history_limit", settings.clipboardHistoryLimit)
            .put("automations_enabled", settings.automationsEnabled)
            .put("ui_sandbox_enabled", settings.uiSandboxEnabled)
            .put("ui_sandbox_default_theme", settings.uiSandboxDefaultTheme)
            .put("ui_sandbox_allow_send", settings.uiSandboxAllowSend)
        val o = requestJson(baseUrl, "/v1/mobile/features", "POST", token, payload)
        return parseFeatureSettings(o)
    }
}
