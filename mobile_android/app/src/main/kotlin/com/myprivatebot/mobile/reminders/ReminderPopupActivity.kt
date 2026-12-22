package com.myprivatebot.mobile.reminders

import android.content.Context
import android.content.Intent
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.appwidget.updateAll
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.ui.BrandAvatar
import com.myprivatebot.mobile.ui.theme.YunoMobileTheme
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

class ReminderPopupActivity : ComponentActivity() {
    companion object {
        const val EXTRA_REMINDER_ID = "popup_reminder_id"
        const val EXTRA_NOTIF_ID = "popup_notif_id"
        const val EXTRA_TITLE = "popup_title"
        const val EXTRA_BODY = "popup_body"

        fun createIntent(
            context: Context,
            reminderId: Int,
            notifId: Int,
            title: String,
            body: String,
        ): Intent = Intent(context, ReminderPopupActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            putExtra(EXTRA_REMINDER_ID, reminderId)
            putExtra(EXTRA_NOTIF_ID, notifId)
            putExtra(EXTRA_TITLE, title)
            putExtra(EXTRA_BODY, body)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
            setShowWhenLocked(true)
            setTurnScreenOn(true)
        }
        renderIntent(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        renderIntent(intent)
    }

    private fun renderIntent(intent: Intent) {
        val reminderId = intent.getIntExtra(EXTRA_REMINDER_ID, 0)
        val notifId = intent.getIntExtra(EXTRA_NOTIF_ID, 0)
        val prefs = PrefsStore(this)
        val brand = LauncherBrandingManager.resolveDisplayBrand(prefs)
        val title = intent.getStringExtra(EXTRA_TITLE)?.ifBlank { brand } ?: brand
        val body = intent.getStringExtra(EXTRA_BODY).orEmpty()

        setContent {
            val dark = when (prefs.themeMode) {
                "light" -> false
                "system" -> isSystemInDarkTheme()
                else -> true
            }
            YunoMobileTheme(darkTheme = dark) {
                ReminderFlashCardScreen(
                    prefs = prefs,
                    brandTitle = brand,
                    title = title,
                    body = body,
                    reminderId = reminderId,
                    onDone = {
                        ReminderAudioController.stop()
                        YunoAlerts.dismissNotification(this, notifId)
                        if (reminderId > 0) {
                            kotlinx.coroutines.CoroutineScope(Dispatchers.IO).launch {
                                runCatching {
                                    YunoApiClient.markAgendaDone(prefs.serverUrl, prefs.bearerToken, reminderId)
                                    val st = YunoApiClient.fetchState(prefs.serverUrl, prefs.bearerToken)
                                    prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                    ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
                                    YunoGlanceWidget().updateAll(applicationContext)
                                }
                            }
                        }
                        finish()
                    },
                    onSnooze = {
                        ReminderAudioController.stop()
                        YunoAlerts.dismissNotification(this, notifId)
                        if (reminderId > 0) {
                            kotlinx.coroutines.CoroutineScope(Dispatchers.IO).launch {
                                runCatching {
                                    YunoApiClient.snoozeAgenda(prefs.serverUrl, prefs.bearerToken, reminderId, "15m")
                                    val st = YunoApiClient.fetchState(prefs.serverUrl, prefs.bearerToken)
                                    prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                    ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
                                    YunoGlanceWidget().updateAll(applicationContext)
                                }
                            }
                        }
                        finish()
                    },
                    onDismiss = {
                        ReminderAudioController.stop()
                        YunoAlerts.dismissNotification(this, notifId)
                        finish()
                    },
                )
            }
        }
    }

    override fun onDestroy() {
        ReminderAudioController.stop()
        super.onDestroy()
    }
}

@Composable
private fun ReminderFlashCardScreen(
    prefs: PrefsStore,
    brandTitle: String,
    title: String,
    body: String,
    reminderId: Int,
    onDone: () -> Unit,
    onSnooze: () -> Unit,
    onDismiss: () -> Unit,
) {
    val wallPath = remember { prefs.customWallpaperPath }
    val wallBitmap = com.myprivatebot.mobile.ui.rememberSampledBitmap(wallPath, 1080)
    val nowClock = remember {
        SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
    }
    val scope = rememberCoroutineScope()
    val maxCardHeight = (LocalConfiguration.current.screenHeightDp * 0.84f).coerceAtLeast(320f).dp

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0x99060405))
            .systemBarsPadding()
            .padding(horizontal = 20.dp, vertical = 20.dp),
        contentAlignment = Alignment.Center,
    ) {
        // Flash SMS-style Rounded Rectangle Card with Blurred Wallpaper inside
        Box(
            modifier = Modifier
                .widthIn(max = 420.dp)
                .heightIn(max = maxCardHeight)
                .fillMaxWidth()
                .clip(RoundedCornerShape(26.dp))
                .border(1.dp, Color(0x5506B6D4), RoundedCornerShape(26.dp))
                .background(Color(0xEB121A23)),
        ) {
            if (wallBitmap != null) {
                Image(
                    bitmap = wallBitmap,
                    contentDescription = null,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .matchParentSize()
                        .blur(20.dp),
                )
                Box(
                    modifier = Modifier
                        .matchParentSize()
                        .background(Color(0xBF0B1117)),
                )
            }

            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(20.dp),
                verticalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    BrandAvatar(
                        presetKey = prefs.launcherPreset,
                        customAvatarPath = prefs.customAvatarPath,
                        size = 40.dp,
                    )
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = brandTitle,
                            fontSize = 15.5.sp,
                            fontWeight = FontWeight.Bold,
                            color = Color(0xFFF1F5F9),
                        )
                        Text(
                            text = "PENGINGAT • $nowClock",
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium,
                            color = Color(0xFF22D3EE),
                        )
                    }
                    Surface(
                        color = Color(0x3334D399),
                        shape = RoundedCornerShape(999.dp),
                    ) {
                        Text(
                            text = if (reminderId > 0) "#$reminderId" else "ALERT",
                            color = Color(0xFF34D399),
                            fontSize = 10.5.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp),
                        )
                    }
                    TextButton(onClick = onDismiss) {
                        Text("✕", color = Color(0xFF94A3B8), fontSize = 15.sp, fontWeight = FontWeight.Bold)
                    }
                }

                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f, fill = false)
                        .clip(RoundedCornerShape(16.dp))
                        .background(Color(0x5518222E), RoundedCornerShape(16.dp))
                        .border(1.dp, Color(0x2806B6D4), RoundedCornerShape(16.dp))
                        .padding(14.dp),
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .verticalScroll(rememberScrollState()),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        if (title.isNotBlank() && title != brandTitle) {
                            Text(
                                text = title,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = Color(0xFF22D3EE),
                            )
                        }
                        Text(
                            text = body.ifBlank { title },
                            fontSize = 16.sp,
                            lineHeight = 22.5.sp,
                            fontWeight = FontWeight.Medium,
                            color = Color(0xFFFFFFFF),
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = { scope.launch { onDone() } },
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFF06B6D4),
                            contentColor = Color(0xFFFFFFFF),
                        ),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Selesai", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    }
                    if (reminderId > 0) {
                        OutlinedButton(
                            onClick = { scope.launch { onSnooze() } },
                            shape = RoundedCornerShape(14.dp),
                            modifier = Modifier.weight(1f),
                        ) {
                            Text("Snooze 15m", color = Color(0xFFF1F5F9), fontSize = 12.5.sp)
                        }
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                ) {
                    TextButton(onClick = onDismiss) {
                        Text("Tutup & Matikan Nada", color = Color(0xFF94A3B8), fontSize = 12.sp)
                    }
                }
            }
        }
    }
}
