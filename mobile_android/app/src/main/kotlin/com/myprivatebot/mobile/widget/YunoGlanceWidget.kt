package com.myprivatebot.mobile.widget

import android.content.Context
import android.content.Intent
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.action.ActionParameters
import androidx.glance.action.actionParametersOf
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.action.ActionCallback
import androidx.glance.appwidget.action.actionRunCallback
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.width
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.glance.unit.ColorProvider
import com.myprivatebot.mobile.MainActivity
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.TodoItem
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.reminders.ReminderAlarmScheduler

private val BgCard = ColorProvider(Color(0xFF121A23))
private val BgChip = ColorProvider(Color(0xFF18222E))
private val BgAccent = ColorProvider(Color(0xFF06B6D4))
private val BgOk = ColorProvider(Color(0xFF10382C))
private val BgDanger = ColorProvider(Color(0xFF3B1219))
private val TxtLight = ColorProvider(Color(0xFFF1F5F9))
private val TxtMuted = ColorProvider(Color(0xFF94A3B8))
private val TxtDark = ColorProvider(Color(0xFFFFFFFF))
private val TxtOk = ColorProvider(Color(0xFF34D399))
private val TxtDanger = ColorProvider(Color(0xFFF87171))

private val PARAM_ACTION = ActionParameters.Key<String>("mode_action")
private val PARAM_APR_ID = ActionParameters.Key<String>("apr_id")
private val PARAM_APR_HASH = ActionParameters.Key<String>("apr_hash")
private val PARAM_DECISION = ActionParameters.Key<String>("decision")
private val PARAM_TODO_ID = ActionParameters.Key<Int>("todo_id")

class YunoWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget: GlanceAppWidget = YunoGlanceWidget()
}

class SyncWidgetAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val prefs = PrefsStore(context)
        val url = prefs.serverUrl
        val token = prefs.bearerToken
        if (url.isNotBlank() && token.isNotBlank()) {
            try {
                val st = YunoApiClient.fetchState(url, token)
                prefs.saveCachedWidgetState(st.toCachedWidgetState())
                ReminderAlarmScheduler.syncAlarms(context, st.upcomingSchedules)
            } catch (_: Throwable) {
            }
        }
        YunoGlanceWidget().updateAll(context)
    }
}

class ModeToggleWidgetAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val prefs = PrefsStore(context)
        val url = prefs.serverUrl
        val token = prefs.bearerToken
        val modeAct = parameters[PARAM_ACTION] ?: "cycle_reply_mode"
        if (url.isNotBlank() && token.isNotBlank()) {
            try {
                val st = YunoApiClient.updateMode(url, token, modeAct)
                prefs.saveCachedWidgetState(st.toCachedWidgetState())
            } catch (_: Throwable) {
            }
        }
        YunoGlanceWidget().updateAll(context)
    }
}

class ApprovalDecisionWidgetAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val prefs = PrefsStore(context)
        val url = prefs.serverUrl
        val token = prefs.bearerToken
        val aprId = parameters[PARAM_APR_ID].orEmpty()
        val hash = parameters[PARAM_APR_HASH].orEmpty()
        val decision = parameters[PARAM_DECISION].orEmpty()
        if (url.isNotBlank() && token.isNotBlank() && aprId.isNotBlank() && decision.isNotBlank()) {
            try {
                YunoApiClient.decideApproval(url, token, aprId, decision, hash)
                val st = YunoApiClient.fetchState(url, token)
                prefs.saveCachedWidgetState(st.toCachedWidgetState())
            } catch (_: Throwable) {
            }
        }
        YunoGlanceWidget().updateAll(context)
    }
}

class ToggleTodoWidgetAction : ActionCallback {
    override suspend fun onAction(context: Context, glanceId: GlanceId, parameters: ActionParameters) {
        val prefs = PrefsStore(context)
        val url = prefs.serverUrl
        val token = prefs.bearerToken
        val todoId = parameters[PARAM_TODO_ID] ?: 0
        if (url.isNotBlank() && token.isNotBlank() && todoId > 0) {
            try {
                YunoApiClient.toggleTodo(url, token, todoId, true)
                val st = YunoApiClient.fetchState(url, token)
                prefs.saveCachedWidgetState(st.toCachedWidgetState())
            } catch (_: Throwable) {
            }
        }
        YunoGlanceWidget().updateAll(context)
    }
}

class YunoGlanceWidget : GlanceAppWidget() {
    override suspend fun provideGlance(context: Context, id: GlanceId) {
        val prefs = PrefsStore(context)
        val st = prefs.getCachedWidgetState()
        val paired = prefs.bearerToken.isNotBlank()

        provideContent {
            WidgetContent(
                context = context,
                paired = paired,
                brandTitle = LauncherBrandingManager.resolveDisplayBrand(prefs),
                personaName = st.activePersonaName,
                sleepActive = st.sleepActive,
                replyMode = st.replyMode,
                pendingCount = st.pendingApprovalsCount,
                firstAprId = st.firstApprovalId,
                firstAprHash = st.firstApprovalHash,
                firstAprRisk = st.firstApprovalRisk,
                firstAprSummary = st.firstApprovalSummary,
                todosActiveCount = st.todosActiveCount,
                todosTop = st.todosTop,
                upcomingScheduleSummary = st.upcomingScheduleSummary,
                upcomingScheduleAt = st.upcomingScheduleAt,
            )
        }
    }
}

