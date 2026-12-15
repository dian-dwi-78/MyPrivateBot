package com.myprivatebot.mobile.reminders

import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.BitmapFactory
import android.graphics.PixelFormat
import android.os.Build
import android.os.Bundle
import android.os.IBinder
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.appwidget.updateAll
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistry
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import com.myprivatebot.mobile.MainActivity
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.ui.BrandAvatar
import com.myprivatebot.mobile.ui.theme.LocalYunoPalette
import com.myprivatebot.mobile.ui.theme.YunoMobileTheme
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

private class OverlayLifecycleOwner : LifecycleOwner, SavedStateRegistryOwner {
    private val lifecycleRegistry = LifecycleRegistry(this)
    private val savedStateController = SavedStateRegistryController.create(this)

    override val lifecycle: Lifecycle get() = lifecycleRegistry
    override val savedStateRegistry: SavedStateRegistry get() = savedStateController.savedStateRegistry

    fun onCreate() {
        savedStateController.performRestore(Bundle())
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_CREATE)
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_START)
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_RESUME)
    }

    fun onDestroy() {
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_PAUSE)
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_STOP)
        lifecycleRegistry.handleLifecycleEvent(Lifecycle.Event.ON_DESTROY)
    }
}

class ReminderOverlayService : Service() {
    private var wm: WindowManager? = null
    private var overlayView: ComposeView? = null
    private var lifecycleOwner: OverlayLifecycleOwner? = null