@Composable
private fun WidgetContent(
    context: Context,
    paired: Boolean,
    brandTitle: String,
    personaName: String,
    sleepActive: Boolean,
    replyMode: String,
    pendingCount: Int,
    firstAprId: String,
    firstAprHash: String,
    firstAprRisk: String,
    firstAprSummary: String,
    todosActiveCount: Int,
    todosTop: List<TodoItem>,
    upcomingScheduleSummary: String,
    upcomingScheduleAt: String,
) {
    fun launchIntent(action: String): Intent = Intent(context, MainActivity::class.java).apply {
        flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        putExtra(MainActivity.EXTRA_ACTION, action)
    }

    Column(
        modifier = GlanceModifier
            .fillMaxSize()
            .background(BgCard)
            .cornerRadius(18.dp)
            .padding(12.dp),
        verticalAlignment = Alignment.Top,
    ) {
        // Row 1: Brand + Mode Status + Sync
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "$brandTitle • $personaName",
                style = TextStyle(color = TxtLight, fontWeight = FontWeight.Bold, fontSize = 14.sp),
                modifier = GlanceModifier.defaultWeight(),
                maxLines = 1,
            )
            Box(
                modifier = GlanceModifier
                    .background(if (sleepActive) BgDanger else BgOk)
                    .cornerRadius(999.dp)
                    .padding(horizontal = 8.dp, vertical = 3.dp)
                    .clickable(
                        actionRunCallback<ModeToggleWidgetAction>(
                            actionParametersOf(PARAM_ACTION to "toggle_sleep")
                        )
                    ),
            ) {
                Text(
                    text = if (sleepActive) "Sleep" else "Active",
                    style = TextStyle(
                        color = if (sleepActive) TxtDanger else TxtOk,
                        fontSize = 11.sp,
                        fontWeight = FontWeight.Medium,
                    ),
                )
            }
            Spacer(modifier = GlanceModifier.width(6.dp))
            Box(
                modifier = GlanceModifier
                    .background(BgChip)
                    .cornerRadius(999.dp)
                    .padding(horizontal = 8.dp, vertical = 3.dp)
                    .clickable(actionRunCallback<SyncWidgetAction>()),
            ) {
                Text(
                    text = "Sync",
                    style = TextStyle(color = TxtMuted, fontSize = 11.sp),
                )
            }
        }

        Spacer(modifier = GlanceModifier.height(8.dp))

        // Row 2: Quick Chat + Voice + Reply Mode Toggle
        Row(
            modifier = GlanceModifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(BgAccent)
                    .cornerRadius(12.dp)
                    .padding(vertical = 7.dp, horizontal = 8.dp)
                    .clickable(actionStartActivity(launchIntent("chat"))),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "Chat",
                    style = TextStyle(color = TxtDark, fontWeight = FontWeight.Bold, fontSize = 12.sp),
                )
            }
            Spacer(modifier = GlanceModifier.width(6.dp))
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(BgChip)
                    .cornerRadius(12.dp)
                    .padding(vertical = 7.dp, horizontal = 8.dp)
                    .clickable(actionStartActivity(launchIntent("voice"))),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "Voice",
                    style = TextStyle(color = TxtLight, fontWeight = FontWeight.Bold, fontSize = 12.sp),
                )
            }
            Spacer(modifier = GlanceModifier.width(6.dp))
            Box(
                modifier = GlanceModifier
                    .defaultWeight()
                    .background(BgChip)
                    .cornerRadius(12.dp)
                    .padding(vertical = 7.dp, horizontal = 6.dp)
                    .clickable(
                        actionRunCallback<ModeToggleWidgetAction>(
                            actionParametersOf(PARAM_ACTION to "cycle_reply_mode")
                        )
                    ),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = "Mode: ${replyMode.replaceFirstChar { it.uppercase() }}",
                    style = TextStyle(color = TxtMuted, fontSize = 11.sp),
                    maxLines = 1,
                )
            }
        }

        Spacer(modifier = GlanceModifier.height(8.dp))

        // Row 3: Pending Approval Actions OR Active To-Do & Upcoming Reminder
        if (!paired) {
            Box(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(BgChip)
                    .cornerRadius(12.dp)
                    .padding(8.dp)
                    .clickable(actionStartActivity(launchIntent("settings"))),
            ) {
                Text(
                    text = "Ketuk untuk pairing ke server",
                    style = TextStyle(color = TxtMuted, fontSize = 11.sp),
                )
            }
        } else if (pendingCount > 0 && firstAprId.isNotBlank()) {
            Column(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(BgChip)
                    .cornerRadius(12.dp)
                    .padding(8.dp),
            ) {
                Text(
                    text = "Approval ($pendingCount): ${firstAprSummary.ifBlank { firstAprId }}",
                    style = TextStyle(color = TxtLight, fontSize = 11.sp, fontWeight = FontWeight.Medium),
                    maxLines = 2,
                    modifier = GlanceModifier.clickable(actionStartActivity(launchIntent("approvals"))),
                )
                Spacer(modifier = GlanceModifier.height(6.dp))
                Row(modifier = GlanceModifier.fillMaxWidth()) {
                    if (firstAprRisk != "R3") {
                        Box(
                            modifier = GlanceModifier
                                .defaultWeight()
                                .background(BgOk)
                                .cornerRadius(8.dp)
                                .padding(vertical = 5.dp)
                                .clickable(
                                    actionRunCallback<ApprovalDecisionWidgetAction>(
                                        actionParametersOf(
                                            PARAM_APR_ID to firstAprId,
                                            PARAM_APR_HASH to firstAprHash,
                                            PARAM_DECISION to "approve",
                                        )
                                    )
                                ),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("Approve", style = TextStyle(color = TxtOk, fontSize = 11.sp, fontWeight = FontWeight.Bold))
                        }
                    } else {
                        Box(
                            modifier = GlanceModifier
                                .defaultWeight()
                                .background(BgOk)
                                .cornerRadius(8.dp)
                                .padding(vertical = 5.dp)
                                .clickable(actionStartActivity(launchIntent("approvals"))),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("TOTP Approve", style = TextStyle(color = TxtOk, fontSize = 11.sp, fontWeight = FontWeight.Bold))
                        }
                    }
                    Spacer(modifier = GlanceModifier.width(6.dp))
                    Box(
                        modifier = GlanceModifier
                            .defaultWeight()
                            .background(BgDanger)
                            .cornerRadius(8.dp)
                            .padding(vertical = 5.dp)
                            .clickable(
                                actionRunCallback<ApprovalDecisionWidgetAction>(
                                    actionParametersOf(
                                        PARAM_APR_ID to firstAprId,
                                        PARAM_APR_HASH to firstAprHash,
                                        PARAM_DECISION to "reject",
                                    )
                                )
                            ),
                        contentAlignment = Alignment.Center,
                    ) {
                        Text("Reject", style = TextStyle(color = TxtDanger, fontSize = 11.sp, fontWeight = FontWeight.Bold))
                    }
                }
            }
        } else {
            Column(
                modifier = GlanceModifier
                    .fillMaxWidth()
                    .background(BgChip)
                    .cornerRadius(12.dp)
                    .padding(horizontal = 10.dp, vertical = 8.dp),
            ) {
                Row(
                    modifier = GlanceModifier
                        .fillMaxWidth()
                        .clickable(actionStartActivity(launchIntent("agenda"))),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = if (todosActiveCount > 0) "To-Do ($todosActiveCount)" else "To-Do & Jadwal",
                        style = TextStyle(color = TxtLight, fontSize = 11.sp, fontWeight = FontWeight.Bold),
                        modifier = GlanceModifier.defaultWeight(),
                    )
                    if (upcomingScheduleSummary.isNotBlank()) {
                        Text(
                            text = upcomingScheduleSummary,
                            style = TextStyle(color = TxtOk, fontSize = 10.sp),
                            maxLines = 1,
                        )
                    }
                }
                Spacer(modifier = GlanceModifier.height(4.dp))
                if (todosTop.isEmpty()) {
                    Text(
                        text = if (upcomingScheduleAt.isNotBlank()) "Semua to-do beres • Jadwal aktif tersedia" else "Belum ada to-do aktif • Ketuk untuk tambah",
                        style = TextStyle(color = TxtMuted, fontSize = 11.sp),
                        maxLines = 1,
                        modifier = GlanceModifier.clickable(actionStartActivity(launchIntent("agenda"))),
                    )
                } else {
                    todosTop.take(2).forEach { todo ->
                        Row(
                            modifier = GlanceModifier
                                .fillMaxWidth()
                                .padding(vertical = 2.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Box(
                                modifier = GlanceModifier
                                    .background(BgOk)
                                    .cornerRadius(6.dp)
                                    .padding(horizontal = 6.dp, vertical = 2.dp)
                                    .clickable(
                                        actionRunCallback<ToggleTodoWidgetAction>(
                                            actionParametersOf(PARAM_TODO_ID to todo.todoId)
                                        )
                                    ),
                            ) {
                                Text("✓", style = TextStyle(color = TxtOk, fontSize = 10.sp, fontWeight = FontWeight.Bold))
                            }
                            Spacer(modifier = GlanceModifier.width(7.dp))
                            Text(
                                text = todo.title,
                                style = TextStyle(color = TxtLight, fontSize = 11.sp),
                                maxLines = 1,
                                modifier = GlanceModifier
                                    .defaultWeight()
                                    .clickable(actionStartActivity(launchIntent("agenda"))),
                            )
                        }
                    }
                }
            }
        }
    }
}