    companion object {
        private const val FG_ID = 7209

        fun show(
            context: Context,
            reminderId: Int,
            notifId: Int,
            title: String,
            body: String,
        ): Boolean {
            if (!Settings.canDrawOverlays(context)) return false
            val intent = Intent(context, ReminderOverlayService::class.java).apply {
                putExtra(ReminderPopupActivity.EXTRA_REMINDER_ID, reminderId)
                putExtra(ReminderPopupActivity.EXTRA_NOTIF_ID, notifId)
                putExtra(ReminderPopupActivity.EXTRA_TITLE, title)
                putExtra(ReminderPopupActivity.EXTRA_BODY, body)
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                try {
                    context.startForegroundService(intent)
                } catch (_: Throwable) {
                    return runCatching {
                        context.startService(intent)
                        true
                    }.getOrDefault(false)
                }
            } else {
                context.startService(intent)
            }
            return true
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        YunoAlerts.ensureChannels(this)
        val openPi = PendingIntent.getActivity(
            this,
            FG_ID,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notif = androidx.core.app.NotificationCompat.Builder(this, YunoAlerts.CHANNEL_PUSH_SERVICE)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle("Pop-up Pengingat Aktif")
            .setContentText(intent?.getStringExtra(ReminderPopupActivity.EXTRA_BODY).orEmpty())
            .setPriority(androidx.core.app.NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openPi)
            .build()

        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(FG_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
            } else {
                startForeground(FG_ID, notif)
            }
        }

        if (!Settings.canDrawOverlays(this)) {
            stopSelf()
            return START_NOT_STICKY
        }

        val reminderId = intent?.getIntExtra(ReminderPopupActivity.EXTRA_REMINDER_ID, 0) ?: 0
        val notifId = intent?.getIntExtra(ReminderPopupActivity.EXTRA_NOTIF_ID, 0) ?: 0
        val prefs = PrefsStore(this)
        val brand = LauncherBrandingManager.resolveDisplayBrand(prefs)
        val title = intent?.getStringExtra(ReminderPopupActivity.EXTRA_TITLE)?.ifBlank { brand } ?: brand
        val body = intent?.getStringExtra(ReminderPopupActivity.EXTRA_BODY).orEmpty()

        removeOverlay()
        val windowManager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        wm = windowManager
        val owner = OverlayLifecycleOwner().apply { onCreate() }
        lifecycleOwner = owner

        val view = ComposeView(this).apply {
            setViewTreeLifecycleOwner(owner)
            setViewTreeSavedStateRegistryOwner(owner)
            setContent {
                val dark = when (prefs.themeMode) {
                    "light" -> false
                    "system" -> isSystemInDarkTheme()
                    else -> true
                }
                YunoMobileTheme(darkTheme = dark) {
                    OverlayFlashSmsCard(
                        prefs = prefs,
                        brandTitle = brand,
                        title = title,
                        body = body,
                        reminderId = reminderId,
                        onDone = {
                            ReminderAudioController.stop()
                            YunoAlerts.dismissNotification(applicationContext, notifId)
                            if (reminderId > 0) {
                                CoroutineScope(Dispatchers.IO).launch {
                                    runCatching {
                                        YunoApiClient.markAgendaDone(prefs.serverUrl, prefs.bearerToken, reminderId)
                                        val st = YunoApiClient.fetchState(prefs.serverUrl, prefs.bearerToken)
                                        prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                        ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
                                        YunoGlanceWidget().updateAll(applicationContext)
                                    }
                                }
                            }
                            stopSelf()
                        },
                        onSnooze = {
                            ReminderAudioController.stop()
                            YunoAlerts.dismissNotification(applicationContext, notifId)
                            if (reminderId > 0) {
                                CoroutineScope(Dispatchers.IO).launch {
                                    runCatching {
                                        YunoApiClient.snoozeAgenda(prefs.serverUrl, prefs.bearerToken, reminderId, "15m")
                                        val st = YunoApiClient.fetchState(prefs.serverUrl, prefs.bearerToken)
                                        prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                        ReminderAlarmScheduler.syncAlarms(applicationContext, st.upcomingSchedules)
                                        YunoGlanceWidget().updateAll(applicationContext)
                                    }
                                }
                            }
                            stopSelf()
                        },
                        onDismiss = {
                            ReminderAudioController.stop()
                            YunoAlerts.dismissNotification(applicationContext, notifId)
                            stopSelf()
                        },
                    )
                }
            }
        }
        overlayView = view

        val lp = WindowManager.LayoutParams(
            WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
            } else {
                @Suppress("DEPRECATION")
                WindowManager.LayoutParams.TYPE_PHONE
            },
            WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or
                WindowManager.LayoutParams.FLAG_DIM_BEHIND,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.CENTER
            dimAmount = 0.60f
        }

        try {
            windowManager.addView(view, lp)
        } catch (_: Throwable) {
            removeOverlay()
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun removeOverlay() {
        val v = overlayView
        overlayView = null
        if (v != null) {
            runCatching { wm?.removeView(v) }
        }
        lifecycleOwner?.onDestroy()
        lifecycleOwner = null
    }

    override fun onDestroy() {
        removeOverlay()
        super.onDestroy()
    }
}

@Composable
private fun OverlayFlashSmsCard(
    prefs: PrefsStore,
    brandTitle: String,
    title: String,
    body: String,
    reminderId: Int,
    onDone: () -> Unit,
    onSnooze: () -> Unit,
    onDismiss: () -> Unit,
) {
    val pal = LocalYunoPalette.current
    val wallPath = remember { prefs.customWallpaperPath }
    val wallBitmap = remember(wallPath) {
        if (wallPath.isNotBlank() && File(wallPath).isFile) {
            runCatching { BitmapFactory.decodeFile(wallPath)?.asImageBitmap() }.getOrNull()
        } else {
            null
        }
    }
    val nowClock = remember { SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date()) }

    Box(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 22.dp),
        contentAlignment = Alignment.Center,
    ) {
        Box(
            modifier = Modifier
                .widthIn(max = 420.dp)
                .fillMaxWidth()
                .clip(RoundedCornerShape(26.dp))
                .border(1.dp, pal.border, RoundedCornerShape(26.dp))
                .background(pal.cardBg),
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
                        .background(pal.bg.copy(alpha = 0.78f)),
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
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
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
                            color = pal.textPrimary,
                        )
                        Text(
                            text = "PENGINGAT • $nowClock",
                            fontSize = 11.sp,
                            fontWeight = FontWeight.Medium,
                            color = pal.accent,
                        )
                    }
                    Surface(
                        color = pal.okText.copy(alpha = 0.16f),
                        shape = RoundedCornerShape(999.dp),
                    ) {
                        Text(
                            text = if (reminderId > 0) "#$reminderId" else "ALERT",
                            color = pal.okText,
                            fontSize = 10.5.sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(horizontal = 9.dp, vertical = 3.dp),
                        )
                    }
                }

                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(16.dp))
                        .background(pal.cardAltBg.copy(alpha = 0.88f))
                        .border(1.dp, pal.border, RoundedCornerShape(16.dp))
                        .padding(14.dp),
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (title.isNotBlank() && title != brandTitle) {
                            Text(
                                text = title,
                                fontSize = 13.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = pal.accent,
                            )
                        }
                        Text(
                            text = body.ifBlank { title },
                            fontSize = 17.sp,
                            lineHeight = 23.sp,
                            fontWeight = FontWeight.Medium,
                            color = pal.textPrimary,
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = onDone,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Color(0xFF10B981),
                            contentColor = Color(0xFF042117),
                        ),
                        shape = RoundedCornerShape(14.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Selesai", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    }
                    if (reminderId > 0) {
                        OutlinedButton(
                            onClick = onSnooze,
                            shape = RoundedCornerShape(14.dp),
                            modifier = Modifier.weight(1f),
                        ) {
                            Text("Snooze 15m", color = pal.textPrimary, fontSize = 12.5.sp)
                        }
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.End,
                ) {
                    TextButton(onClick = onDismiss) {
                        Text("Tutup & Matikan Nada", color = pal.textSecondary, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}
