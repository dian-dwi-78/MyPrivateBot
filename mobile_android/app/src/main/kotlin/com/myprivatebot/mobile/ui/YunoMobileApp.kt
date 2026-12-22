package com.myprivatebot.mobile.ui

import android.Manifest
import android.app.Activity
import android.app.AlarmManager
import android.app.DatePickerDialog
import android.app.NotificationManager
import android.app.TimePickerDialog
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.BitmapFactory
import android.media.RingtoneManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.speech.tts.TextToSpeech
import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.glance.appwidget.updateAll
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.myprivatebot.mobile.R
import com.myprivatebot.mobile.SharedIncomingPayload
import com.myprivatebot.mobile.audio.VoiceRecorderHelper
import com.myprivatebot.mobile.branding.LauncherBrandingManager
import com.myprivatebot.mobile.data.AgendaData
import com.myprivatebot.mobile.data.AppReleaseInfo
import com.myprivatebot.mobile.data.AppUpdater
import com.myprivatebot.mobile.data.ApprovalItem
import com.myprivatebot.mobile.data.AutomationRuleItem
import com.myprivatebot.mobile.data.ClipboardSyncItem
import com.myprivatebot.mobile.data.FeatureSettings
import com.myprivatebot.mobile.data.FinanceSummaryData
import com.myprivatebot.mobile.data.LocalChatMsg
import com.myprivatebot.mobile.data.MobileStateResponse
import com.myprivatebot.mobile.data.NotifItem
import com.myprivatebot.mobile.data.PersonaOption
import com.myprivatebot.mobile.data.PrefsStore
import com.myprivatebot.mobile.data.ProactiveRuleItem
import com.myprivatebot.mobile.data.MediaCardData
import com.myprivatebot.mobile.data.MediaDownloadResult
import com.myprivatebot.mobile.data.ProactiveSettingsData
import com.myprivatebot.mobile.data.PushConfigData
import com.myprivatebot.mobile.data.TodoItem
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.data.YunoApiClient.toCachedWidgetState
import com.myprivatebot.mobile.notifications.YunoAlerts
import com.myprivatebot.mobile.reminders.ReminderAlarmScheduler
import com.myprivatebot.mobile.reminders.ReminderAudioController
import com.myprivatebot.mobile.reminders.ReminderOverlayService
import com.myprivatebot.mobile.reminders.ReminderPopupActivity
import com.myprivatebot.mobile.sync.YunoPushService
import com.myprivatebot.mobile.ui.theme.LocalYunoPalette
import com.myprivatebot.mobile.ui.theme.YunoPalette
import com.myprivatebot.mobile.widget.YunoGlanceWidget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

data class InstalledAppEntry(
    val packageName: String,
    val label: String,
)

private fun copyToSystemClipboard(context: Context, label: String, text: String) {
    val cm = context.getSystemService(ClipboardManager::class.java)
    cm?.setPrimaryClip(ClipData.newPlainText(label, text))
}

private fun decodeSampledBitmap(path: String, maxDim: Int): ImageBitmap? {
    if (path.isBlank()) return null
    val f = File(path)
    if (!f.isFile) return null
    return runCatching {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(path, bounds)
        var inSample = 1
        val maxSide = maxOf(bounds.outWidth, bounds.outHeight)
        if (maxSide > maxDim && maxDim > 0) {
            while ((maxSide / (inSample * 2)) >= maxDim) {
                inSample *= 2
            }
        }
        val opts = BitmapFactory.Options().apply { inSampleSize = inSample }
        BitmapFactory.decodeFile(path, opts)?.asImageBitmap()
    }.getOrNull()
}

@Composable
internal fun rememberSampledBitmap(path: String, maxDim: Int): ImageBitmap? {
    val state by produceState<ImageBitmap?>(initialValue = null, key1 = path, key2 = maxDim) {
        value = if (path.isBlank()) null else withContext(Dispatchers.IO) { decodeSampledBitmap(path, maxDim) }
    }
    return state
}

@Composable
internal fun BrandAvatar(
    presetKey: String,
    customAvatarPath: String,
    size: Dp,
) {
    val customBitmap = rememberSampledBitmap(customAvatarPath, 256)
    val pal = LocalYunoPalette.current
    Box(
        modifier = Modifier
            .size(size)
            .clip(CircleShape)
            .background(if (presetKey == "assistant") pal.cardAltBg else pal.accent)
            .border(1.dp, pal.border, CircleShape),
        contentAlignment = Alignment.Center,
    ) {
        when {
            customBitmap != null -> Image(
                bitmap = customBitmap,
                contentDescription = "Avatar",
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
            presetKey == "assistant" -> Image(
                painter = painterResource(R.drawable.ic_mono_cli),
                contentDescription = "Assistant",
                contentScale = ContentScale.Fit,
                modifier = Modifier.size(size * 0.92f),
            )
            else -> Image(
                painter = painterResource(R.drawable.ic_fg_mpb_star),
                contentDescription = "MyPrivateBot",
                contentScale = ContentScale.Crop,
                modifier = Modifier.size(size * 1.15f),
            )
        }
    }
}

@Composable
private fun CompactPillChip(
    label: String,
    textColor: Color? = null,
    dotColor: Color? = null,
    highlighted: Boolean = false,
    onClick: () -> Unit,
) {
    val pal = LocalYunoPalette.current
    val shape = RoundedCornerShape(999.dp)
    Box(
        modifier = Modifier
            .clip(shape)
            .background(if (highlighted) pal.cardAltBg else pal.chipBg)
            .border(1.dp, pal.border, shape)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            if (dotColor != null) {
                Box(
                    modifier = Modifier
                        .size(6.dp)
                        .clip(CircleShape)
                        .background(dotColor),
                )
            }
            Text(
                text = label,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Medium,
                color = textColor ?: pal.textPrimary,
            )
        }
    }
}

@Composable
private fun SegmentedPillButton(
    label: String,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val pal = LocalYunoPalette.current
    val shape = RoundedCornerShape(999.dp)
    Box(
        modifier = modifier
            .clip(shape)
            .background(if (selected) pal.chipSelectedBg else pal.chipBg)
            .border(1.dp, if (selected) pal.chipSelectedBg else pal.border, shape)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            color = if (selected) pal.onAccent else pal.textPrimary,
            maxLines = 1,
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun YunoMobileApp(
    initialAction: String?,
    sharedPayload: SharedIncomingPayload? = null,
    onConsumeShared: () -> Unit = {},
    themeMode: String = "dark",
    onThemeModeChanged: (String) -> Unit = {},
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val prefs = remember { PrefsStore(context) }
    val recorder = remember { VoiceRecorderHelper(context) }

    var ttsReady by remember { mutableStateOf(false) }
    val tts = remember {
        var engine: TextToSpeech? = null
        engine = TextToSpeech(context) { status ->
            if (status == TextToSpeech.SUCCESS) {
                engine?.language = Locale.forLanguageTag("id-ID")
                ttsReady = true
            }
        }
        engine
    }
    DisposableEffect(Unit) {
        onDispose {
            try {
                tts.stop()
                tts.shutdown()
            } catch (_: Throwable) {
            }
        }
    }

    var selectedTab by remember {
        mutableIntStateOf(
            when (initialAction) {
                "notifs" -> 1
                "approvals" -> 2
                "finance", "agenda" -> 3
                "settings" -> 4
                else -> 0
            }
        )
    }

    var serverUrl by remember { mutableStateOf(prefs.serverUrl) }
    var token by remember { mutableStateOf(prefs.bearerToken) }
    var launcherPreset by remember { mutableStateOf(prefs.launcherPreset) }
    var brandTitle by remember { mutableStateOf(LauncherBrandingManager.resolveDisplayBrand(prefs)) }
    var customAvatarPath by remember { mutableStateOf(prefs.customAvatarPath) }
    var wallpaperPath by remember { mutableStateOf(prefs.customWallpaperPath) }
    var wallpaperBlurDp by remember { mutableStateOf(prefs.wallpaperBlurDp) }
    var wallpaperDimAlpha by remember { mutableStateOf(prefs.wallpaperDimAlpha) }
    var showSetupGuide by remember { mutableStateOf(!prefs.onboardingCompleted) }

    var state by remember { mutableStateOf<MobileStateResponse?>(null) }
    var statusBanner by remember { mutableStateOf("") }
    var chatMessages by remember {
        mutableStateOf(
            prefs.loadChatHistory().let { cached ->
                val activeSlug = prefs.getCachedWidgetState().activePersonaSlug
                val clr = prefs.getChatClearBeforeId(activeSlug)
                cached.filter { it.id <= 0L || it.id > clr }
            }
        )
    }
    var latestRemoteMsgId by remember { mutableStateOf(0L) }
    var oldestChatMsgId by remember { mutableStateOf(0L) }
    var hasOlderChatHistory by remember { mutableStateOf(false) }
    var isLoadingOlderChat by remember { mutableStateOf(false) }
    var draftChatInput by remember { mutableStateOf("") }

    var pendingImageB64 by remember { mutableStateOf<String?>(null) }
    var pendingImageMime by remember { mutableStateOf("image/jpeg") }

    var isRecording by remember { mutableStateOf(false) }
    var recordingSec by remember { mutableIntStateOf(0) }
    var pendingAudioB64 by remember { mutableStateOf<String?>(null) }
    var pendingAudioSec by remember { mutableIntStateOf(0) }

    var approvals by remember { mutableStateOf<List<ApprovalItem>>(emptyList()) }
    var phoneNotifs by remember { mutableStateOf<List<NotifItem>>(emptyList()) }
    var onlyImpFilter by remember { mutableStateOf(false) }
    var financeData by remember { mutableStateOf<FinanceSummaryData?>(null) }
    var agendaData by remember { mutableStateOf<AgendaData?>(null) }
    var proactiveRules by remember { mutableStateOf<List<ProactiveRuleItem>>(emptyList()) }
    var proactiveSettings by remember { mutableStateOf(ProactiveSettingsData()) }
    var hasHiddenChatHistory by remember { mutableStateOf(false) }
    var todosList by remember { mutableStateOf<List<TodoItem>>(emptyList()) }
    var pushConfig by remember { mutableStateOf<PushConfigData?>(null) }
    var clipboardEnabled by remember { mutableStateOf(true) }
    var clipboardLimit by remember { mutableIntStateOf(50) }
    var clipboardItems by remember { mutableStateOf<List<ClipboardSyncItem>>(emptyList()) }
    var automationsEnabled by remember { mutableStateOf(true) }
    var automationRules by remember { mutableStateOf<List<AutomationRuleItem>>(emptyList()) }
    var featureSettings by remember { mutableStateOf(FeatureSettings()) }
    var markdownEnabled by remember { mutableStateOf(prefs.markdownEnabled) }
    var activeMediaCard by remember { mutableStateOf<MediaCardData?>(null) }
    var mediaDlBusy by remember { mutableStateOf(false) }
    var mediaDlError by remember { mutableStateOf("") }
    var mediaDlResult by remember { mutableStateOf<MediaDownloadResult?>(null) }
    var isSending by remember { mutableStateOf(false) }

    var notifAccessGranted by remember { mutableStateOf(YunoAlerts.isNotificationListenerEnabled(context)) }
    var postNotifGranted by remember { mutableStateOf(YunoAlerts.hasPostNotificationPermission(context)) }

    LaunchedEffect(isRecording) {
        if (isRecording) {
            recordingSec = 0
            while (isRecording) {
                delay(1000L)
                recordingSec += 1
            }
        }
    }

    val postNotifLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        postNotifGranted = ok
    }
    val photoPickerLauncher = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) {
            scope.launch(Dispatchers.IO) {
                try {
                    val mime = context.contentResolver.getType(uri) ?: "image/jpeg"
                    val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                    if (bytes != null && bytes.isNotEmpty() && bytes.size <= 6 * 1024 * 1024) {
                        val b64 = Base64.encodeToString(bytes, Base64.NO_WRAP)
                        withContext(Dispatchers.Main) {
                            pendingImageB64 = b64
                            pendingImageMime = mime
                            statusBanner = ""
                        }
                    } else {
                        withContext(Dispatchers.Main) {
                            statusBanner = "Gambar kosong atau > 6 MB."
                        }
                    }
                } catch (e: Exception) {
                    withContext(Dispatchers.Main) {
                        statusBanner = "Gagal membaca gambar: ${e.message}"
                    }
                }
            }
        }
    }
    val audioPermLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            if (recorder.startRecording()) {
                isRecording = true
                statusBanner = ""
            } else {
                statusBanner = "Gagal menyalakan mikrofon."
            }
        } else {
            statusBanner = "Izin mikrofon ditolak."
        }
    }

    val syncMutex = remember { Mutex() }
    var lastSyncAtMs by remember { mutableStateOf(0L) }

    suspend fun syncAll(force: Boolean = true) {
        val u = prefs.serverUrl
        val t = prefs.bearerToken
        if (u.isBlank() || t.isBlank()) {
            selectedTab = 4
            return
        }
        val nowMs = System.currentTimeMillis()
        if (!force && syncMutex.isLocked) return
        if (!force && (nowMs - lastSyncAtMs) < 4_000L) return

        syncMutex.lock()
        try {
            val prevSlug = (state?.activePersonaSlug ?: prefs.getCachedWidgetState().activePersonaSlug).lowercase()
            val st = YunoApiClient.fetchState(u, t)
            state = st
            prefs.saveCachedWidgetState(st.toCachedWidgetState())

            coroutineScope {
                val histDef = async { runCatching { YunoApiClient.fetchHistoryPage(u, t, 40) }.getOrNull() }
                val wmDef = async { runCatching { YunoApiClient.fetchClearWatermarks(u, t) }.getOrNull() }
                val aprDef = async { runCatching { YunoApiClient.listApprovals(u, t, "pending") }.getOrNull() }
                val notifDef = async { runCatching { YunoApiClient.fetchNotificationsSummary(u, t, onlyImpFilter) }.getOrNull() }
                val finDef = async { runCatching { YunoApiClient.fetchFinanceSummary(u, t) }.getOrNull() }
                val agDef = async { runCatching { YunoApiClient.fetchAgenda(u, t) }.getOrNull() }
                val proRulesDef = async { runCatching { YunoApiClient.fetchProactiveRules(u, t) }.getOrNull() }
                val proSetDef = async { runCatching { YunoApiClient.fetchProactiveSettings(u, t) }.getOrNull() }
                val todosDef = async { runCatching { YunoApiClient.fetchTodos(u, t, true) }.getOrNull() }
                val pushDef = async { runCatching { YunoApiClient.fetchPushConfig(u, t) }.getOrNull() }
                val clipDef = async { runCatching { YunoApiClient.fetchClipboardResponse(u, t, 15) }.getOrNull() }
                val autoDef = async { runCatching { YunoApiClient.fetchAutomationsResponse(u, t) }.getOrNull() }
                val featDef = async { runCatching { YunoApiClient.fetchFeatureSettings(u, t) }.getOrNull() }

                val remotePage = histDef.await()
                val remoteWms = wmDef.await()
                if (remotePage != null) {
                    val remoteHist = remotePage.messages
                    val maxId = maxOf(remotePage.latestMsgId, remoteHist.maxOfOrNull { it.id } ?: 0L)
                    if (maxId > latestRemoteMsgId) latestRemoteMsgId = maxId
                    val clearBefore = if (remoteWms != null) {
                        val rw = remoteWms[st.activePersonaSlug.lowercase()] ?: 0L
                        prefs.setChatClearBeforeId(st.activePersonaSlug, rw)
                        rw
                    } else {
                        prefs.getChatClearBeforeId(st.activePersonaSlug)
                    }
                    hasHiddenChatHistory = clearBefore > 0L
                    val visible = remoteHist.filter { it.id <= 0L || it.id > clearBefore }
                    val existingOlder = if (prevSlug == st.activePersonaSlug.lowercase() && remotePage.oldestMsgId > 0L) {
                        chatMessages.filter { it.id > 0L && it.id > clearBefore && it.id < remotePage.oldestMsgId }
                    } else {
                        emptyList()
                    }
                    val ephemeralTail = if (prevSlug == st.activePersonaSlug.lowercase()) {
                        chatMessages.filter { it.id < 0L }
                    } else {
                        emptyList()
                    }
                    val merged = existingOlder + visible + ephemeralTail
                    chatMessages = merged
                    prefs.saveChatHistory(merged)
                    if (existingOlder.isEmpty()) {
                        oldestChatMsgId = remotePage.oldestMsgId
                        hasOlderChatHistory = remotePage.hasOlder &&
                            remotePage.oldestMsgId > 0L &&
                            (clearBefore <= 0L || remotePage.oldestMsgId > clearBefore + 1L)
                    } else {
                        val curMin = existingOlder.minOfOrNull { it.id } ?: remotePage.oldestMsgId
                        if (curMin < oldestChatMsgId || oldestChatMsgId <= 0L) {
                            oldestChatMsgId = curMin
                        }
                    }
                }

                aprDef.await()?.let { approvals = it }
                notifDef.await()?.let { phoneNotifs = it }
                finDef.await()?.let { financeData = it }
                agDef.await()?.let { agendaData = it }
                proRulesDef.await()?.let { proactiveRules = it }
                proSetDef.await()?.let { proactiveSettings = it }
                todosDef.await()?.let { todosList = it }
                pushDef.await()?.let { pushConfig = it }
                featDef.await()?.let { fs ->
                    featureSettings = fs
                    clipboardEnabled = fs.clipboardSyncEnabled
                    clipboardLimit = fs.clipboardHistoryLimit
                    automationsEnabled = fs.automationsEnabled
                }
                clipDef.await()?.let { cRes ->
                    clipboardEnabled = cRes.enabled
                    clipboardLimit = cRes.limit
                    clipboardItems = cRes.items
                    val top = cRes.items.firstOrNull()
                    if (top != null && cRes.enabled && prefs.autoClipboardSync && top.sourceDevice != "android" &&
                        top.contentHash.isNotBlank() && top.contentHash != prefs.lastSyncedClipboardHash
                    ) {
                        prefs.lastSyncedClipboardHash = top.contentHash
                        withContext(Dispatchers.Main) {
                            val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                            cm?.setPrimaryClip(ClipData.newPlainText("MyPrivateBot Clipboard", top.content))
                        }
                    }
                }
                autoDef.await()?.let { aRes ->
                    automationsEnabled = aRes.enabled
                    automationRules = aRes.rules
                }
            }

            ReminderAlarmScheduler.syncAlarms(context, agendaData?.schedules ?: st.upcomingSchedules)
            YunoPushService.syncServiceState(context)
            lastSyncAtMs = System.currentTimeMillis()
            statusBanner = ""
            runCatching { YunoGlanceWidget().updateAll(context) }
        } catch (e: Exception) {
            statusBanner = e.message ?: "Gagal terhubung ke server"
        } finally {
            syncMutex.unlock()
        }
    }

    fun loadOlderChatMessages() {
        if (isLoadingOlderChat || !hasOlderChatHistory || oldestChatMsgId <= 0L) return
        val u = prefs.serverUrl
        val t = prefs.bearerToken
        if (u.isBlank() || t.isBlank()) return
        isLoadingOlderChat = true
        val targetSlug = (state?.activePersonaSlug ?: prefs.getCachedWidgetState().activePersonaSlug).lowercase()
        scope.launch {
            try {
                val page = YunoApiClient.fetchHistoryPage(u, t, limit = 40, beforeId = oldestChatMsgId)
                val clearBefore = prefs.getChatClearBeforeId(targetSlug)
                val visibleOlder = page.messages.filter { it.id <= 0L || it.id > clearBefore }
                val existingIds = chatMessages.asSequence().map { it.id }.filter { it > 0L }.toSet()
                val dedupedOlder = visibleOlder.filter { it.id <= 0L || it.id !in existingIds }
                if (dedupedOlder.isNotEmpty()) {
                    chatMessages = dedupedOlder + chatMessages
                }
                val anyFilteredOut = visibleOlder.size < page.messages.size
                val nextOldest = if (page.oldestMsgId > 0L) page.oldestMsgId else oldestChatMsgId
                oldestChatMsgId = nextOldest
                hasOlderChatHistory = page.hasOlder && !anyFilteredOut && (clearBefore <= 0L || nextOldest > clearBefore + 1L)
            } catch (e: Exception) {
                statusBanner = e.message ?: "Gagal memuat pesan lebih lama"
            } finally {
                isLoadingOlderChat = false
            }
        }
    }

    fun speakIfEnabled(text: String, hadVoice: Boolean) {
        if (hadVoice && prefs.voiceTtsAutoSpeak && ttsReady && text.isNotBlank()) {
            tts.speak(text.take(600), TextToSpeech.QUEUE_FLUSH, null, "yuno_tts_${System.currentTimeMillis()}")
        }
    }

    fun sendComposerMessage(
        promptOverride: String? = null,
    ) {
        if (isSending || isRecording) return
        val clean = (promptOverride ?: draftChatInput).trim()
        val imgB64 = pendingImageB64
        val imgMime = pendingImageMime
        val audB64 = pendingAudioB64
        val hasAudio = !audB64.isNullOrBlank()
        val hasImage = !imgB64.isNullOrBlank()
        if (clean.isBlank() && !hasImage && !hasAudio) return

        val u = prefs.serverUrl
        val t = prefs.bearerToken
        if (u.isBlank() || t.isBlank()) {
            selectedTab = 4
            return
        }

        val displayUser = buildString {
            if (hasImage) append("[Gambar] ")
            if (hasAudio) append("[Voice Note] ")
            append(
                clean.ifBlank {
                    when {
                        hasAudio -> "Pesan suara"
                        hasImage -> "Lihat gambar ini"
                        else -> ""
                    }
                }
            )
        }
        val nextMsgs = chatMessages + LocalChatMsg("user", displayUser)
        chatMessages = nextMsgs
        prefs.saveChatHistory(nextMsgs)

        if (promptOverride == null) draftChatInput = ""
        pendingImageB64 = null
        pendingAudioB64 = null
        pendingAudioSec = 0
        isSending = true

        scope.launch {
            try {
                val prefMode = state?.replyMode?.takeIf { it == "short" || it == "detailed" }?.uppercase()
                val res = YunoApiClient.sendChat(
                    baseUrl = u,
                    token = t,
                    text = clean,
                    mode = prefMode,
                    imageB64 = imgB64,
                    imageMime = imgMime,
                    audioB64 = audB64,
                    audioMime = "audio/mp4",
                )
                val cmdWord = clean.trim().let { raw ->
                    Regex("^(?:[^a-zA-Z0-9\\s]+|[a-zA-Z0-9_]+!)\\s*([a-zA-Z0-9_]+)").find(raw)
                        ?.groupValues?.getOrNull(1)?.lowercase()
                }
                val isEphemeralReply = res.mode in setOf("FINANCE_REDACTED", "SLEEP", "ERROR", "MEDIA_CARD", "MEDIA_READY") ||
                    cmdWord in setOf("claim", "pair", "reset", "money", "keuangan", "income", "expense", "transfer", "video")
                if (res.mediaCard != null) {
                    activeMediaCard = res.mediaCard
                    mediaDlResult = res.mediaCard.downloadResult
                    mediaDlError = ""
                    mediaDlBusy = false
                }
                val updated = if (isEphemeralReply) {
                    val negBase = -System.currentTimeMillis()
                    val baseWithNegUser = if (chatMessages.lastOrNull()?.role == "user" && chatMessages.lastOrNull()?.id == 0L) {
                        chatMessages.dropLast(1) + chatMessages.last().copy(id = negBase)
                    } else {
                        chatMessages
                    }
                    baseWithNegUser + LocalChatMsg("model", res.reply, id = negBase - 1L)
                } else {
                    chatMessages + LocalChatMsg("model", res.reply)
                }
                chatMessages = updated
                prefs.saveChatHistory(updated)
                speakIfEnabled(res.ttsText.ifBlank { res.reply }, hadVoice = hasAudio)
                statusBanner = ""
                syncAll()
            } catch (e: Exception) {
                val negBase = -System.currentTimeMillis()
                val baseWithNegUser = if (chatMessages.lastOrNull()?.role == "user" && chatMessages.lastOrNull()?.id == 0L) {
                    chatMessages.dropLast(1) + chatMessages.last().copy(id = negBase)
                } else {
                    chatMessages
                }
                val errMsgs = baseWithNegUser + LocalChatMsg("model", "[Error] ${e.message}", id = negBase - 1L)
                chatMessages = errMsgs
                prefs.saveChatHistory(errMsgs)
            } finally {
                isSending = false
            }
        }
    }

    /** Click 1 = Start recording. Click 2 = Stop recording & stage Voice Note (does NOT auto-send). */
    fun onVoiceMicClicked() {
        if (isRecording) {
            val capturedSec = recordingSec.coerceAtLeast(1)
            isRecording = false
            scope.launch {
                val b64 = withContext(Dispatchers.IO) { recorder.stopAndReadBase64() }
                if (b64.isNullOrBlank()) {
                    statusBanner = "Rekaman suara kosong atau gagal."
                } else {
                    pendingAudioB64 = b64
                    pendingAudioSec = capturedSec
                    statusBanner = ""
                }
            }
        } else {
            val granted = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
            if (granted) {
                if (recorder.startRecording()) {
                    isRecording = true
                    statusBanner = ""
                } else {
                    statusBanner = "Mikrofon gagal dijalankan."
                }
            } else {
                audioPermLauncher.launch(Manifest.permission.RECORD_AUDIO)
            }
        }
    }

    LaunchedEffect(sharedPayload?.seq) {
        if (sharedPayload != null) {
            selectedTab = 0
            if (sharedPayload.text.isNotBlank()) {
                draftChatInput = sharedPayload.text
            }
            if (!sharedPayload.imageB64.isNullOrBlank()) {
                pendingImageB64 = sharedPayload.imageB64
                pendingImageMime = sharedPayload.imageMime
            }
            statusBanner = "Konten diterima dari Share Sheet — siap dikirim."
            onConsumeShared()
        }
    }

    LaunchedEffect(initialAction) {
        when (initialAction) {
            "notifs" -> selectedTab = 1
            "approvals" -> selectedTab = 2
            "finance", "agenda" -> selectedTab = 3
            "settings" -> selectedTab = 4
            "chat", "voice" -> selectedTab = 0
        }
        notifAccessGranted = YunoAlerts.isNotificationListenerEnabled(context)
        postNotifGranted = YunoAlerts.hasPostNotificationPermission(context)
        if (!postNotifGranted && Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            postNotifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
        YunoPushService.syncServiceState(context)
        syncAll()
        if (initialAction == "voice" && prefs.bearerToken.isNotBlank() && !isRecording) {
            onVoiceMicClicked()
        }
    }

    val lifecycleOwner = LocalLifecycleOwner.current
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME && prefs.autoClipboardSync &&
                clipboardEnabled && prefs.serverUrl.isNotBlank() && prefs.bearerToken.isNotBlank()
            ) {
                runCatching {
                    val cm = context.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                    val clipText = cm?.primaryClip?.getItemAt(0)?.coerceToText(context)?.toString()?.trim().orEmpty()
                    if (clipText.length in 1..4000) {
                        val digest = MessageDigest.getInstance("SHA-256")
                            .digest(clipText.toByteArray(Charsets.UTF_8))
                            .joinToString("") { "%02x".format(it) }
                        if (digest != prefs.lastSyncedClipboardHash) {
                            prefs.lastSyncedClipboardHash = digest
                            scope.launch {
                                runCatching {
                                    YunoApiClient.pushClipboard(prefs.serverUrl, prefs.bearerToken, clipText, "android")
                                    val cRes = YunoApiClient.fetchClipboardResponse(prefs.serverUrl, prefs.bearerToken, 15)
                                    clipboardEnabled = cRes.enabled
                                    clipboardLimit = cRes.limit
                                    clipboardItems = cRes.items
                                }
                            }
                        }
                    }
                }
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    val pal = LocalYunoPalette.current
    val resolvedWidgetTheme = when (featureSettings.uiSandboxDefaultTheme) {
        "light" -> "light"
        "dark" -> "dark"
        else -> if (pal.isDark) "dark" else "light"
    }
    val currentSt = state
    val density = LocalDensity.current
    val imeVisible = WindowInsets.ime.getBottom(density) > WindowInsets.navigationBars.getBottom(density)
    val wallBitmap = rememberSampledBitmap(wallpaperPath, 1080)

    Box(modifier = Modifier.fillMaxSize().background(pal.bg)) {
        if (wallBitmap != null) {
            Image(
                bitmap = wallBitmap,
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier
                    .fillMaxSize()
                    .then(if (wallpaperBlurDp > 0.5f) Modifier.blur(wallpaperBlurDp.dp) else Modifier),
            )
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(pal.bg.copy(alpha = wallpaperDimAlpha)),
            )
        }

        val currentMedia = activeMediaCard
        if (currentMedia != null) {
            AlertDialog(
                onDismissRequest = { if (!mediaDlBusy) activeMediaCard = null },
                title = { Text(currentMedia.title, maxLines = 2) },
                text = {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            "${currentMedia.source} • ${currentMedia.durationLabel}${if (currentMedia.uploader.isNotBlank()) " • ${currentMedia.uploader}" else ""} • maks ${currentMedia.maxSizeMb} MB",
                            fontSize = 11.5.sp,
                            color = pal.textSecondary,
                        )
                        val dlRes = mediaDlResult
                        if (dlRes != null) {
                            Text("Siap diunduh: ${dlRes.filename} (${dlRes.sizeLabel})", fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                            Button(
                                onClick = {
                                    val base = prefs.serverUrl.trimEnd('/')
                                    val target = if (dlRes.downloadPath.startsWith("/")) "$base${dlRes.downloadPath}" else dlRes.downloadUrl
                                    runCatching {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(target)))
                                    }
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("Unduh File (${dlRes.sizeLabel})")
                            }
                            Text("Tautan aktif 30 menit lalu otomatis dihapus.", fontSize = 11.sp, color = pal.textSecondary)
                        } else {
                            if (mediaDlBusy) {
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                    CircularProgressIndicator(modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                                    Text("Mengunduh media di server...", fontSize = 12.sp)
                                }
                            }
                            if (mediaDlError.isNotBlank()) {
                                Text(mediaDlError, fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
                            }
                            currentMedia.options.forEach { opt ->
                                OutlinedButton(
                                    onClick = {
                                        mediaDlBusy = true
                                        mediaDlError = ""
                                        scope.launch {
                                            runCatching {
                                                YunoApiClient.downloadMediaJob(
                                                    prefs.serverUrl,
                                                    prefs.bearerToken,
                                                    currentMedia.mediaId,
                                                    opt.id,
                                                )
                                            }.onSuccess {
                                                mediaDlResult = it
                                                mediaDlBusy = false
                                            }.onFailure {
                                                mediaDlError = it.message ?: "Gagal mengunduh media."
                                                mediaDlBusy = false
                                            }
                                        }
                                    },
                                    enabled = !mediaDlBusy,
                                    modifier = Modifier.fillMaxWidth(),
                                ) {
                                    Text("${opt.label} (${opt.estSizeLabel})", fontSize = 12.5.sp)
                                }
                            }
                        }
                    }
                },
                confirmButton = {
                    TextButton(onClick = { activeMediaCard = null }, enabled = !mediaDlBusy) { Text("Tutup") }
                },
            )
        }

        Scaffold(
            topBar = {
                TopAppBar(
                    title = {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            BrandAvatar(presetKey = launcherPreset, customAvatarPath = customAvatarPath, size = 34.dp)
                            Column {
                                Text(
                                    text = brandTitle,
                                    fontSize = 16.5.sp,
                                    fontWeight = FontWeight.SemiBold,
                                    color = pal.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                val sub = when {
                                    currentSt != null -> "${currentSt.activePersonaName} • ${if (currentSt.sleepActive) "Sleep" else "Active"} • CPU ${currentSt.cpuPercent}%"
                                    token.isBlank() -> "Belum pairing • Ketuk Setup"
                                    else -> "Tailscale"
                                }
                                Text(text = sub, fontSize = 11.sp, color = pal.textSecondary)
                            }
                        }
                    },
                    actions = {
                        TextButton(onClick = { scope.launch { syncAll() } }) {
                            Text("Sync", color = pal.accent, fontSize = 12.sp)
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = if (wallBitmap != null) pal.barBgTranslucent else pal.barBg,
                        titleContentColor = pal.textPrimary,
                    ),
                )
            },
            bottomBar = {
                if (!imeVisible) {
                    val aprCnt = currentSt?.pendingApprovalsCount ?: approvals.size
                    val impCnt = phoneNotifs.count { it.isImportant && !it.surfacedToUser }
                    val navColors = NavigationBarItemDefaults.colors(
                        selectedIconColor = pal.textPrimary,
                        selectedTextColor = pal.accent,
                        unselectedIconColor = pal.textSecondary,
                        unselectedTextColor = pal.textSecondary,
                        indicatorColor = pal.cardAltBg,
                    )
                    NavigationBar(
                        containerColor = if (wallBitmap != null) pal.barBgTranslucent else pal.barBg,
                        tonalElevation = 0.dp,
                    ) {
                    NavigationBarItem(
                        selected = selectedTab == 0,
                        onClick = { selectedTab = 0 },
                        colors = navColors,
                        icon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_nav_chat),
                                contentDescription = "Chat",
                                modifier = Modifier.size(20.dp),
                            )
                        },
                        label = { Text("Chat", fontSize = 10.5.sp) },
                    )
                    NavigationBarItem(
                        selected = selectedTab == 1,
                        onClick = { selectedTab = 1; scope.launch { syncAll(force = false) } },
                        colors = navColors,
                        icon = {
                            BadgedBox(
                                badge = {
                                    if (impCnt > 0) {
                                        Badge(containerColor = Color(0xFFE11D48), contentColor = Color.White) {
                                            Text(impCnt.toString(), fontSize = 9.sp)
                                        }
                                    }
                                },
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_nav_bell),
                                    contentDescription = "Notif",
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        },
                        label = { Text("Notif", fontSize = 10.5.sp) },
                    )
                    NavigationBarItem(
                        selected = selectedTab == 2,
                        onClick = { selectedTab = 2; scope.launch { syncAll(force = false) } },
                        colors = navColors,
                        icon = {
                            BadgedBox(
                                badge = {
                                    if (aprCnt > 0) {
                                        Badge(containerColor = Color(0xFFF59E0B), contentColor = Color.Black) {
                                            Text(aprCnt.toString(), fontSize = 9.sp)
                                        }
                                    }
                                },
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_nav_shield),
                                    contentDescription = "Approve",
                                    modifier = Modifier.size(20.dp),
                                )
                            }
                        },
                        label = { Text("Approve", fontSize = 10.5.sp) },
                    )
                    NavigationBarItem(
                        selected = selectedTab == 3,
                        onClick = { selectedTab = 3; scope.launch { syncAll(force = false) } },
                        colors = navColors,
                        icon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_nav_wallet),
                                contentDescription = "Tugas & Fin",
                                modifier = Modifier.size(20.dp),
                            )
                        },
                        label = { Text("Tugas", fontSize = 10.5.sp) },
                    )
                    NavigationBarItem(
                        selected = selectedTab == 4,
                        onClick = {
                            notifAccessGranted = YunoAlerts.isNotificationListenerEnabled(context)
                            selectedTab = 4
                        },
                        colors = navColors,
                        icon = {
                            Icon(
                                painter = painterResource(R.drawable.ic_nav_tune),
                                contentDescription = "Setup",
                                modifier = Modifier.size(20.dp),
                            )
                        },
                        label = { Text("Setup", fontSize = 10.5.sp) },
                    )
                }
            }
        },
        containerColor = if (wallBitmap != null) Color.Transparent else pal.bg,
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .consumeWindowInsets(padding)
                .imePadding(),
        ) {
            if (statusBanner.isNotBlank()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(pal.dangerBg)
                        .padding(horizontal = 14.dp, vertical = 7.dp),
                ) {
                    Text(text = statusBanner, color = pal.dangerText, fontSize = 12.sp)
                }
            }

            when (selectedTab) {
                0 -> ChatTab(
                    brandTitle = brandTitle,
                    presetKey = launcherPreset,
                    customAvatarPath = customAvatarPath,
                    state = currentSt,
                    messages = chatMessages,
                    inputText = draftChatInput,
                    onInputChange = { draftChatInput = it },
                    hasPendingImage = !pendingImageB64.isNullOrBlank(),
                    onClearImage = { pendingImageB64 = null },
                    onPickImage = {
                        photoPickerLauncher.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                    },
                    isRecording = isRecording,
                    recordingSec = recordingSec,
                    hasPendingAudio = !pendingAudioB64.isNullOrBlank(),
                    pendingAudioSec = pendingAudioSec,
                    onClearAudio = { pendingAudioB64 = null; pendingAudioSec = 0 },
                    onToggleVoice = ::onVoiceMicClicked,
                    isSending = isSending,
                    imeVisible = imeVisible,
                    onToggleSleep = {
                        scope.launch {
                            runCatching {
                                val st = YunoApiClient.updateMode(prefs.serverUrl, prefs.bearerToken, "toggle_sleep")
                                state = st
                                prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                YunoGlanceWidget().updateAll(context)
                            }.onFailure { statusBanner = it.message.orEmpty() }
                        }
                    },
                    onCycleReplyMode = {
                        scope.launch {
                            runCatching {
                                val st = YunoApiClient.updateMode(prefs.serverUrl, prefs.bearerToken, "cycle_reply_mode")
                                state = st
                                prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                YunoGlanceWidget().updateAll(context)
                            }.onFailure { statusBanner = it.message.orEmpty() }
                        }
                    },
                    onSelectPersona = { slug ->
                        scope.launch {
                            runCatching {
                                val st = YunoApiClient.updateMode(prefs.serverUrl, prefs.bearerToken, "activate_persona", slug)
                                state = st
                                prefs.saveCachedWidgetState(st.toCachedWidgetState())
                                YunoGlanceWidget().updateAll(context)
                                syncAll()
                            }.onFailure { statusBanner = it.message.orEmpty() }
                        }
                    },
                    onSendQuickPrompt = { p -> sendComposerMessage(promptOverride = p) },
                    onSend = { sendComposerMessage() },
                    onOpenApprovals = { selectedTab = 2 },
                    hasHiddenHistory = hasHiddenChatHistory,
                    hasOlderHistory = hasOlderChatHistory,
                    isLoadingOlder = isLoadingOlderChat,
                    onLoadOlderHistory = { loadOlderChatMessages() },
                    markdownEnabled = markdownEnabled,
                    widgetTheme = resolvedWidgetTheme,
                    serverUrl = serverUrl,
                    bearerToken = token,
                    onClearChatDisplay = {
                        val activeSlug = currentSt?.activePersonaSlug ?: prefs.getCachedWidgetState().activePersonaSlug
                        val maxSeenId = maxOf(
                            latestRemoteMsgId,
                            chatMessages.maxOfOrNull { it.id } ?: 0L,
                        )
                        if (maxSeenId > 0L) {
                            prefs.setChatClearBeforeId(activeSlug, maxSeenId)
                            hasHiddenChatHistory = true
                            scope.launch {
                                runCatching { YunoApiClient.setClearWatermark(prefs.serverUrl, prefs.bearerToken, activeSlug, maxSeenId) }
                            }
                        }
                        chatMessages = emptyList()
                        oldestChatMsgId = 0L
                        hasOlderChatHistory = false
                        prefs.saveChatHistory(emptyList())
                        statusBanner = "Tampilan chat dibersihkan (database & memori tetap aman)."
                    },
                    onRestoreChatDisplay = {
                        val activeSlug = currentSt?.activePersonaSlug ?: prefs.getCachedWidgetState().activePersonaSlug
                        prefs.setChatClearBeforeId(activeSlug, 0L)
                        hasHiddenChatHistory = false
                        scope.launch {
                            runCatching { YunoApiClient.setClearWatermark(prefs.serverUrl, prefs.bearerToken, activeSlug, 0L) }
                            syncAll()
                            statusBanner = "Riwayat chat lama dipulihkan."
                        }
                    },
                )

                1 -> NotificationsTab(
                    notifAccessGranted = notifAccessGranted,
                    onlyImportant = onlyImpFilter,
                    notifs = phoneNotifs,
                    onToggleFilter = { imp -> onlyImpFilter = imp; scope.launch { syncAll() } },
                    onOpenListenerSettings = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
                    onAskAboutNotif = { item ->
                        selectedTab = 0
                        draftChatInput = "Notif dari ${item.appLabel} (${item.title}): \"${item.summary.ifBlank { item.body }}\". Tolong buatkan draf balasannya."
                    },
                    onAskYunoDigest = {
                        selectedTab = 0
                        sendComposerMessage("Tolong cek notifikasi HP terbaruku dan beritahu mana yang perlu kutindaklanjuti.")
                    },
                    onAckAll = {
                        val ids = phoneNotifs.map { it.notifId }.filter { it > 0L }
                        if (ids.isNotEmpty()) {
                            phoneNotifs = emptyList()
                            scope.launch {
                                runCatching {
                                    YunoApiClient.ackNotifications(prefs.serverUrl, prefs.bearerToken, ids)
                                    syncAll()
                                }.onFailure {
                                    statusBanner = it.message ?: "Gagal menandai notifikasi"
                                }
                            }
                        }
                    },
                )

                2 -> ApprovalsTab(
                    approvals = approvals,
                    onDecide = { apr, decision, totp ->
                        scope.launch {
                            runCatching {
                                val msg = YunoApiClient.decideApproval(prefs.serverUrl, prefs.bearerToken, apr.approvalId, decision, apr.payloadHash, totp)
                                statusBanner = msg
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal" }
                        }
                    },
                    onSaveEdit = { apr, to, cc, subj, body ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.editApprovalDraft(prefs.serverUrl, prefs.bearerToken, apr.approvalId, to, cc, subj, body)
                                statusBanner = "Draf diperbarui."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal edit" }
                        }
                    },
                )

                3 -> FinanceAndAgendaTab(
                    prefs = prefs,
                    initialSection = if (initialAction == "agenda") 1 else 0,
                    todos = todosList,
                    finance = financeData,
                    agenda = agendaData,
                    proactiveRules = proactiveRules,
                    proactiveSettings = proactiveSettings,
                    onUpdateProactiveSettings = { qEn, qStart, qEnd, qSleep ->
                        scope.launch {
                            runCatching {
                                proactiveSettings = YunoApiClient.updateProactiveSettings(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    qEn,
                                    qStart,
                                    qEnd,
                                    qSleep,
                                )
                                statusBanner = "Jam Tenang check-in AI tersimpan."
                            }.onFailure { statusBanner = it.message ?: "Gagal simpan Jam Tenang" }
                        }
                    },
                    onAddTodo = { title, prio ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.createTodo(prefs.serverUrl, prefs.bearerToken, title, prio)
                                statusBanner = "To-Do ditambahkan."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal tambah To-Do" }
                        }
                    },
                    onToggleTodo = { tid, done ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.toggleTodo(prefs.serverUrl, prefs.bearerToken, tid, done)
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal update To-Do" }
                        }
                    },
                    onDeleteTodo = { tid ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.deleteTodo(prefs.serverUrl, prefs.bearerToken, tid)
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal hapus To-Do" }
                        }
                    },
                    onCreateSchedule = { title, mode, kind, freq, startTime, anchorDate, weekdays ->
                        scope.launch {
                            runCatching {
                                val sum = YunoApiClient.createSchedule(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    title,
                                    mode,
                                    kind,
                                    freq,
                                    startTime,
                                    anchorDate,
                                    weekdays,
                                )
                                statusBanner = "Pengingat disimpan: $sum"
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal buat pengingat" }
                        }
                    },
                    onUpdateSchedule = { rid, title, kind, freq, startTime, anchorDate, weekdays ->
                        scope.launch {
                            runCatching {
                                val sum = YunoApiClient.updateSchedule(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    rid,
                                    title,
                                    kind,
                                    freq,
                                    startTime,
                                    anchorDate,
                                    weekdays,
                                )
                                statusBanner = "Pengingat diperbarui: $sum"
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal ubah pengingat" }
                        }
                    },
                    onToggleScheduleStatus = { rid, nextSt ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.setScheduleStatus(prefs.serverUrl, prefs.bearerToken, rid, nextSt)
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal ubah status jadwal" }
                        }
                    },
                    onDeleteSchedule = { rid ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.deleteSchedule(prefs.serverUrl, prefs.bearerToken, rid)
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal hapus jadwal" }
                        }
                    },
                    onRecordTxn = { kind, amt, accId, toAccId, catId, note ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.recordFinanceTransaction(prefs.serverUrl, prefs.bearerToken, kind, amt, accId, toAccId, catId, note)
                                statusBanner = "Transaksi tersimpan ke ledger."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal catat transaksi" }
                        }
                    },
                    onDoneAgenda = { rid ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.markAgendaDone(prefs.serverUrl, prefs.bearerToken, rid)
                                statusBanner = "Agenda ditandai selesai."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal" }
                        }
                    },
                    onSnoozeAgenda = { rid ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.snoozeAgenda(prefs.serverUrl, prefs.bearerToken, rid, "15m")
                                statusBanner = "Agenda di-snooze 15 menit."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal" }
                        }
                    },
                    onCreateProactiveRule = { name, popupTitle, triggerType, timeHhmm, weekdays, idleHours, contextPrompt, includeBriefing ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.createProactiveRule(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    name,
                                    triggerType,
                                    timeHhmm,
                                    weekdays,
                                    idleHours,
                                    contextPrompt,
                                    includeBriefing,
                                    popupTitle,
                                )
                                statusBanner = "Check-in Proaktif AI '$name' tersimpan."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal buat check-in AI" }
                        }
                    },
                    onUpdateProactiveRule = { ruleId, name, popupTitle, triggerType, timeHhmm, weekdays, idleHours, contextPrompt, includeBriefing ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.updateProactiveRule(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    ruleId,
                                    name,
                                    triggerType,
                                    timeHhmm,
                                    weekdays,
                                    idleHours,
                                    contextPrompt,
                                    includeBriefing,
                                    popupTitle,
                                )
                                statusBanner = "Check-in Proaktif AI '$name' diperbarui."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal perbarui check-in AI" }
                        }
                    },
                    onToggleProactiveRule = { ruleId, enabled ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.toggleProactiveRule(prefs.serverUrl, prefs.bearerToken, ruleId, enabled)
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal ubah status check-in AI" }
                        }
                    },
                    onTestProactiveRule = { ruleId ->
                        scope.launch {
                            runCatching {
                                statusBanner = "Menjalankan check-in AI via LLM..."
                                val res = YunoApiClient.testProactiveRule(prefs.serverUrl, prefs.bearerToken, ruleId)
                                statusBanner = "Check-in AI terkirim: ${res.message.take(70)}"
                                if (res.message.isNotBlank() && prefs.markOutboxShownIfNew(res.outboxId)) {
                                    YunoAlerts.showReminderNotification(
                                        context,
                                        0,
                                        res.title.ifBlank { brandTitle },
                                        res.message,
                                    )
                                }
                            }.onFailure { statusBanner = it.message ?: "Gagal tes check-in AI" }
                        }
                    },
                    onDeleteProactiveRule = { ruleId ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.deleteProactiveRule(prefs.serverUrl, prefs.bearerToken, ruleId)
                                statusBanner = "Check-in AI dihapus."
                                syncAll()
                            }.onFailure { statusBanner = it.message ?: "Gagal hapus check-in AI" }
                        }
                    },
                    clipboardEnabled = clipboardEnabled,
                    clipboardLimit = clipboardLimit,
                    clipboardItems = clipboardItems,
                    onSendClipboard = { txt ->
                        scope.launch {
                            runCatching {
                                val saved = YunoApiClient.pushClipboard(prefs.serverUrl, prefs.bearerToken, txt, "android")
                                if (saved != null && saved.contentHash.isNotBlank()) {
                                    prefs.lastSyncedClipboardHash = saved.contentHash
                                }
                                val cRes = YunoApiClient.fetchClipboardResponse(prefs.serverUrl, prefs.bearerToken, 15)
                                clipboardEnabled = cRes.enabled
                                clipboardLimit = cRes.limit
                                clipboardItems = cRes.items
                                statusBanner = "Teks dikirim ke Clipboard Sync."
                            }.onFailure { statusBanner = it.message ?: "Gagal kirim clipboard" }
                        }
                    },
                    onClearClipboard = {
                        scope.launch {
                            runCatching {
                                YunoApiClient.clearClipboard(prefs.serverUrl, prefs.bearerToken)
                                clipboardItems = emptyList()
                                prefs.lastSyncedClipboardHash = ""
                                statusBanner = "Riwayat clipboard dibersihkan."
                            }.onFailure { statusBanner = it.message ?: "Gagal hapus clipboard" }
                        }
                    },
                    automationsEnabled = automationsEnabled,
                    automationRules = automationRules,
                    onCreateAutomation = { name, evType, kwOrPct, appsOrSenders, aiSum, targets, cooldown ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.createAutomation(
                                    prefs.serverUrl,
                                    prefs.bearerToken,
                                    name,
                                    evType,
                                    kwOrPct,
                                    appsOrSenders,
                                    aiSum,
                                    targets,
                                    cooldown,
                                    enabled = true,
                                )
                                val aRes = YunoApiClient.fetchAutomationsResponse(prefs.serverUrl, prefs.bearerToken)
                                automationsEnabled = aRes.enabled
                                automationRules = aRes.rules
                                statusBanner = "Aturan automasi '$name' dibuat."
                            }.onFailure { statusBanner = it.message ?: "Gagal buat automasi" }
                        }
                    },
                    onToggleAutomation = { ruleId, nextEnabled ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.toggleAutomation(prefs.serverUrl, prefs.bearerToken, ruleId, nextEnabled)
                                val aRes = YunoApiClient.fetchAutomationsResponse(prefs.serverUrl, prefs.bearerToken)
                                automationsEnabled = aRes.enabled
                                automationRules = aRes.rules
                            }.onFailure { statusBanner = it.message ?: "Gagal ubah status automasi" }
                        }
                    },
                    onDeleteAutomation = { ruleId ->
                        scope.launch {
                            runCatching {
                                YunoApiClient.deleteAutomation(prefs.serverUrl, prefs.bearerToken, ruleId)
                                val aRes = YunoApiClient.fetchAutomationsResponse(prefs.serverUrl, prefs.bearerToken)
                                automationsEnabled = aRes.enabled
                                automationRules = aRes.rules
                                statusBanner = "Aturan automasi dihapus."
                            }.onFailure { statusBanner = it.message ?: "Gagal hapus automasi" }
                        }
                    },
                )

                4 -> SettingsTab(
                    prefs = prefs,
                    themeMode = themeMode,
                    onThemeModeChanged = onThemeModeChanged,
                    notifAccessGranted = notifAccessGranted,
                    pushConfig = pushConfig,
                    featureSettings = featureSettings,
                    onUpdateFeatureSettings = { nextFs ->
                        scope.launch {
                            runCatching {
                                val saved = YunoApiClient.updateFeatureSettings(prefs.serverUrl, prefs.bearerToken, nextFs)
                                featureSettings = saved
                                clipboardEnabled = saved.clipboardSyncEnabled
                                clipboardLimit = saved.clipboardHistoryLimit
                                automationsEnabled = saved.automationsEnabled
                                statusBanner = "Pengaturan fitur tersimpan ke server."
                            }.onFailure { statusBanner = it.message ?: "Gagal simpan fitur ke server" }
                        }
                    },
                    markdownEnabled = markdownEnabled,
                    onMarkdownEnabledChanged = { enabled ->
                        markdownEnabled = enabled
                        prefs.markdownEnabled = enabled
                    },
                    onBrandingChanged = { newPreset, newTitle, newAvatar ->
                        launcherPreset = newPreset
                        brandTitle = newTitle
                        customAvatarPath = newAvatar
                        scope.launch {
                            YunoGlanceWidget().updateAll(context)
                        }
                    },
                    onWallpaperChanged = { newPath, newBlur, newDim ->
                        wallpaperPath = newPath
                        wallpaperBlurDp = newBlur
                        wallpaperDimAlpha = newDim
                    },
                    onPaired = { newUrl, newTok, newSt ->
                        serverUrl = newUrl
                        token = newTok
                        state = newSt
                        prefs.saveCachedWidgetState(newSt.toCachedWidgetState())
                        YunoPushService.syncServiceState(context)
                        scope.launch {
                            YunoGlanceWidget().updateAll(context)
                            syncAll()
                        }
                    },
                    onPushConfigUpdated = { pushConfig = it },
                    onOpenSetupGuide = { showSetupGuide = true },
                    onOpenListenerSettings = { context.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) },
                    onStatusMessage = { statusBanner = it },
                )
            }
        }
    }

    if (showSetupGuide) {
        SetupGuideDialog(
            prefs = prefs,
            themeMode = themeMode,
            onThemeModeChanged = onThemeModeChanged,
            onBrandingChanged = { newPreset, newTitle ->
                launcherPreset = newPreset
                brandTitle = newTitle
                scope.launch { YunoGlanceWidget().updateAll(context) }
            },
            onGoToPairingTab = {
                prefs.onboardingCompleted = true
                showSetupGuide = false
                selectedTab = 4
            },
            onFinish = {
                prefs.onboardingCompleted = true
                showSetupGuide = false
            },
        )
    }
    }
}

internal sealed class MsgSegment {
    data class TextBlock(val content: String) : MsgSegment()
    data class CodeBlock(val lang: String, val code: String) : MsgSegment()
    data class UiWidget(val widgetId: String, val title: String, val heightDp: Int) : MsgSegment()
}

private val UI_WIDGET_MARKER_REGEX = Regex("\\[\\[(?:UI_WIDGET|YUNO_UI):(ui_[a-f0-9]+)\\|([^|\\]]*)\\|(\\d+)\\]\\]")

private fun appendTextAndUiSegments(chunk: String, out: MutableList<MsgSegment>) {
    var pos = 0
    for (m in UI_WIDGET_MARKER_REGEX.findAll(chunk)) {
        if (m.range.first > pos) {
            out.add(MsgSegment.TextBlock(chunk.substring(pos, m.range.first)))
        }
        val widgetId = m.groupValues[1]
        val title = m.groupValues[2].trim().ifBlank { "Widget" }
        val heightDp = (m.groupValues[3].toIntOrNull() ?: 360).coerceIn(120, 1200)
        out.add(MsgSegment.UiWidget(widgetId = widgetId, title = title, heightDp = heightDp))
        pos = m.range.last + 1
    }
    if (pos < chunk.length) {
        out.add(MsgSegment.TextBlock(chunk.substring(pos)))
    }
}

internal fun parseMessageSegments(raw: String): List<MsgSegment> {
    val fenceRegex = Regex("```([a-zA-Z0-9_-]*)\\n([\\s\\S]*?)```")
    val segments = mutableListOf<MsgSegment>()
    var idx = 0
    for (m in fenceRegex.findAll(raw)) {
        if (m.range.first > idx) {
            appendTextAndUiSegments(raw.substring(idx, m.range.first), segments)
        }
        segments.add(MsgSegment.CodeBlock(m.groupValues[1], m.groupValues[2].trimEnd()))
        idx = m.range.last + 1
    }
    if (idx < raw.length) {
        appendTextAndUiSegments(raw.substring(idx), segments)
    }
    return if (segments.isEmpty()) listOf(MsgSegment.TextBlock(raw)) else segments
}

@Composable
private fun ChatMessageItem(
    msg: LocalChatMsg,
    speakerLabel: String,
    presetKey: String,
    customAvatarPath: String,
    markdownEnabled: Boolean = true,
    widgetTheme: String = "dark",
    serverUrl: String = "",
    bearerToken: String = "",
    isSending: Boolean = false,
    onSendWidgetPrompt: (String) -> Unit = {},
) {
    val context = LocalContext.current
    val pal = LocalYunoPalette.current
    val isUser = msg.role == "user"
    val segments = remember(msg.text) { parseMessageSegments(msg.text) }

    if (isUser) {
        Box(
            modifier = Modifier.fillMaxWidth(),
            contentAlignment = Alignment.CenterEnd,
        ) {
            Box(
                modifier = Modifier
                    .widthIn(max = 300.dp)
                    .clip(RoundedCornerShape(20.dp, 20.dp, 6.dp, 20.dp))
                    .background(pal.userBubble)
                    .border(1.dp, pal.border, RoundedCornerShape(20.dp, 20.dp, 6.dp, 20.dp)),
            ) {
                Text(
                    text = msg.text,
                    modifier = Modifier.padding(horizontal = 15.dp, vertical = 10.dp),
                    color = pal.userBubbleText,
                    fontSize = 14.5.sp,
                    lineHeight = 20.sp,
                )
            }
        }
    } else {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(vertical = 4.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                BrandAvatar(presetKey = presetKey, customAvatarPath = customAvatarPath, size = 22.dp)
                Text(
                    text = speakerLabel,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = pal.accent,
                )
            }

            Column(
                modifier = Modifier.padding(start = 2.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                segments.forEach { seg ->
                    when (seg) {
                        is MsgSegment.TextBlock -> {
                            val clean = seg.content.trim()
                            if (clean.isNotEmpty()) {
                                if (markdownEnabled) {
                                    YunoMarkdownContent(
                                        text = clean,
                                        pal = pal,
                                        bodyFontSize = 15.sp,
                                        bodyLineHeight = 22.5.sp,
                                        textColor = pal.textPrimary,
                                    )
                                } else {
                                    SelectionContainer {
                                        Text(
                                            text = clean,
                                            color = pal.textPrimary,
                                            fontSize = 15.sp,
                                            lineHeight = 22.5.sp,
                                        )
                                    }
                                }
                            }
                        }
                        is MsgSegment.CodeBlock -> {
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.codeBg, RoundedCornerShape(14.dp))
                                    .border(1.dp, pal.border, RoundedCornerShape(14.dp)),
                            ) {
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .background(pal.codeHeaderBg, RoundedCornerShape(topStart = 14.dp, topEnd = 14.dp))
                                        .padding(horizontal = 12.dp, vertical = 7.dp),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(
                                        text = seg.lang.ifBlank { "code" }.uppercase(),
                                        fontSize = 10.5.sp,
                                        color = pal.textSecondary,
                                        fontWeight = FontWeight.Medium,
                                    )
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                                        modifier = Modifier.clickable {
                                            copyToSystemClipboard(context, "code", seg.code)
                                        },
                                    ) {
                                        Icon(
                                            painter = painterResource(R.drawable.ic_vec_copy),
                                            contentDescription = "Salin kode",
                                            tint = pal.accent,
                                            modifier = Modifier.size(13.dp),
                                        )
                                        Text("Salin", fontSize = 11.sp, color = pal.accent)
                                    }
                                }
                                Text(
                                    text = seg.code,
                                    fontFamily = FontFamily.Monospace,
                                    fontSize = 12.sp,
                                    lineHeight = 17.sp,
                                    color = pal.textPrimary,
                                    modifier = Modifier
                                        .horizontalScroll(rememberScrollState())
                                        .padding(12.dp),
                                )
                            }
                        }
                        is MsgSegment.UiWidget -> {
                            YunoSandboxWidgetCard(
                                widgetId = seg.widgetId,
                                title = seg.title,
                                initialHeightDp = seg.heightDp,
                                themeKey = widgetTheme,
                                serverUrl = serverUrl,
                                bearerToken = bearerToken,
                                isSending = isSending,
                                onSendWidgetPrompt = onSendWidgetPrompt,
                            )
                        }
                    }
                }
            }

            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                modifier = Modifier
                    .clip(RoundedCornerShape(8.dp))
                    .clickable { copyToSystemClipboard(context, "reply", msg.text) }
                    .padding(horizontal = 4.dp, vertical = 2.dp),
            ) {
                Icon(
                    painter = painterResource(R.drawable.ic_vec_copy),
                    contentDescription = "Salin balasan",
                    tint = pal.textSecondary,
                    modifier = Modifier.size(13.dp),
                )
                Text("Salin", fontSize = 11.sp, color = pal.textSecondary)
            }
        }
    }
}

@Composable
private fun ChatTab(
    brandTitle: String,
    presetKey: String,
    customAvatarPath: String,
    state: MobileStateResponse?,
    messages: List<LocalChatMsg>,
    inputText: String,
    onInputChange: (String) -> Unit,
    hasPendingImage: Boolean,
    onClearImage: () -> Unit,
    onPickImage: () -> Unit,
    isRecording: Boolean,
    recordingSec: Int,
    hasPendingAudio: Boolean,
    pendingAudioSec: Int,
    onClearAudio: () -> Unit,
    onToggleVoice: () -> Unit,
    isSending: Boolean,
    imeVisible: Boolean,
    onToggleSleep: () -> Unit,
    onCycleReplyMode: () -> Unit,
    onSelectPersona: (String) -> Unit,
    onSendQuickPrompt: (String) -> Unit,
    onSend: () -> Unit,
    onOpenApprovals: () -> Unit,
    hasHiddenHistory: Boolean,
    hasOlderHistory: Boolean = false,
    isLoadingOlder: Boolean = false,
    onLoadOlderHistory: () -> Unit = {},
    markdownEnabled: Boolean = true,
    widgetTheme: String = "dark",
    serverUrl: String = "",
    bearerToken: String = "",
    onClearChatDisplay: () -> Unit,
    onRestoreChatDisplay: () -> Unit,
) {
    val pal = LocalYunoPalette.current
    var personaMenuOpen by remember { mutableStateOf(false) }
    var showClearConfirm by remember { mutableStateOf(false) }
    val listState = rememberLazyListState()
    var prevLastKey by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(messages.lastOrNull()?.id, messages.lastOrNull()?.text, isSending, imeVisible) {
        val tailKey = "${messages.lastOrNull()?.id}|${messages.lastOrNull()?.text?.take(40)}|$isSending"
        val shouldScroll = tailKey != prevLastKey || imeVisible
        prevLastKey = tailKey
        val total = (if (hasOlderHistory) 1 else 0) + messages.size + (if (isSending) 1 else 0)
        if (shouldScroll && total > 0 && !isLoadingOlder) {
            listState.animateScrollToItem(total - 1)
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Sleek compact quick controls bar
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(pal.barBgTranslucent)
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 14.dp, vertical = 6.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            val sleeping = state?.sleepActive == true
            CompactPillChip(
                label = if (sleeping) "Sleep (Wake)" else "Active",
                textColor = if (sleeping) pal.dangerText else pal.okText,
                dotColor = if (sleeping) Color(0xFFEF4444) else Color(0xFF10B981),
                onClick = onToggleSleep,
            )
            val m = (state?.replyMode ?: "auto").replaceFirstChar { it.uppercase() }
            CompactPillChip(
                label = "Mode: $m",
                onClick = onCycleReplyMode,
            )
            Box {
                CompactPillChip(
                    label = "${state?.activePersonaName ?: "Persona"} ▾",
                    highlighted = true,
                    onClick = { personaMenuOpen = true },
                )
                DropdownMenu(expanded = personaMenuOpen, onDismissRequest = { personaMenuOpen = false }) {
                    (state?.personas ?: emptyList()).forEach { p: PersonaOption ->
                        DropdownMenuItem(
                            text = { Text("${p.displayName}${if (p.isActive) " ✓" else ""}") },
                            onClick = {
                                personaMenuOpen = false
                                onSelectPersona(p.slug)
                            },
                        )
                    }
                }
            }
            val aprCnt = state?.pendingApprovalsCount ?: 0
            if (aprCnt > 0) {
                CompactPillChip(
                    label = "Approval ($aprCnt)",
                    textColor = Color(0xFFF59E0B),
                    dotColor = Color(0xFFF59E0B),
                    onClick = onOpenApprovals,
                )
            }
            if (hasHiddenHistory) {
                CompactPillChip(
                    label = "Pulihkan Riwayat",
                    textColor = pal.accent,
                    onClick = onRestoreChatDisplay,
                )
            }
            if (messages.isNotEmpty()) {
                CompactPillChip(
                    label = "Bersihkan Chat",
                    textColor = pal.textSecondary,
                    onClick = { showClearConfirm = true },
                )
            }
        }

        if (showClearConfirm) {
            AlertDialog(
                onDismissRequest = { showClearConfirm = false },
                title = { Text("Bersihkan Tampilan Chat?") },
                text = {
                    Text(
                        "Pesan di layar chat akan dibersihkan agar tampak rapi. Riwayat percakapan & memori di database server tetap tersimpan aman."
                    )
                },
                confirmButton = {
                    Button(
                        onClick = {
                            showClearConfirm = false
                            onClearChatDisplay()
                        },
                    ) {
                        Text("Bersihkan")
                    }
                },
                dismissButton = {
                    TextButton(onClick = { showClearConfirm = false }) { Text("Batal") }
                },
            )
        }

        // Chat stream or clean Gemini-like empty welcome screen
        if (messages.isEmpty()) {
            Column(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(horizontal = 24.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                BrandAvatar(presetKey = presetKey, customAvatarPath = customAvatarPath, size = 56.dp)
                Spacer(Modifier.height(14.dp))
                Text(
                    text = "Ada yang bisa kubantu?",
                    fontSize = 21.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = pal.textPrimary,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    text = "Ketik pesan, lampirkan foto, atau rekam suara.",
                    fontSize = 13.sp,
                    color = pal.textSecondary,
                )
                Spacer(Modifier.height(18.dp))
                Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                    listOf(
                        "Cek agenda & pengingat hari ini",
                        "Cek saldo & ringkasan keuangan bulan ini",
                        "Ada email penting atau notifikasi HP terbaru?",
                    ).forEach { suggestion ->
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(14.dp))
                                .background(pal.cardBgTranslucent)
                                .border(1.dp, pal.border, RoundedCornerShape(14.dp))
                                .clickable(enabled = !isSending) { onSendQuickPrompt(suggestion) }
                                .padding(horizontal = 14.dp, vertical = 11.dp),
                        ) {
                            Text(
                                text = suggestion,
                                fontSize = 13.sp,
                                color = pal.textPrimary,
                            )
                        }
                    }
                }
            }
        } else {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth(),
                contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                if (hasOlderHistory) {
                    item(key = "load_older_header") {
                        Box(
                            modifier = Modifier.fillMaxWidth(),
                            contentAlignment = Alignment.Center,
                        ) {
                            if (isLoadingOlder) {
                                Row(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(999.dp))
                                        .background(pal.chipBg)
                                        .border(1.dp, pal.border, RoundedCornerShape(999.dp))
                                        .padding(horizontal = 14.dp, vertical = 7.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(14.dp),
                                        strokeWidth = 2.dp,
                                        color = pal.accent,
                                    )
                                    Text(
                                        text = "Memuat pesan...",
                                        fontSize = 11.5.sp,
                                        fontWeight = FontWeight.Medium,
                                        color = pal.textSecondary,
                                    )
                                }
                            } else {
                                CompactPillChip(
                                    label = "Muat pesan lebih lama",
                                    textColor = pal.accent,
                                    onClick = onLoadOlderHistory,
                                )
                            }
                        }
                    }
                }
                items(messages) { msg ->
                    ChatMessageItem(
                        msg = msg,
                        speakerLabel = state?.activePersonaName ?: brandTitle,
                        presetKey = presetKey,
                        customAvatarPath = customAvatarPath,
                        markdownEnabled = markdownEnabled,
                        widgetTheme = widgetTheme,
                        serverUrl = serverUrl,
                        bearerToken = bearerToken,
                        isSending = isSending,
                        onSendWidgetPrompt = { prompt -> onSendQuickPrompt(prompt) },
                    )
                }
                if (isSending) {
                    item {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.padding(vertical = 4.dp),
                        ) {
                            BrandAvatar(presetKey = presetKey, customAvatarPath = customAvatarPath, size = 22.dp)
                            Text(
                                text = "Sedang berpikir...",
                                fontSize = 13.sp,
                                color = pal.textSecondary,
                            )
                        }
                    }
                }
            }
        }

        // Attachment / Recording status pills cleanly above composer
        if (isRecording || hasPendingAudio || hasPendingImage) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp, vertical = 4.dp)
                    .horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (isRecording) {
                    val mm = recordingSec / 60
                    val ss = recordingSec % 60
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(pal.dangerBg)
                            .padding(horizontal = 12.dp, vertical = 6.dp),
                    ) {
                        Text(
                            text = "Merekam ${mm}:${ss.toString().padStart(2, '0')} • ketuk Stop",
                            color = pal.dangerText,
                            fontSize = 12.sp,
                        )
                    }
                }
                if (hasPendingAudio && !isRecording) {
                    val mm = pendingAudioSec / 60
                    val ss = pendingAudioSec % 60
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(pal.cardBgTranslucent)
                            .border(1.dp, pal.okText.copy(alpha = 0.45f), RoundedCornerShape(999.dp))
                            .padding(horizontal = 12.dp, vertical = 6.dp),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text(
                                text = "Voice (${mm}:${ss.toString().padStart(2, '0')}) siap",
                                color = pal.okText,
                                fontSize = 12.sp,
                            )
                            Icon(
                                painter = painterResource(R.drawable.ic_vec_close),
                                contentDescription = "Hapus voice",
                                tint = pal.dangerText,
                                modifier = Modifier.size(14.dp).clickable(onClick = onClearAudio),
                            )
                        }
                    }
                }
                if (hasPendingImage) {
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(pal.cardBgTranslucent)
                            .border(1.dp, pal.border, RoundedCornerShape(999.dp))
                            .padding(horizontal = 12.dp, vertical = 6.dp),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Text("1 Gambar siap", color = pal.accent, fontSize = 12.sp)
                            Icon(
                                painter = painterResource(R.drawable.ic_vec_close),
                                contentDescription = "Hapus gambar",
                                tint = pal.dangerText,
                                modifier = Modifier.size(14.dp).clickable(onClick = onClearImage),
                            )
                        }
                    }
                }
            }
        }

        // Floating Pill Composer (Gemini / GPT / Claude aesthetic)
        val canSend = !isSending && !isRecording && (inputText.isNotBlank() || hasPendingImage || hasPendingAudio)
        Box(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 6.dp),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .background(pal.cardBgTranslucent, RoundedCornerShape(28.dp))
                    .border(1.dp, pal.border, RoundedCornerShape(28.dp))
                    .padding(horizontal = 6.dp, vertical = 5.dp),
                verticalAlignment = Alignment.Bottom,
            ) {
                IconButton(
                    onClick = onPickImage,
                    enabled = !isSending && !isRecording,
                    modifier = Modifier.size(40.dp),
                ) {
                    Icon(
                        painter = painterResource(R.drawable.ic_vec_image),
                        contentDescription = "Pilih gambar",
                        tint = pal.textSecondary,
                        modifier = Modifier.size(20.dp),
                    )
                }

                Box(
                    modifier = Modifier
                        .weight(1f)
                        .heightIn(min = 40.dp)
                        .padding(horizontal = 6.dp, vertical = 9.dp),
                    contentAlignment = Alignment.CenterStart,
                ) {
                    if (inputText.isEmpty()) {
                        Text(
                            text = "Tanya $brandTitle...",
                            fontSize = 14.5.sp,
                            color = pal.textSecondary,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    BasicTextField(
                        value = inputText,
                        onValueChange = onInputChange,
                        modifier = Modifier.fillMaxWidth(),
                        textStyle = TextStyle(
                            color = pal.textPrimary,
                            fontSize = 14.5.sp,
                            lineHeight = 20.sp,
                        ),
                        maxLines = 5,
                        cursorBrush = SolidColor(pal.accent),
                    )
                }

                IconButton(
                    onClick = onToggleVoice,
                    enabled = !isSending,
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(if (isRecording) Color(0xFFE11D48) else Color.Transparent),
                ) {
                    Icon(
                        painter = painterResource(if (isRecording) R.drawable.ic_vec_stop else R.drawable.ic_vec_mic),
                        contentDescription = if (isRecording) "Stop rekam" else "Rekam suara",
                        tint = if (isRecording) Color.White else pal.textSecondary,
                        modifier = Modifier.size(19.dp),
                    )
                }

                Spacer(Modifier.width(4.dp))

                IconButton(
                    onClick = onSend,
                    enabled = canSend,
                    modifier = Modifier
                        .size(40.dp)
                        .clip(CircleShape)
                        .background(if (canSend) pal.accent else pal.cardAltBg),
                ) {
                    Icon(
                        painter = painterResource(R.drawable.ic_vec_send),
                        contentDescription = "Kirim",
                        tint = if (canSend) pal.onAccent else pal.textSecondary,
                        modifier = Modifier.size(19.dp),
                    )
                }
            }
        }
    }
}

@Composable
private fun NotificationsTab(
    notifAccessGranted: Boolean,
    onlyImportant: Boolean,
    notifs: List<NotifItem>,
    onToggleFilter: (Boolean) -> Unit,
    onOpenListenerSettings: () -> Unit,
    onAskAboutNotif: (NotifItem) -> Unit,
    onAskYunoDigest: () -> Unit,
    onAckAll: () -> Unit,
) {
    val pal = LocalYunoPalette.current
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (!notifAccessGranted) {
            Card(
                colors = CardDefaults.cardColors(containerColor = pal.dangerBg),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Akses Notification Reader Belum Aktif", fontWeight = FontWeight.Bold, color = pal.dangerText)
                    Text(
                        "Aktifkan izin agar notifikasi HP otomatis tersinkron ke Desktop (OTP & PIN tetap diblokir di HP).",
                        fontSize = 12.sp,
                        color = pal.textPrimary,
                    )
                    Button(onClick = onOpenListenerSettings) {
                        Text("Buka Pengaturan Akses Notifikasi")
                    }
                }
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            FilterChip(
                selected = !onlyImportant,
                onClick = { onToggleFilter(false) },
                label = { Text("Semua") },
            )
            FilterChip(
                selected = onlyImportant,
                onClick = { onToggleFilter(true) },
                label = { Text("Prioritas") },
            )
            Spacer(Modifier.weight(1f))
            OutlinedButton(onClick = onAckAll) { Text("Tandai Dibaca", fontSize = 11.sp) }
        }

        Button(
            onClick = onAskYunoDigest,
            modifier = Modifier.fillMaxWidth(),
        ) {
            Text("Rangkum Notifikasi HP via Chat (Opsional)")
        }

        LazyColumn(
            modifier = Modifier.weight(1f),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (notifs.isEmpty()) {
                item {
                    Text(
                        "Tidak ada notifikasi yang belum dibaca.",
                        color = pal.textSecondary,
                        fontSize = 13.sp,
                        modifier = Modifier.padding(top = 8.dp),
                    )
                }
            }
            items(notifs) { n ->
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = if (n.isImportant) pal.cardAltBg else pal.cardBgTranslucent,
                    ),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = "${n.appLabel} • ${n.category.uppercase()}",
                                fontSize = 11.sp,
                                fontWeight = FontWeight.Bold,
                                color = if (n.isImportant) Color(0xFFF59E0B) else pal.textSecondary,
                            )
                            Text(
                                text = n.priority.uppercase(),
                                fontSize = 11.sp,
                                color = if (n.priority == "critical") pal.dangerText else pal.textSecondary,
                            )
                        }
                        if (n.title.isNotBlank()) {
                            Text(n.title, fontWeight = FontWeight.SemiBold, fontSize = 13.sp, color = pal.textPrimary)
                        }
                        Text(
                            text = n.summary.ifBlank { n.body },
                            fontSize = 12.sp,
                            color = pal.textSecondary,
                        )
                        Text(
                            text = "Buatkan Draf Balasan ->",
                            fontSize = 11.sp,
                            color = pal.accent,
                            modifier = Modifier
                                .align(Alignment.End)
                                .padding(top = 4.dp)
                                .clickable { onAskAboutNotif(n) },
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ApprovalsTab(
    approvals: List<ApprovalItem>,
    onDecide: (ApprovalItem, String, String?) -> Unit,
    onSaveEdit: (ApprovalItem, String, String, String, String) -> Unit,
) {
    val pal = LocalYunoPalette.current
    var editingItem by remember { mutableStateOf<ApprovalItem?>(null) }
    var totpTarget by remember { mutableStateOf<ApprovalItem?>(null) }
    var totpCode by remember { mutableStateOf("") }

    LazyColumn(
        modifier = Modifier.fillMaxSize().padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (approvals.isEmpty()) {
            item {
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent)) {
                    Text(
                        "Tidak ada antrean persetujuan (R2/R3) saat ini.",
                        modifier = Modifier.padding(16.dp),
                        color = pal.textSecondary,
                    )
                }
            }
        }
        items(approvals) { apr ->
            Card(
                colors = CardDefaults.cardColors(containerColor = pal.cardAltBg),
                modifier = Modifier.fillMaxWidth(),
            ) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${apr.toolName} • ${apr.riskLevel}", fontWeight = FontWeight.Bold, color = pal.accent)
                    Text(apr.codeSummary, fontSize = 13.sp, color = pal.textPrimary)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        if (apr.toolName == "gmail_send_email" || apr.toolName == "gmail_create_draft") {
                            OutlinedButton(onClick = { editingItem = apr }) {
                                Text("Preview/Edit", fontSize = 12.sp)
                            }
                        }
                        Button(
                            onClick = {
                                if (apr.riskLevel == "R3") {
                                    totpCode = ""
                                    totpTarget = apr
                                } else {
                                    onDecide(apr, "approve", null)
                                }
                            },
                            colors = ButtonDefaults.buttonColors(containerColor = Color(0xFF10B981), contentColor = Color(0xFF0A1410)),
                        ) {
                            Text("Approve", fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        }
                        OutlinedButton(onClick = { onDecide(apr, "reject", null) }) {
                            Text("Reject", color = Color(0xFFFCA5A5), fontSize = 12.sp)
                        }
                    }
                }
            }
        }
    }

    totpTarget?.let { target ->
        AlertDialog(
            onDismissRequest = { totpTarget = null },
            title = { Text("Verifikasi TOTP (R3)") },
            text = {
                OutlinedTextField(
                    value = totpCode,
                    onValueChange = { totpCode = it },
                    label = { Text("Kode TOTP 6-digit") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                )
            },
            confirmButton = {
                Button(onClick = {
                    val code = totpCode
                    totpTarget = null
                    onDecide(target, "approve", code)
                }) { Text("Setujui") }
            },
            dismissButton = {
                TextButton(onClick = { totpTarget = null }) { Text("Batal") }
            },
        )
    }

    editingItem?.let { item ->
        val parsed = remember(item.argsJson) {
            runCatching { JSONObject(item.argsJson) }.getOrDefault(JSONObject())
        }
        var to by remember { mutableStateOf(parsed.optString("to_email", "")) }
        var cc by remember { mutableStateOf(parsed.optString("cc", "")) }
        var subj by remember { mutableStateOf(parsed.optString("subject", "")) }
        var body by remember { mutableStateOf(parsed.optString("body_text", "")) }

        AlertDialog(
            onDismissRequest = { editingItem = null },
            title = { Text("Preview & Koreksi Email") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedTextField(value = to, onValueChange = { to = it }, label = { Text("To") })
                    OutlinedTextField(value = cc, onValueChange = { cc = it }, label = { Text("CC") })
                    OutlinedTextField(value = subj, onValueChange = { subj = it }, label = { Text("Subject") })
                    OutlinedTextField(value = body, onValueChange = { body = it }, label = { Text("Body") }, minLines = 4)
                }
            },
            confirmButton = {
                Button(onClick = {
                    editingItem = null
                    onSaveEdit(item, to, cc, subj, body)
                }) { Text("Simpan Koreksi") }
            },
            dismissButton = {
                TextButton(onClick = { editingItem = null }) { Text("Tutup") }
            },
        )
    }
}

private fun formatUtcStringToWib(utcStr: String): String {
    val clean = utcStr.trim().take(19)
    if (clean.length < 16) return utcStr
    for (pat in listOf("yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd'T'HH:mm:ss", "yyyy-MM-dd HH:mm")) {
        try {
            val inFmt = SimpleDateFormat(pat, Locale.US).apply { timeZone = TimeZone.getTimeZone("UTC") }
            val dt = inFmt.parse(clean) ?: continue
            val outFmt = SimpleDateFormat("EEE dd MMM HH:mm", Locale.forLanguageTag("id-ID")).apply {
                timeZone = TimeZone.getTimeZone("Asia/Jakarta")
            }
            return "${outFmt.format(dt)} WIB"
        } catch (_: Exception) {
        }
    }
    return utcStr
}

@Composable
private fun FinanceAndAgendaTab(
    prefs: PrefsStore,
    initialSection: Int = 0,
    todos: List<TodoItem>,
    finance: FinanceSummaryData?,
    agenda: AgendaData?,
    proactiveRules: List<ProactiveRuleItem>,
    proactiveSettings: ProactiveSettingsData,
    onUpdateProactiveSettings: (Boolean, String, String, Boolean) -> Unit,
    onAddTodo: (String, String) -> Unit,
    onToggleTodo: (Int, Boolean) -> Unit,
    onDeleteTodo: (Int) -> Unit,
    onCreateSchedule: (String, String, String, String, String, String?, List<Int>?) -> Unit,
    onUpdateSchedule: (Int, String, String, String, String, String?, List<Int>?) -> Unit,
    onToggleScheduleStatus: (Int, String) -> Unit,
    onDeleteSchedule: (Int) -> Unit,
    onRecordTxn: (String, String, Int, Int?, Int?, String) -> Unit,
    onDoneAgenda: (Int) -> Unit,
    onSnoozeAgenda: (Int) -> Unit,
    onCreateProactiveRule: (String, String, String, String?, List<Int>, Double?, String, Boolean) -> Unit,
    onUpdateProactiveRule: (Int, String, String, String, String?, List<Int>, Double?, String, Boolean) -> Unit,
    onToggleProactiveRule: (Int, Boolean) -> Unit,
    onTestProactiveRule: (Int) -> Unit,
    onDeleteProactiveRule: (Int) -> Unit,
    clipboardEnabled: Boolean = true,
    clipboardLimit: Int = 50,
    clipboardItems: List<ClipboardSyncItem> = emptyList(),
    onSendClipboard: (String) -> Unit = {},
    onClearClipboard: () -> Unit = {},
    automationsEnabled: Boolean = true,
    automationRules: List<AutomationRuleItem> = emptyList(),
    onCreateAutomation: (String, String, String, String, Boolean, List<String>, Int) -> Unit = { _, _, _, _, _, _, _ -> },
    onToggleAutomation: (Int, Boolean) -> Unit = { _, _ -> },
    onDeleteAutomation: (Int) -> Unit = {},
) {
    val context = LocalContext.current
    val pal = LocalYunoPalette.current
    var section by remember(initialSection) { mutableIntStateOf(initialSection) }

    // To-Do form state
    var todoDraft by remember { mutableStateOf("") }
    var todoPrio by remember { mutableStateOf("MEDIUM") }

    // Interactive Reminder/Schedule creator & editor dialog state
    var showSchedDialog by remember { mutableStateOf(false) }
    var editingSchedId by remember { mutableStateOf<Int?>(null) }
    var schedTitle by remember { mutableStateOf("") }
    var schedMode by remember { mutableStateOf("routine") } // single | routine
    var schedFreq by remember { mutableStateOf("weekly") } // daily | weekly | monthly
    var schedTime by remember { mutableStateOf("07:00") }
    var schedDate by remember {
        mutableStateOf(
            SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
                timeZone = TimeZone.getTimeZone("Asia/Jakarta")
            }.format(Calendar.getInstance().time)
        )
    }
    var schedDays by remember { mutableStateOf(setOf(0, 1, 2, 3, 4)) } // Mon..Fri default
    var schedNag by remember { mutableStateOf(true) }

    // Proactive AI check-in rule creator & editor state
    var showProactiveDialog by remember { mutableStateOf(false) }
    var editingProRuleId by remember { mutableStateOf<Int?>(null) }
    var proName by remember { mutableStateOf("") }
    var proPopupTitle by remember { mutableStateOf("") }
    var proTriggerType by remember { mutableStateOf("schedule") } // schedule | idle
    var proTime by remember { mutableStateOf("21:00") }
    var proDays by remember { mutableStateOf(emptySet<Int>()) } // empty = every day
    var proIdleHours by remember { mutableStateOf("6") }
    var proContext by remember { mutableStateOf("") }
    var proIncludeBriefing by remember { mutableStateOf(false) }

    // Finance state
    var blurSensitive by remember { mutableStateOf(prefs.finBlurActive) }
    var kind by remember { mutableStateOf("expense") }
    var amountRaw by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }

    val accounts = finance?.accounts.orEmpty()
    val filteredCats = remember(kind, finance) {
        finance?.categories.orEmpty().filter { it.kind == kind || it.kind == "both" }
    }
    var selectedAccId by remember(accounts) {
        mutableIntStateOf(accounts.firstOrNull { it.isDefault }?.accountId ?: accounts.firstOrNull()?.accountId ?: 0)
    }
    var selectedToAccId by remember(accounts) {
        mutableIntStateOf(accounts.lastOrNull()?.accountId ?: 0)
    }
    var selectedCatId by remember(filteredCats) {
        mutableIntStateOf(filteredCats.firstOrNull()?.categoryId ?: 0)
    }
    var accMenuOpen by remember { mutableStateOf(false) }
    var toAccMenuOpen by remember { mutableStateOf(false) }
    var catMenuOpen by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Segmented sub-navigation pills
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            listOf(0 to "To-Do", 1 to "Pengingat", 2 to "Finance", 3 to "Vault").forEach { (idx, label) ->
                SegmentedPillButton(
                    label = label,
                    selected = section == idx,
                    onClick = { section = idx },
                )
            }
        }

        if (section == 0) {
            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Tambah To-Do Baru", fontWeight = FontWeight.Bold, color = pal.accent)
                    OutlinedTextField(
                        value = todoDraft,
                        onValueChange = { todoDraft = it },
                        label = { Text("Tugas apa yang harus diselesaikan?") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        listOf("HIGH", "MEDIUM", "LOW").forEach { pr ->
                            FilterChip(
                                selected = todoPrio == pr,
                                onClick = { todoPrio = pr },
                                label = { Text(pr, fontSize = 11.sp) },
                            )
                        }
                        Spacer(Modifier.weight(1f))
                        Button(
                            onClick = {
                                val t = todoDraft.trim()
                                if (t.isNotEmpty()) {
                                    onAddTodo(t, todoPrio)
                                    todoDraft = ""
                                }
                            },
                            enabled = todoDraft.trim().isNotEmpty(),
                        ) {
                            Text("Tambah")
                        }
                    }
                }
            }

            val activeTodos = todos.filter { !it.done }
            val doneTodos = todos.filter { it.done }

            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Daftar To-Do (${activeTodos.size} aktif)", fontWeight = FontWeight.Bold, color = pal.accent)
                    if (activeTodos.isEmpty() && doneTodos.isEmpty()) {
                        Text("Belum ada To-Do. Tambahkan di atas!", fontSize = 12.sp, color = pal.textSecondary)
                    } else {
                        (activeTodos + doneTodos.take(6)).forEach { item ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.cardAltBg, RoundedCornerShape(10.dp))
                                    .padding(horizontal = 8.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Checkbox(
                                    checked = item.done,
                                    onCheckedChange = { onToggleTodo(item.todoId, it) },
                                )
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = item.title,
                                        fontSize = 13.5.sp,
                                        color = if (item.done) pal.textSecondary else pal.textPrimary,
                                        textDecoration = if (item.done) TextDecoration.LineThrough else TextDecoration.None,
                                    )
                                    Text(
                                        text = item.priority,
                                        fontSize = 10.sp,
                                        color = when (item.priority) {
                                            "HIGH" -> pal.dangerText
                                            "LOW" -> pal.textSecondary
                                            else -> pal.okText
                                        },
                                    )
                                }
                                IconButton(onClick = { onDeleteTodo(item.todoId) }, modifier = Modifier.size(32.dp)) {
                                    Icon(
                                        painter = painterResource(R.drawable.ic_vec_close),
                                        contentDescription = "Hapus To-Do",
                                        tint = pal.textSecondary,
                                        modifier = Modifier.size(16.dp),
                                    )
                                }
                            }
                        }
                    }
                }
            }
        } else if (section == 1) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                Button(
                    onClick = {
                        editingSchedId = null
                        schedTitle = ""
                        schedMode = "routine"
                        schedFreq = "weekly"
                        schedTime = "07:00"
                        schedDays = setOf(0, 1, 2, 3, 4)
                        schedNag = true
                        showSchedDialog = true
                    },
                    modifier = Modifier.weight(1f),
                ) {
                    Text("+ Pengingat Biasa", fontSize = 12.sp, maxLines = 1)
                }
                OutlinedButton(
                    onClick = {
                        editingProRuleId = null
                        proName = ""
                        proPopupTitle = ""
                        proTriggerType = "schedule"
                        proTime = "21:00"
                        proDays = emptySet()
                        proIdleHours = "6"
                        proContext = ""
                        proIncludeBriefing = false
                        showProactiveDialog = true
                    },
                    modifier = Modifier.weight(1f),
                ) {
                    Text("+ Check-in AI", fontSize = 12.sp, maxLines = 1)
                }
            }

            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Check-in & Pengingat Proaktif AI (LLM)", fontWeight = FontWeight.Bold, color = pal.accent)
                    Text(
                        "Pesan alami dari persona (briefing 07:00, tidur 23:00, idle 6 jam, atau aturan kustom) dikirim sebagai pop-up ke HP & Desktop.",
                        fontSize = 11.5.sp,
                        color = pal.textSecondary,
                    )
                    run {
                        var quietEnabled by remember(proactiveSettings) { mutableStateOf(proactiveSettings.quietEnabled) }
                        var quietStart by remember(proactiveSettings) { mutableStateOf(proactiveSettings.quietStart) }
                        var quietEnd by remember(proactiveSettings) { mutableStateOf(proactiveSettings.quietEnd) }
                        var respectSleep by remember(proactiveSettings) { mutableStateOf(proactiveSettings.respectSleepMode) }
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(pal.cardAltBg, RoundedCornerShape(12.dp))
                                .padding(10.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text("Jam Tenang Otomatis", fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, color = pal.textPrimary)
                                    Text("Jeda check-in AI saat jam istirahat", fontSize = 11.sp, color = pal.textSecondary)
                                }
                                Switch(checked = quietEnabled, onCheckedChange = { quietEnabled = it })
                            }
                            if (quietEnabled) {
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                                    OutlinedTextField(
                                        value = quietStart,
                                        onValueChange = { quietStart = it },
                                        label = { Text("Mulai") },
                                        singleLine = true,
                                        modifier = Modifier.weight(1f),
                                    )
                                    OutlinedTextField(
                                        value = quietEnd,
                                        onValueChange = { quietEnd = it },
                                        label = { Text("Selesai") },
                                        singleLine = true,
                                        modifier = Modifier.weight(1f),
                                    )
                                }
                            }
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Text("Ikuti Mode Tidur Asisten", fontSize = 11.5.sp, color = pal.textSecondary)
                                Switch(checked = respectSleep, onCheckedChange = { respectSleep = it })
                            }
                            OutlinedButton(
                                onClick = { onUpdateProactiveSettings(quietEnabled, quietStart, quietEnd, respectSleep) },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text("Simpan Pengaturan Jam Tenang", fontSize = 11.5.sp)
                            }
                        }
                    }
                    if (proactiveRules.isEmpty()) {
                        Text("Memuat aturan proaktif...", fontSize = 12.sp, color = pal.textSecondary)
                    } else {
                        val wdLabels = listOf("Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min")
                        proactiveRules.forEach { rule ->
                            val trigDesc = if (rule.triggerType == "idle") {
                                "Idle >= ${rule.idleHours ?: 6.0} jam tanpa chat"
                            } else {
                                val dLbl = if (rule.weekdays.isEmpty()) "Setiap hari" else rule.weekdays.mapNotNull { wdLabels.getOrNull(it) }.joinToString(", ")
                                "$dLbl • ${rule.timeHhmm ?: "07:00"} WIB"
                            }
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.cardAltBg, RoundedCornerShape(12.dp))
                                    .padding(11.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                                        Text(rule.name, fontSize = 13.5.sp, fontWeight = FontWeight.SemiBold, color = pal.textPrimary)
                                        Text(trigDesc, fontSize = 11.5.sp, color = pal.accent)
                                    }
                                    Switch(
                                        checked = rule.enabled,
                                        onCheckedChange = { onToggleProactiveRule(rule.ruleId, it) },
                                    )
                                }
                                Text(
                                    text = rule.contextPrompt,
                                    fontSize = 11.5.sp,
                                    color = pal.textSecondary,
                                    maxLines = 3,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                                    OutlinedButton(
                                        onClick = {
                                            editingProRuleId = rule.ruleId
                                            proName = rule.name
                                            proPopupTitle = rule.popupTitle
                                            proTriggerType = rule.triggerType
                                            proTime = rule.timeHhmm ?: "07:00"
                                            proDays = rule.weekdays.toSet()
                                            proIdleHours = (rule.idleHours ?: 6.0).let {
                                                if (it == it.toLong().toDouble()) it.toLong().toString() else it.toString()
                                            }
                                            proContext = rule.contextPrompt
                                            proIncludeBriefing = rule.includeBriefingCard
                                            showProactiveDialog = true
                                        },
                                        modifier = Modifier.weight(1f),
                                    ) {
                                        Text("Edit", fontSize = 11.5.sp, maxLines = 1)
                                    }
                                    OutlinedButton(
                                        onClick = { onTestProactiveRule(rule.ruleId) },
                                        modifier = Modifier.weight(1f),
                                    ) {
                                        Text("Tes Pop-up", fontSize = 11.5.sp, maxLines = 1)
                                    }
                                    OutlinedButton(
                                        onClick = { onDeleteProactiveRule(rule.ruleId) },
                                        modifier = Modifier.weight(1f),
                                    ) {
                                        Text("Hapus", color = pal.dangerText, fontSize = 11.5.sp, maxLines = 1)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            val schedList = agenda?.schedules.orEmpty()
            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Pengingat & Jadwal Aktif", fontWeight = FontWeight.Bold, color = pal.accent)
                    if (schedList.isEmpty()) {
                        Text(
                            agenda?.agendaText?.ifBlank { "Belum ada pengingat aktif." } ?: "Memuat jadwal...",
                            fontSize = 12.sp,
                            color = pal.textSecondary,
                        )
                    } else {
                        schedList.forEach { s ->
                            Column(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.cardAltBg, RoundedCornerShape(12.dp))
                                    .padding(11.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Row(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.SpaceBetween,
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Text(s.message, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, color = pal.textPrimary, modifier = Modifier.weight(1f))
                                    Surface(
                                        color = if (s.status == "paused") Color(0x33F59E0B) else pal.okText.copy(alpha = 0.16f),
                                        shape = RoundedCornerShape(999.dp),
                                    ) {
                                        Text(
                                            text = if (s.status == "paused") "Paused" else s.freq.uppercase(),
                                            color = if (s.status == "paused") Color(0xFFF59E0B) else pal.okText,
                                            fontSize = 10.sp,
                                            modifier = Modifier.padding(horizontal = 8.dp, vertical = 2.dp),
                                        )
                                    }
                                }
                                Text(
                                    "Berikutnya: ${formatUtcStringToWib(s.nextFireAt)} • ${s.kind.uppercase()}",
                                    fontSize = 11.5.sp,
                                    color = pal.textSecondary,
                                )
                                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                                        OutlinedButton(
                                            onClick = { onDoneAgenda(s.id) },
                                            modifier = Modifier.weight(1f),
                                        ) { Text("Selesai", fontSize = 11.5.sp, maxLines = 1) }
                                        OutlinedButton(
                                            onClick = { onSnoozeAgenda(s.id) },
                                            modifier = Modifier.weight(1f),
                                        ) { Text("Snooze 15m", fontSize = 11.5.sp, maxLines = 1) }
                                    }
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                                        OutlinedButton(
                                            onClick = {
                                                editingSchedId = s.id
                                                schedTitle = s.message
                                                schedMode = if (s.freq == "once") "single" else "routine"
                                                schedFreq = if (s.freq == "once") "daily" else s.freq
                                                schedTime = s.startTime.ifBlank { "07:00" }
                                                if (s.anchorDate.isNotBlank()) schedDate = s.anchorDate
                                                schedDays = s.byWeekday.toSet().ifEmpty { setOf(0, 1, 2, 3, 4) }
                                                schedNag = s.kind == "nag"
                                                showSchedDialog = true
                                            },
                                            modifier = Modifier.weight(1f),
                                        ) {
                                            Text("Edit", fontSize = 11.5.sp, maxLines = 1)
                                        }
                                        OutlinedButton(
                                            onClick = {
                                                val nextSt = if (s.status == "paused") "active" else "paused"
                                                onToggleScheduleStatus(s.id, nextSt)
                                            },
                                            modifier = Modifier.weight(1f),
                                        ) {
                                            Text(if (s.status == "paused") "Aktifkan" else "Jeda", fontSize = 11.5.sp, maxLines = 1)
                                        }
                                        OutlinedButton(
                                            onClick = { onDeleteSchedule(s.id) },
                                            modifier = Modifier.weight(1f),
                                        ) {
                                            Text("Hapus", color = Color(0xFFFCA5A5), fontSize = 11.5.sp, maxLines = 1)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        } else if (section == 2) {
            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Keuangan (${finance?.period ?: "-"})", fontWeight = FontWeight.Bold, color = pal.accent)
                        OutlinedButton(onClick = {
                            blurSensitive = !blurSensitive
                            prefs.finBlurActive = blurSensitive
                        }) {
                            Text(if (blurSensitive) "Tampilkan" else "Blur", fontSize = 11.sp)
                        }
                    }
                    val blurMod = if (blurSensitive) Modifier.blur(8.dp) else Modifier
                    Text(
                        text = finance?.totalBalanceFormatted ?: "Rp0",
                        fontSize = 24.sp,
                        fontWeight = FontWeight.Bold,
                        color = pal.okText,
                        modifier = blurMod,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = blurMod) {
                        Text("+${finance?.incomeFormatted ?: "Rp0"}", fontSize = 12.sp, color = pal.okText)
                        Text("-${finance?.expenseFormatted ?: "Rp0"}", fontSize = 12.sp, color = pal.dangerText)
                    }
                }
            }

            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Catat Cepat", fontWeight = FontWeight.Bold, color = pal.accent)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf("expense" to "Keluar", "income" to "Masuk", "transfer" to "Transfer").forEach { (k, lbl) ->
                            FilterChip(
                                selected = kind == k,
                                onClick = { kind = k },
                                label = { Text(lbl, fontSize = 11.sp) },
                            )
                        }
                    }
                    OutlinedTextField(
                        value = amountRaw,
                        onValueChange = { amountRaw = it.filter { ch -> ch.isDigit() } },
                        label = { Text("Nominal (digit, mis. 25000)") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Box(modifier = Modifier.weight(1f)) {
                            val accName = accounts.firstOrNull { it.accountId == selectedAccId }?.name ?: "Akun"
                            OutlinedButton(onClick = { accMenuOpen = true }, modifier = Modifier.fillMaxWidth()) {
                                Text("Akun: $accName", fontSize = 11.sp, maxLines = 1)
                            }
                            DropdownMenu(expanded = accMenuOpen, onDismissRequest = { accMenuOpen = false }) {
                                accounts.forEach { a ->
                                    DropdownMenuItem(
                                        text = { Text("@${a.name}") },
                                        onClick = { selectedAccId = a.accountId; accMenuOpen = false },
                                    )
                                }
                            }
                        }
                        if (kind == "transfer") {
                            Box(modifier = Modifier.weight(1f)) {
                                val toName = accounts.firstOrNull { it.accountId == selectedToAccId }?.name ?: "Tujuan"
                                OutlinedButton(onClick = { toAccMenuOpen = true }, modifier = Modifier.fillMaxWidth()) {
                                    Text("Ke: $toName", fontSize = 11.sp, maxLines = 1)
                                }
                                DropdownMenu(expanded = toAccMenuOpen, onDismissRequest = { toAccMenuOpen = false }) {
                                    accounts.forEach { a ->
                                        DropdownMenuItem(
                                            text = { Text("Ke @${a.name}") },
                                            onClick = { selectedToAccId = a.accountId; toAccMenuOpen = false },
                                        )
                                    }
                                }
                            }
                        } else {
                            Box(modifier = Modifier.weight(1f)) {
                                val catName = filteredCats.firstOrNull { it.categoryId == selectedCatId }?.name ?: "Kategori"
                                OutlinedButton(onClick = { catMenuOpen = true }, modifier = Modifier.fillMaxWidth()) {
                                    Text(catName, fontSize = 11.sp, maxLines = 1)
                                }
                                DropdownMenu(expanded = catMenuOpen, onDismissRequest = { catMenuOpen = false }) {
                                    filteredCats.forEach { c ->
                                        DropdownMenuItem(
                                            text = { Text(c.name) },
                                            onClick = { selectedCatId = c.categoryId; catMenuOpen = false },
                                        )
                                    }
                                }
                            }
                        }
                    }
                    OutlinedTextField(
                        value = note,
                        onValueChange = { note = it },
                        label = { Text("Catatan (opsional)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Button(
                        onClick = {
                            if (amountRaw.isNotBlank() && selectedAccId > 0) {
                                val amt = amountRaw
                                val n = note
                                amountRaw = ""
                                note = ""
                                onRecordTxn(
                                    kind,
                                    amt,
                                    selectedAccId,
                                    if (kind == "transfer") selectedToAccId else null,
                                    if (kind != "transfer") selectedCatId else null,
                                    n,
                                )
                            }
                        },
                        enabled = amountRaw.isNotBlank() && selectedAccId > 0,
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Simpan ke Ledger")
                    }
                }
            }

            val recentList = finance?.recentTransactions.orEmpty()
            if (recentList.isNotEmpty()) {
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("Transaksi Terbaru", fontWeight = FontWeight.Bold, color = pal.accent)
                        val blurMod = if (blurSensitive) Modifier.blur(7.dp) else Modifier
                        recentList.take(6).forEach { tx ->
                            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                Text(
                                    "${tx.categoryName.ifBlank { tx.kind }} • ${tx.note.ifBlank { "@${tx.accountName}" }}",
                                    fontSize = 12.sp,
                                    modifier = Modifier.weight(1f),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(tx.amountFormatted, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = blurMod)
                            }
                        }
                    }
                }
            }
        } else if (section == 3) {
            var clipInput by remember { mutableStateOf("") }
            var showClearClipConfirm by remember { mutableStateOf(false) }
            var showAutoDialog by remember { mutableStateOf(false) }
            var autoName by remember { mutableStateOf("") }
            var autoType by remember { mutableStateOf("phone_notif") }
            var autoKw by remember { mutableStateOf("") }
            var autoExtra by remember { mutableStateOf("") }
            var autoAiSum by remember { mutableStateOf(false) }
            var autoCooldown by remember { mutableStateOf("15") }

            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Clipboard Sync", fontWeight = FontWeight.Bold, color = pal.accent)
                        if (clipboardItems.isNotEmpty()) {
                            TextButton(onClick = { showClearClipConfirm = true }) {
                                Text("Hapus Semua", fontSize = 11.sp, color = pal.dangerText)
                            }
                        }
                    }
                    if (!clipboardEnabled) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(pal.dangerBg, RoundedCornerShape(10.dp))
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                        ) {
                            Text(
                                text = "Clipboard Sync sedang NONAKTIF di server. Aktifkan di Setup → Fitur.",
                                fontSize = 11.5.sp,
                                color = pal.dangerText,
                            )
                        }
                    } else {
                        Text(
                            text = "Batas riwayat server: $clipboardLimit item • Auto-salin HP: ${if (prefs.autoClipboardSync) "ON" else "OFF"}",
                            fontSize = 11.sp,
                            color = pal.textSecondary,
                        )
                    }
                    OutlinedTextField(
                        value = clipInput,
                        onValueChange = { clipInput = it },
                        label = { Text("Kirim teks ke clipboard...") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Button(
                        onClick = {
                            val t = clipInput.trim()
                            if (t.isNotEmpty()) {
                                onSendClipboard(t)
                                clipInput = ""
                            }
                        },
                        enabled = clipboardEnabled && clipInput.trim().isNotEmpty(),
                        modifier = Modifier.fillMaxWidth(),
                    ) { Text("Kirim ke Clipboard") }

                    if (clipboardItems.isEmpty()) {
                        Text(
                            text = "Belum ada riwayat clipboard.",
                            fontSize = 12.sp,
                            color = pal.textSecondary,
                        )
                    } else {
                        clipboardItems.take(10).forEach { item ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.cardAltBg, RoundedCornerShape(10.dp))
                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text("${item.sourceDevice} • ${item.contentKind}", fontSize = 10.5.sp, color = pal.textSecondary)
                                    Text(item.content, fontSize = 12.5.sp, color = pal.textPrimary, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                }
                                TextButton(onClick = {
                                    if (item.contentHash.isNotBlank()) {
                                        prefs.lastSyncedClipboardHash = item.contentHash
                                    }
                                    copyToSystemClipboard(context, "MyPrivateBot Clipboard", item.content)
                                }) { Text("Salin", fontSize = 11.sp, color = pal.accent) }
                            }
                        }
                    }
                }
            }

            if (showClearClipConfirm) {
                AlertDialog(
                    onDismissRequest = { showClearClipConfirm = false },
                    title = { Text("Hapus Semua Clipboard?") },
                    text = { Text("Seluruh riwayat Clipboard Sync di server akan dihapus.") },
                    confirmButton = {
                        Button(onClick = {
                            showClearClipConfirm = false
                            onClearClipboard()
                        }) { Text("Hapus") }
                    },
                    dismissButton = {
                        TextButton(onClick = { showClearClipConfirm = false }) { Text("Batal") }
                    },
                )
            }

            Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("Automations", fontWeight = FontWeight.Bold, color = pal.accent)
                        OutlinedButton(onClick = { showAutoDialog = true }) { Text("+ Tambah", fontSize = 11.sp) }
                    }
                    if (!automationsEnabled) {
                        Box(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(pal.dangerBg, RoundedCornerShape(10.dp))
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                        ) {
                            Text(
                                text = "Automations Engine sedang NONAKTIF di server. Aktifkan di Setup → Fitur.",
                                fontSize = 11.5.sp,
                                color = pal.dangerText,
                            )
                        }
                    }
                    if (automationRules.isEmpty()) {
                        Text(
                            text = "Belum ada aturan automasi.",
                            fontSize = 12.sp,
                            color = pal.textSecondary,
                        )
                    } else {
                        automationRules.forEach { r ->
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .background(pal.cardAltBg, RoundedCornerShape(10.dp))
                                    .padding(horizontal = 10.dp, vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text(r.name, fontWeight = FontWeight.SemiBold, fontSize = 13.sp, color = pal.textPrimary)
                                    Text(
                                        "${r.eventType} • ${r.conditionSummary} • ${if (r.actionMode == "ai_summarize") "AI" else "Notify"} • ${r.cooldownMin}m",
                                        fontSize = 11.sp,
                                        color = pal.textSecondary,
                                    )
                                }
                                Switch(checked = r.enabled, onCheckedChange = { checked -> onToggleAutomation(r.ruleId, checked) })
                                TextButton(onClick = { onDeleteAutomation(r.ruleId) }) {
                                    Text("Hapus", fontSize = 11.sp, color = pal.dangerText)
                                }
                            }
                        }
                    }
                }
            }

            if (showAutoDialog) {
                AlertDialog(
                    onDismissRequest = { showAutoDialog = false },
                    title = { Text("Tambah Aturan Automasi") },
                    text = {
                        Column(
                            modifier = Modifier.verticalScroll(rememberScrollState()),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            OutlinedTextField(
                                value = autoName,
                                onValueChange = { autoName = it },
                                label = { Text("Nama aturan") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                                listOf(
                                    "phone_notif" to "Notif HP",
                                    "email_important" to "Email",
                                    "desktop_battery" to "Baterai",
                                ).forEach { (k, lbl) ->
                                    FilterChip(selected = autoType == k, onClick = { autoType = k }, label = { Text(lbl, fontSize = 11.sp) })
                                }
                            }
                            OutlinedTextField(
                                value = autoKw,
                                onValueChange = { autoKw = it },
                                label = {
                                    Text(if (autoType == "desktop_battery") "Threshold baterai % (mis. 20)" else "Keywords (pisahkan koma)")
                                },
                                keyboardOptions = if (autoType == "desktop_battery") KeyboardOptions(keyboardType = KeyboardType.Number) else KeyboardOptions.Default,
                                modifier = Modifier.fillMaxWidth(),
                            )
                            if (autoType != "desktop_battery") {
                                OutlinedTextField(
                                    value = autoExtra,
                                    onValueChange = { autoExtra = it },
                                    label = {
                                        Text(if (autoType == "phone_notif") "Filter aplikasi (opsional)" else "Filter pengirim (opsional)")
                                    },
                                    modifier = Modifier.fillMaxWidth(),
                                )
                            }
                            OutlinedTextField(
                                value = autoCooldown,
                                onValueChange = { autoCooldown = it.filter { ch -> ch.isDigit() } },
                                label = { Text("Cooldown (menit)") },
                                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.fillMaxWidth(),
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                FilterChip(
                                    selected = !autoAiSum,
                                    onClick = { autoAiSum = false },
                                    label = { Text("notify", fontSize = 11.sp) },
                                )
                                FilterChip(
                                    selected = autoAiSum,
                                    onClick = { autoAiSum = true },
                                    label = { Text("ai_summarize", fontSize = 11.sp) },
                                )
                            }
                        }
                    },
                    confirmButton = {
                        Button(
                            onClick = {
                                if (autoName.isNotBlank()) {
                                    val cd = (autoCooldown.toIntOrNull() ?: 15).coerceIn(1, 1440)
                                    onCreateAutomation(
                                        autoName.trim(),
                                        autoType,
                                        autoKw.trim(),
                                        autoExtra.trim(),
                                        autoAiSum,
                                        listOf("desktop", "mobile"),
                                        cd,
                                    )
                                    autoName = ""
                                    autoKw = ""
                                    autoExtra = ""
                                    autoCooldown = "15"
                                    autoAiSum = false
                                    showAutoDialog = false
                                }
                            },
                            enabled = autoName.isNotBlank(),
                        ) { Text("Simpan") }
                    },
                    dismissButton = { TextButton(onClick = { showAutoDialog = false }) { Text("Batal") } },
                )
            }
        }
    }

    if (showSchedDialog) {
        AlertDialog(
            onDismissRequest = {
                editingSchedId = null
                showSchedDialog = false
            },
            title = { Text(if (editingSchedId != null) "Edit Pengingat" else "Buat Pengingat Baru") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedTextField(
                        value = schedTitle,
                        onValueChange = { schedTitle = it },
                        label = { Text("Judul (mis. Waktunya absen)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(
                            selected = schedMode == "single",
                            onClick = { schedMode = "single" },
                            label = { Text("Sekali (Single)") },
                        )
                        FilterChip(
                            selected = schedMode == "routine",
                            onClick = { schedMode = "routine" },
                            label = { Text("Rutin (Routine)") },
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedButton(
                            onClick = {
                                val parts = schedTime.split(":")
                                val hh = parts.getOrNull(0)?.toIntOrNull() ?: 7
                                val mm = parts.getOrNull(1)?.toIntOrNull() ?: 0
                                TimePickerDialog(
                                    context,
                                    { _, h, m -> schedTime = String.format(Locale.US, "%02d:%02d", h, m) },
                                    hh,
                                    mm,
                                    true,
                                ).show()
                            },
                            modifier = Modifier.weight(1f),
                        ) {
                            Text("Jam: $schedTime WIB")
                        }
                        if (schedMode == "single") {
                            OutlinedButton(
                                onClick = {
                                    val cal = Calendar.getInstance()
                                    val p = schedDate.split("-")
                                    val y = p.getOrNull(0)?.toIntOrNull() ?: cal.get(Calendar.YEAR)
                                    val m = (p.getOrNull(1)?.toIntOrNull() ?: (cal.get(Calendar.MONTH) + 1)) - 1
                                    val d = p.getOrNull(2)?.toIntOrNull() ?: cal.get(Calendar.DAY_OF_MONTH)
                                    DatePickerDialog(
                                        context,
                                        { _, yy, mm, dd ->
                                            schedDate = String.format(Locale.US, "%04d-%02d-%02d", yy, mm + 1, dd)
                                        },
                                        y,
                                        m,
                                        d,
                                    ).show()
                                },
                                modifier = Modifier.weight(1f),
                            ) {
                                Text(schedDate)
                            }
                        }
                    }

                    if (schedMode == "routine") {
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                            FilterChip(
                                selected = schedFreq == "daily",
                                onClick = { schedFreq = "daily" },
                                label = { Text("Tiap Hari", fontSize = 11.sp) },
                            )
                            FilterChip(
                                selected = schedFreq == "weekly" && schedDays == setOf(0, 1, 2, 3, 4),
                                onClick = {
                                    schedFreq = "weekly"
                                    schedDays = setOf(0, 1, 2, 3, 4)
                                },
                                label = { Text("Sen–Jum", fontSize = 11.sp) },
                            )
                            FilterChip(
                                selected = schedFreq == "weekly" && schedDays != setOf(0, 1, 2, 3, 4),
                                onClick = { schedFreq = "weekly" },
                                label = { Text("Pilih Hari", fontSize = 11.sp) },
                            )
                            FilterChip(
                                selected = schedFreq == "monthly",
                                onClick = { schedFreq = "monthly" },
                                label = { Text("Bulanan", fontSize = 11.sp) },
                            )
                        }
                        if (schedFreq == "weekly") {
                            val dayNames = listOf(0 to "Sen", 1 to "Sel", 2 to "Rab", 3 to "Kam", 4 to "Jum", 5 to "Sab", 6 to "Min")
                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                                dayNames.forEach { (idx, name) ->
                                    val on = idx in schedDays
                                    FilterChip(
                                        selected = on,
                                        onClick = {
                                            schedDays = if (on && schedDays.size > 1) schedDays - idx else schedDays + idx
                                        },
                                        label = { Text(name, fontSize = 11.sp) },
                                    )
                                }
                            }
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text("Nag Mode (Ulang s/d Done)", fontSize = 13.sp, fontWeight = FontWeight.Medium)
                            Text("Bot & notif mengingatkan ulang tiap 10m", fontSize = 10.5.sp, color = pal.textSecondary)
                        }
                        Switch(checked = schedNag, onCheckedChange = { schedNag = it })
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        val cleanT = schedTitle.trim()
                        if (cleanT.isNotEmpty()) {
                            val targetId = editingSchedId
                            val targetKind = if (schedNag) "nag" else "reminder"
                            val targetFreq = if (schedMode == "single") "once" else schedFreq
                            val targetAnchor = if (schedMode == "single") schedDate else null
                            val targetWds = if (schedMode == "routine" && schedFreq == "weekly") schedDays.sorted() else null
                            if (targetId != null) {
                                onUpdateSchedule(targetId, cleanT, targetKind, targetFreq, schedTime, targetAnchor, targetWds)
                            } else {
                                onCreateSchedule(cleanT, schedMode, targetKind, targetFreq, schedTime, targetAnchor, targetWds)
                            }
                            editingSchedId = null
                            schedTitle = ""
                            showSchedDialog = false
                        }
                    },
                    enabled = schedTitle.trim().isNotEmpty(),
                ) {
                    Text(if (editingSchedId != null) "Update" else "Simpan")
                }
            },
            dismissButton = {
                TextButton(onClick = {
                    editingSchedId = null
                    showSchedDialog = false
                }) { Text("Batal") }
            },
        )
    }

    if (showProactiveDialog) {
        AlertDialog(
            onDismissRequest = {
                editingProRuleId = null
                showProactiveDialog = false
            },
            title = { Text(if (editingProRuleId != null) "Edit Check-in Proaktif AI" else "Buat Check-in Proaktif AI") },
            text = {
                Column(
                    modifier = Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    OutlinedTextField(
                        value = proName,
                        onValueChange = { proName = it },
                        label = { Text("Nama aturan (mis. Cek Sore)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = proPopupTitle,
                        onValueChange = { proPopupTitle = it },
                        label = { Text("Judul Pop-up (kosong = nama bot)") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(
                            selected = proTriggerType == "schedule",
                            onClick = { proTriggerType = "schedule" },
                            label = { Text("Jam & Hari") },
                        )
                        FilterChip(
                            selected = proTriggerType == "idle",
                            onClick = { proTriggerType = "idle" },
                            label = { Text("Idle Tanpa Chat") },
                        )
                    }
                    if (proTriggerType == "schedule") {
                        OutlinedButton(
                            onClick = {
                                val parts = proTime.split(":")
                                val hh = parts.getOrNull(0)?.toIntOrNull() ?: 21
                                val mm = parts.getOrNull(1)?.toIntOrNull() ?: 0
                                TimePickerDialog(
                                    context,
                                    { _, h, m -> proTime = String.format(Locale.US, "%02d:%02d", h, m) },
                                    hh,
                                    mm,
                                    true,
                                ).show()
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text("Jam Pemicu: $proTime WIB")
                        }
                        Text("Hari Aktif (kosong = Setiap hari):", fontSize = 11.sp, color = pal.textSecondary)
                        val dayNames = listOf(0 to "Sen", 1 to "Sel", 2 to "Rab", 3 to "Kam", 4 to "Jum", 5 to "Sab", 6 to "Min")
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp), modifier = Modifier.horizontalScroll(rememberScrollState())) {
                            dayNames.forEach { (idx, name) ->
                                val on = idx in proDays
                                FilterChip(
                                    selected = on,
                                    onClick = { proDays = if (on) proDays - idx else proDays + idx },
                                    label = { Text(name, fontSize = 11.sp) },
                                )
                            }
                        }
                    } else {
                        OutlinedTextField(
                            value = proIdleHours,
                            onValueChange = { proIdleHours = it.filter { ch -> ch.isDigit() || ch == '.' } },
                            label = { Text("Durasi tanpa chat (Jam, mis. 6 atau 0.5)") },
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    OutlinedTextField(
                        value = proContext,
                        onValueChange = { proContext = it },
                        label = { Text("Konteks LLM (gunakan {hours} untuk idle)") },
                        minLines = 3,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text("Sertakan Ringkasan Eksekutif", fontSize = 12.5.sp, fontWeight = FontWeight.Medium)
                            Text("Lampirkan Calendar, Todo & Server", fontSize = 10.5.sp, color = pal.textSecondary)
                        }
                        Switch(checked = proIncludeBriefing, onCheckedChange = { proIncludeBriefing = it })
                    }
                }
            },
            confirmButton = {
                val parsedIdle = proIdleHours.toDoubleOrNull()
                val valid = proName.trim().isNotEmpty() && proContext.trim().isNotEmpty() &&
                    (proTriggerType == "schedule" || (parsedIdle != null && parsedIdle > 0.0))
                Button(
                    onClick = {
                        val targetRuleId = editingProRuleId
                        val trigTime = if (proTriggerType == "schedule") proTime else null
                        val trigDays = if (proTriggerType == "schedule") proDays.sorted() else emptyList()
                        val trigIdle = if (proTriggerType == "idle") parsedIdle else null
                        if (targetRuleId != null) {
                            onUpdateProactiveRule(
                                targetRuleId,
                                proName.trim(),
                                proPopupTitle.trim(),
                                proTriggerType,
                                trigTime,
                                trigDays,
                                trigIdle,
                                proContext.trim(),
                                proIncludeBriefing,
                            )
                        } else {
                            onCreateProactiveRule(
                                proName.trim(),
                                proPopupTitle.trim(),
                                proTriggerType,
                                trigTime,
                                trigDays,
                                trigIdle,
                                proContext.trim(),
                                proIncludeBriefing,
                            )
                        }
                        editingProRuleId = null
                        proName = ""
                        proPopupTitle = ""
                        proContext = ""
                        proIncludeBriefing = false
                        showProactiveDialog = false
                    },
                    enabled = valid,
                ) {
                    Text(if (editingProRuleId != null) "Update" else "Simpan")
                }
            },
            dismissButton = {
                TextButton(onClick = {
                    editingProRuleId = null
                    showProactiveDialog = false
                }) { Text("Batal") }
            },
        )
    }
}

@Composable
private fun SettingsTab(
    prefs: PrefsStore,
    themeMode: String,
    onThemeModeChanged: (String) -> Unit,
    notifAccessGranted: Boolean,
    pushConfig: PushConfigData?,
    featureSettings: FeatureSettings = FeatureSettings(),
    onUpdateFeatureSettings: (FeatureSettings) -> Unit = {},
    markdownEnabled: Boolean = true,
    onMarkdownEnabledChanged: (Boolean) -> Unit = {},
    onBrandingChanged: (String, String, String) -> Unit,
    onWallpaperChanged: (String, Float, Float) -> Unit,
    onPaired: (String, String, MobileStateResponse) -> Unit,
    onPushConfigUpdated: (PushConfigData) -> Unit,
    onOpenSetupGuide: () -> Unit,
    onOpenListenerSettings: () -> Unit,
    onStatusMessage: (String) -> Unit,
) {
    val context = LocalContext.current
    val pal = LocalYunoPalette.current
    val scope = rememberCoroutineScope()
    var settingsSection by remember { mutableIntStateOf(0) } // 0=Tampilan, 1=Koneksi, 2=Alarm & Push, 3=Notif & Suara

    var activePreset by remember { mutableStateOf(prefs.launcherPreset) }
    var customNameInput by remember { mutableStateOf(prefs.customBrandName) }
    var avatarPath by remember { mutableStateOf(prefs.customAvatarPath) }
    var wallPath by remember { mutableStateOf(prefs.customWallpaperPath) }
    var wallBlur by remember { mutableStateOf(prefs.wallpaperBlurDp) }
    var wallDim by remember { mutableStateOf(prefs.wallpaperDimAlpha) }

    var urlInput by remember { mutableStateOf(prefs.serverUrl) }
    var pairCode by remember { mutableStateOf("") }
    var manualToken by remember { mutableStateOf(prefs.bearerToken) }

    var sseEnabled by remember { mutableStateOf(prefs.ssePushEnabled) }
    var ntfyUrl by remember(pushConfig) { mutableStateOf(pushConfig?.ntfyUrl.orEmpty()) }
    var ntfyToken by remember { mutableStateOf("") }
    var ntfyEnabled by remember(pushConfig) { mutableStateOf(pushConfig?.ntfyEnabled ?: false) }

    var ringtoneEnabled by remember { mutableStateOf(prefs.reminderRingtoneEnabled) }
    var ringtoneTitle by remember { mutableStateOf(prefs.reminderRingtoneTitle) }
    var popupEnabled by remember { mutableStateOf(prefs.reminderPopupEnabled) }
    var voiceTts by remember { mutableStateOf(prefs.voiceTtsAutoSpeak) }
    var autoClipSync by remember { mutableStateOf(prefs.autoClipboardSync) }

    val installedVersion = remember { AppUpdater.getInstalledVersion(context) }
    var isCheckingUpdate by remember { mutableStateOf(false) }
    var isDownloadingUpdate by remember { mutableStateOf(false) }
    var downloadProgress by remember { mutableStateOf(0f) }
    var latestRelease by remember { mutableStateOf<AppReleaseInfo?>(null) }
    var updateStatusText by remember { mutableStateOf("") }
    var updateErrorText by remember { mutableStateOf("") }
    var needsInstallPermNote by remember { mutableStateOf(false) }
    var downloadedApkFile by remember { mutableStateOf<File?>(null) }

    val qrScannerLauncher = rememberLauncherForActivityResult(ScanContract()) { result ->
        val raw = result.contents?.trim().orEmpty()
        if (raw.isBlank()) return@rememberLauncherForActivityResult
        val parsedObj = runCatching { JSONObject(raw) }.getOrNull()
        val qrUrl = parsedObj?.optString("server_url", "")?.trim()?.trimEnd('/').orEmpty()
        val qrCode = parsedObj?.optString("code", "")?.trim().orEmpty().ifBlank { raw }
        if (qrUrl.isNotBlank()) urlInput = qrUrl
        pairCode = qrCode
        val targetUrl = (if (qrUrl.isNotBlank()) qrUrl else urlInput).trim().trimEnd('/')
        if (targetUrl.isNotBlank() && qrCode.isNotBlank()) {
            scope.launch {
                runCatching {
                    prefs.serverUrl = targetUrl
                    val devName = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
                    val (tok, st) = YunoApiClient.pairDevice(targetUrl, qrCode, prefs.deviceId, devName)
                    prefs.bearerToken = tok
                    manualToken = tok
                    pairCode = ""
                    onStatusMessage("Pairing QR sukses!")
                    onPaired(targetUrl, tok, st)
                }.onFailure {
                    onStatusMessage("Pairing QR gagal: ${it.message}")
                }
            }
        }
    }
    val cameraPermLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) {
            qrScannerLauncher.launch(
                ScanOptions().apply {
                    setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                    setPrompt("Arahkan kamera ke QR Pairing di Web Dashboard")
                    setBeepEnabled(false)
                    setOrientationLocked(true)
                }
            )
        } else {
            onStatusMessage("Izin kamera ditolak untuk Scan QR.")
        }
    }

    val ringtonePickerLauncher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        if (res.resultCode == Activity.RESULT_OK) {
            val uri: Uri? = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
            } else {
                @Suppress("DEPRECATION")
                res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
            }
            if (uri == null) {
                prefs.reminderRingtoneEnabled = false
                ringtoneEnabled = false
                onStatusMessage("Nada pengingat dimatikan (Silent).")
            } else {
                val title = runCatching { RingtoneManager.getRingtone(context, uri)?.getTitle(context) }.getOrNull()
                    ?.ifBlank { "Nada Terpilih" } ?: "Nada Terpilih"
                prefs.reminderRingtoneUri = uri.toString()
                prefs.reminderRingtoneTitle = title
                prefs.reminderRingtoneEnabled = true
                ringtoneTitle = title
                ringtoneEnabled = true
                onStatusMessage("Nada pengingat disetel: $title")
            }
        }
    }

    val audioFilePickerLauncher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            runCatching {
                context.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            val title = uri.lastPathSegment?.substringAfterLast('/')?.ifBlank { "Audio Custom" } ?: "Audio Custom"
            prefs.reminderRingtoneUri = uri.toString()
            prefs.reminderRingtoneTitle = title
            prefs.reminderRingtoneEnabled = true
            ringtoneTitle = title
            ringtoneEnabled = true
            onStatusMessage("File audio custom disetel: $title")
        }
    }

    var notifEnabled by remember { mutableStateOf(prefs.notifEnabled) }
    var allAppsMode by remember { mutableStateOf(prefs.notifAllAppsMode) }
    var blockOtp by remember { mutableStateOf(prefs.blockOtpSensitive) }
    var allowedPkgs by remember { mutableStateOf(prefs.allowedPackages) }
    var appSearch by remember { mutableStateOf("") }
    var installedApps by remember { mutableStateOf<List<InstalledAppEntry>>(emptyList()) }

    val avatarPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) {
            scope.launch(Dispatchers.IO) {
                val saved = LauncherBrandingManager.saveGalleryAvatar(context, uri)
                withContext(Dispatchers.Main) {
                    if (saved != null) {
                        avatarPath = saved
                        onBrandingChanged(activePreset, LauncherBrandingManager.resolveDisplayBrand(prefs), saved)
                        onStatusMessage("Avatar custom diperbarui.")
                    } else {
                        onStatusMessage("Gagal menyimpan foto avatar.")
                    }
                }
            }
        }
    }

    val wallpaperPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) {
            scope.launch(Dispatchers.IO) {
                val saved = LauncherBrandingManager.saveCustomWallpaper(context, uri)
                withContext(Dispatchers.Main) {
                    if (saved != null) {
                        wallPath = saved
                        onWallpaperChanged(saved, wallBlur, wallDim)
                        onStatusMessage("Wallpaper aplikasi diperbarui.")
                    } else {
                        onStatusMessage("Gagal menyimpan wallpaper (maks 12 MB).")
                    }
                }
            }
        }
    }

    LaunchedEffect(Unit) {
        installedApps = withContext(Dispatchers.IO) {
            val pm = context.packageManager
            val launcherIntent = Intent(Intent.ACTION_MAIN, null).apply {
                addCategory(Intent.CATEGORY_LAUNCHER)
            }
            val resolved = pm.queryIntentActivities(launcherIntent, 0)
            resolved
                .mapNotNull { ri ->
                    val pkg = ri.activityInfo?.packageName ?: return@mapNotNull null
                    if (pkg == context.packageName) return@mapNotNull null
                    val lbl = ri.loadLabel(pm).toString().ifBlank { pkg }
                    InstalledAppEntry(pkg, lbl)
                }
                .distinctBy { it.packageName }
                .sortedWith(
                    compareByDescending<InstalledAppEntry> { it.packageName in allowedPkgs }
                        .thenBy { it.label.lowercase() }
                )
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        // Clean segmented sub-navigation inside Setup
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            listOf(
                0 to "Tampilan",
                1 to "Koneksi",
                2 to "Alarm & Push",
                3 to "Notif & Suara",
                4 to "Fitur",
            ).forEach { (idx, label) ->
                SegmentedPillButton(
                    label = label,
                    selected = settingsSection == idx,
                    onClick = { settingsSection = idx },
                )
            }
        }

        when (settingsSection) {
            0 -> {
                // SECTION 0: TEMA GELAP/TERANG, IKON & WALLPAPER CUSTOM
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Tema Tampilan Aplikasi", fontWeight = FontWeight.Bold, color = pal.accent)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            listOf("dark" to "Gelap", "light" to "Terang", "system" to "Sistem").forEach { (mKey, mLabel) ->
                                SegmentedPillButton(
                                    label = mLabel,
                                    selected = themeMode == mKey,
                                    onClick = {
                                        prefs.themeMode = mKey
                                        onThemeModeChanged(mKey)
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }
                }

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Ikon Launcher & Identitas", fontWeight = FontWeight.Bold, color = pal.accent)
                        Text(
                            "Pilih preset ikon & nama yang tampil di App Drawer, lalu atur nama atau foto avatar header & widget.",
                            fontSize = 11.5.sp,
                            color = pal.textSecondary,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            LauncherBrandingManager.PRESETS.forEach { preset ->
                                val isSelected = activePreset == preset.key
                                Card(
                                    colors = CardDefaults.cardColors(
                                        containerColor = if (isSelected) pal.cardAltBg else pal.chipBg,
                                    ),
                                    modifier = Modifier
                                        .weight(1f)
                                        .border(
                                            width = if (isSelected) 1.5.dp else 1.dp,
                                            color = if (isSelected) pal.accent else pal.border,
                                            shape = RoundedCornerShape(14.dp),
                                        )
                                        .clickable {
                                            if (LauncherBrandingManager.applyLauncherPreset(context, preset.key)) {
                                                activePreset = preset.key
                                                onBrandingChanged(preset.key, LauncherBrandingManager.resolveDisplayBrand(prefs), avatarPath)
                                                onStatusMessage("Ikon launcher diubah ke '${preset.label}'.")
                                            }
                                        },
                                ) {
                                    Column(
                                        modifier = Modifier.fillMaxWidth().padding(vertical = 10.dp),
                                        horizontalAlignment = Alignment.CenterHorizontally,
                                        verticalArrangement = Arrangement.spacedBy(6.dp),
                                    ) {
                                        BrandAvatar(presetKey = preset.key, customAvatarPath = "", size = 38.dp)
                                        Text(
                                            text = preset.label,
                                            fontSize = 12.sp,
                                            fontWeight = if (isSelected) FontWeight.Bold else FontWeight.Medium,
                                            color = if (isSelected) pal.textPrimary else pal.textSecondary,
                                        )
                                    }
                                }
                            }
                        }

                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(
                                value = customNameInput,
                                onValueChange = { customNameInput = it },
                                label = { Text("Nama Header & Widget (opsional)") },
                                modifier = Modifier.weight(1f),
                            )
                            Button(
                                onClick = {
                                    prefs.customBrandName = customNameInput
                                    val resolved = LauncherBrandingManager.resolveDisplayBrand(prefs)
                                    onBrandingChanged(activePreset, resolved, avatarPath)
                                    onStatusMessage("Nama tampilan disetel ke '$resolved'.")
                                },
                            ) { Text("Set") }
                        }

                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedButton(
                                onClick = {
                                    avatarPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                                },
                                modifier = Modifier.weight(1f),
                            ) {
                                Text("Pilih Foto Avatar", fontSize = 12.sp)
                            }
                            if (avatarPath.isNotBlank()) {
                                OutlinedButton(
                                    onClick = {
                                        LauncherBrandingManager.clearGalleryAvatar(context)
                                        avatarPath = ""
                                        onBrandingChanged(activePreset, LauncherBrandingManager.resolveDisplayBrand(prefs), "")
                                        onStatusMessage("Avatar dikembalikan ke ikon preset.")
                                    },
                                ) { Text("Reset", fontSize = 12.sp) }
                            }
                        }
                    }
                }

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Wallpaper Aplikasi Custom", fontWeight = FontWeight.Bold, color = pal.accent)
                        Text(
                            "Latar belakang chat, pop-up pengingat, dan halaman aplikasi.",
                            fontSize = 11.5.sp,
                            color = pal.textSecondary,
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Button(
                                onClick = {
                                    wallpaperPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                                },
                                modifier = Modifier.weight(1f),
                            ) {
                                Text(if (wallPath.isBlank()) "Pilih Wallpaper" else "Ganti Wallpaper", fontSize = 12.sp)
                            }
                            if (wallPath.isNotBlank()) {
                                OutlinedButton(
                                    onClick = {
                                        LauncherBrandingManager.clearCustomWallpaper(context)
                                        wallPath = ""
                                        onWallpaperChanged("", wallBlur, wallDim)
                                        onStatusMessage("Wallpaper dihapus (latar gelap default).")
                                    },
                                ) { Text("Hapus", fontSize = 12.sp) }
                            }
                        }
                        if (wallPath.isNotBlank()) {
                            Column {
                                Text("Blur Latar (${wallBlur.toInt()} dp)", fontSize = 12.sp, color = pal.textPrimary)
                                Slider(
                                    value = wallBlur,
                                    onValueChange = {
                                        wallBlur = it
                                        prefs.wallpaperBlurDp = it
                                        onWallpaperChanged(wallPath, it, wallDim)
                                    },
                                    valueRange = 0f..24f,
                                )
                            }
                            Column {
                                Text("Kegelapan Overlay (${(wallDim * 100).toInt()}%)", fontSize = 12.sp, color = pal.textPrimary)
                                Slider(
                                    value = wallDim,
                                    onValueChange = {
                                        wallDim = it
                                        prefs.wallpaperDimAlpha = it
                                        onWallpaperChanged(wallPath, wallBlur, it)
                                    },
                                    valueRange = 0.2f..0.88f,
                                )
                            }
                        }
                    }
                }
            }

            1 -> {
                // SECTION 1: KONEKSI & QR PAIRING
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Koneksi Server & Pairing", fontWeight = FontWeight.Bold, color = pal.accent)
                        OutlinedTextField(
                            value = urlInput,
                            onValueChange = { urlInput = it },
                            label = { Text("Server URL (Tailscale IP / http://127.0.0.1:8000)") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(
                                value = pairCode,
                                onValueChange = { pairCode = it },
                                label = { Text("Kode Pairing") },
                                modifier = Modifier.weight(1f),
                            )
                            Button(
                                onClick = {
                                    scope.launch {
                                        runCatching {
                                            val cleanUrl = urlInput.trim().trimEnd('/')
                                            prefs.serverUrl = cleanUrl
                                            val devName = "${Build.MANUFACTURER} ${Build.MODEL}".trim()
                                            val (tok, st) = YunoApiClient.pairDevice(cleanUrl, pairCode, prefs.deviceId, devName)
                                            prefs.bearerToken = tok
                                            manualToken = tok
                                            pairCode = ""
                                            onStatusMessage("Pairing sukses!")
                                            onPaired(cleanUrl, tok, st)
                                        }.onFailure {
                                            onStatusMessage("Pairing gagal: ${it.message}")
                                        }
                                    }
                                },
                                enabled = pairCode.trim().isNotEmpty(),
                            ) { Text("Pair") }
                            OutlinedButton(
                                onClick = {
                                    val hasCam = ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                                    if (hasCam) {
                                        qrScannerLauncher.launch(
                                            ScanOptions().apply {
                                                setDesiredBarcodeFormats(ScanOptions.QR_CODE)
                                                setPrompt("Arahkan kamera ke QR Pairing di Web Dashboard")
                                                setBeepEnabled(false)
                                                setOrientationLocked(true)
                                            }
                                        )
                                    } else {
                                        cameraPermLauncher.launch(Manifest.permission.CAMERA)
                                    }
                                },
                            ) { Text("Scan QR") }
                        }
                        OutlinedTextField(
                            value = manualToken,
                            onValueChange = { manualToken = it },
                            label = { Text("Bearer Token (terisi otomatis saat Pair)") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedButton(
                            onClick = {
                                prefs.serverUrl = urlInput.trim().trimEnd('/')
                                prefs.bearerToken = manualToken.trim()
                                scope.launch {
                                    runCatching {
                                        val st = YunoApiClient.fetchState(prefs.serverUrl, prefs.bearerToken)
                                        onStatusMessage("Terhubung ke server!")
                                        onPaired(prefs.serverUrl, prefs.bearerToken, st)
                                    }.onFailure {
                                        onStatusMessage("Tes koneksi gagal: ${it.message}")
                                    }
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text("Simpan & Tes Koneksi") }
                        OutlinedButton(
                            onClick = onOpenSetupGuide,
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text("Buka Panduan Setup Awal") }
                    }
                }

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text("Update Aplikasi", fontWeight = FontWeight.Bold, color = pal.accent)
                            Text(
                                "v${installedVersion.versionName} (build ${installedVersion.versionCode})",
                                fontSize = 11.5.sp,
                                color = pal.textSecondary,
                            )
                        }

                        if (updateStatusText.isNotBlank()) {
                            Text(
                                updateStatusText,
                                fontSize = 12.5.sp,
                                color = if (latestRelease?.hasUpdate == true) pal.accent else pal.okText,
                                fontWeight = FontWeight.Medium,
                            )
                        }
                        if (updateErrorText.isNotBlank()) {
                            Text(
                                updateErrorText,
                                fontSize = 12.sp,
                                color = pal.dangerText,
                            )
                        }

                        val rel = latestRelease
                        if (rel != null && rel.hasUpdate) {
                            val sizeMb = if (rel.assetSizeBytes > 0L) {
                                String.format(Locale.US, " • %.1f MB", rel.assetSizeBytes.toDouble() / (1024.0 * 1024.0))
                            } else {
                                ""
                            }
                            Text(
                                "Tersedia v${rel.versionName}${if (rel.versionCode > 0L) " (build ${rel.versionCode})" else ""}$sizeMb",
                                fontSize = 12.5.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = pal.textPrimary,
                            )
                            if (rel.releaseNotes.isNotBlank()) {
                                Text(
                                    rel.releaseNotes,
                                    fontSize = 11.5.sp,
                                    lineHeight = 16.sp,
                                    color = pal.textSecondary,
                                )
                            }
                            if (isDownloadingUpdate) {
                                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                    LinearProgressIndicator(
                                        progress = { downloadProgress.coerceIn(0f, 1f) },
                                        modifier = Modifier.fillMaxWidth(),
                                        color = pal.accent,
                                        trackColor = pal.cardAltBg,
                                    )
                                    Text(
                                        "Mengunduh... ${(downloadProgress * 100).toInt()}%",
                                        fontSize = 11.sp,
                                        color = pal.textSecondary,
                                    )
                                }
                            }
                            if (needsInstallPermNote) {
                                Text(
                                    "Aktifkan izin \"Install aplikasi tidak dikenal\" sekali untuk MyPrivateBot, lalu ketuk \"Unduh & Install\" lagi.",
                                    fontSize = 11.5.sp,
                                    color = pal.textSecondary,
                                )
                            }
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Button(
                                    onClick = {
                                        val existingFile = downloadedApkFile
                                        if (needsInstallPermNote && existingFile != null && existingFile.isFile) {
                                            val installRes = AppUpdater.installApk(context, existingFile)
                                            if (installRes.needsPermission) {
                                                updateStatusText = "Menunggu izin install aplikasi tidak dikenal."
                                            } else if (installRes.started) {
                                                needsInstallPermNote = false
                                                updateErrorText = ""
                                                updateStatusText = "Membuka installer v${rel.versionName}..."
                                            } else {
                                                updateErrorText = installRes.error ?: "Gagal membuka installer."
                                            }
                                            return@Button
                                        }
                                        isDownloadingUpdate = true
                                        downloadProgress = 0f
                                        updateErrorText = ""
                                        needsInstallPermNote = false
                                        scope.launch {
                                            val dlRes = AppUpdater.downloadApk(context, rel) { pct ->
                                                downloadProgress = pct
                                            }
                                            isDownloadingUpdate = false
                                            dlRes.onSuccess { file ->
                                                downloadedApkFile = file
                                                val installRes = AppUpdater.installApk(context, file)
                                                if (installRes.needsPermission) {
                                                    needsInstallPermNote = true
                                                    updateStatusText = "Izin install diperlukan sebelum memasang APK."
                                                } else if (installRes.started) {
                                                    updateStatusText = "Membuka installer v${rel.versionName}..."
                                                } else {
                                                    updateErrorText = installRes.error ?: "Gagal membuka installer APK."
                                                }
                                            }.onFailure { err ->
                                                updateErrorText = err.message ?: "Gagal mengunduh APK."
                                            }
                                        }
                                    },
                                    enabled = !isDownloadingUpdate && rel.downloadUrl.isNotBlank(),
                                    modifier = Modifier.weight(1f),
                                ) {
                                    Text(
                                        when {
                                            isDownloadingUpdate -> "Mengunduh..."
                                            needsInstallPermNote && downloadedApkFile?.isFile == true -> "Lanjut Install"
                                            else -> "Unduh & Install"
                                        },
                                        fontSize = 12.sp,
                                    )
                                }
                                OutlinedButton(
                                    onClick = { AppUpdater.openReleasePage(context, rel.releaseUrl) },
                                ) {
                                    Text("Halaman Rilis", fontSize = 12.sp)
                                }
                            }
                        } else {
                            if (needsInstallPermNote) {
                                Text(
                                    "Aktifkan izin \"Install aplikasi tidak dikenal\" sekali untuk MyPrivateBot saat pemasangan pertama.",
                                    fontSize = 11.5.sp,
                                    color = pal.textSecondary,
                                )
                            }
                        }

                        Row(
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            OutlinedButton(
                                onClick = {
                                    isCheckingUpdate = true
                                    updateErrorText = ""
                                    updateStatusText = ""
                                    needsInstallPermNote = false
                                    scope.launch {
                                        val res = AppUpdater.checkLatestRelease(context)
                                        isCheckingUpdate = false
                                        res.onSuccess { info ->
                                            latestRelease = info
                                            downloadedApkFile = null
                                            updateStatusText = if (info.hasUpdate) {
                                                "Update baru tersedia!"
                                            } else {
                                                "Sudah versi terbaru (v${installedVersion.versionName})."
                                            }
                                        }.onFailure { err ->
                                            latestRelease = null
                                            updateErrorText = err.message ?: "Gagal memeriksa update."
                                        }
                                    }
                                },
                                enabled = !isCheckingUpdate && !isDownloadingUpdate,
                                modifier = Modifier.weight(1f),
                            ) {
                                Text(if (isCheckingUpdate) "Memeriksa..." else "Cek Update", fontSize = 12.sp)
                            }
                            if (rel == null || !rel.hasUpdate) {
                                OutlinedButton(
                                    onClick = { AppUpdater.openReleasePage(context, rel?.releaseUrl.orEmpty()) },
                                ) {
                                    Text("Halaman Rilis", fontSize = 12.sp)
                                }
                            }
                        }
                        Text(
                            "Pemasangan langsung pertama kali memerlukan izin \"Install aplikasi tidak dikenal\" dari pengaturan Android.",
                            fontSize = 11.sp,
                            color = pal.textSecondary,
                        )
                    }
                }
            }

            2 -> {
                // SECTION 2: RINGTONE, POP-UP REMINDER & PUSH INSTAN
                val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
                val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
                val canOverlay = Settings.canDrawOverlays(context)
                val canFullScreen = Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE || nm.canUseFullScreenIntent()
                val canExactAlarm = Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms()

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Alarm Ringtone & Pop-up Pengingat", fontWeight = FontWeight.Bold, color = pal.accent)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Putar Ringtone Saat Pengingat", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Aktif: $ringtoneTitle", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = ringtoneEnabled,
                                onCheckedChange = {
                                    ringtoneEnabled = it
                                    prefs.reminderRingtoneEnabled = it
                                    if (!it) ReminderAudioController.stop()
                                },
                            )
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = {
                                    val curUri = prefs.reminderRingtoneUri.takeIf { it.isNotBlank() }?.let { Uri.parse(it) }
                                    val i = Intent(RingtoneManager.ACTION_RINGTONE_PICKER).apply {
                                        putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, RingtoneManager.TYPE_ALL)
                                        putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, true)
                                        putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
                                        if (curUri != null) putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, curUri)
                                    }
                                    ringtonePickerLauncher.launch(i)
                                },
                                modifier = Modifier.weight(1f),
                            ) { Text("Nada Sistem", fontSize = 11.5.sp) }
                            OutlinedButton(
                                onClick = { audioFilePickerLauncher.launch(arrayOf("audio/*")) },
                                modifier = Modifier.weight(1f),
                            ) { Text("File Audio", fontSize = 11.5.sp) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            OutlinedButton(
                                onClick = {
                                    if (ReminderAudioController.isPlaying()) {
                                        ReminderAudioController.stop()
                                    } else {
                                        ReminderAudioController.playIfEnabled(context, forcePreview = true)
                                    }
                                },
                                modifier = Modifier.weight(1f),
                            ) { Text("Tes Putar / Stop", fontSize = 11.5.sp) }
                            OutlinedButton(
                                onClick = {
                                    val shown = ReminderOverlayService.show(
                                        context,
                                        reminderId = 0,
                                        notifId = 0,
                                        title = "Preview Pop-up",
                                        body = "Waktunya absen pagi — tampilan pop-up pengingat.",
                                    )
                                    if (!shown) {
                                        context.startActivity(
                                            ReminderPopupActivity.createIntent(
                                                context,
                                                reminderId = 0,
                                                notifId = 0,
                                                title = "Preview Pop-up",
                                                body = "Waktunya absen pagi — tampilan pop-up pengingat.",
                                            )
                                        )
                                    }
                                },
                                modifier = Modifier.weight(1f),
                            ) { Text("Preview Pop-up", fontSize = 11.5.sp) }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Pop-up Penuh Gaya SMS Operator", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Muncul di tengah layar walau aplikasi ditutup", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = popupEnabled,
                                onCheckedChange = {
                                    popupEnabled = it
                                    prefs.reminderPopupEnabled = it
                                },
                            )
                        }
                        if (!canOverlay) {
                            OutlinedButton(
                                onClick = {
                                    val ovIntent = Intent(
                                        Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                        Uri.parse("package:${context.packageName}"),
                                    )
                                    context.startActivity(ovIntent)
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("Wajib: Izinkan Tampil di Atas App Lain", fontSize = 11.5.sp, color = pal.dangerText) }
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE && !canFullScreen) {
                            OutlinedButton(
                                onClick = {
                                    val fsIntent = Intent(
                                        Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,
                                        Uri.parse("package:${context.packageName}"),
                                    )
                                    context.startActivity(fsIntent)
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("Izinkan Notifikasi Layar Penuh (Android 14+)", fontSize = 11.5.sp) }
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && !canExactAlarm) {
                            OutlinedButton(
                                onClick = {
                                    val exIntent = Intent(
                                        Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                                        Uri.parse("package:${context.packageName}"),
                                    )
                                    context.startActivity(exIntent)
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) { Text("Izinkan Alarm Tepat Waktu", fontSize = 11.5.sp) }
                        }
                    }
                }

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Push Instan (Tanpa Firebase)", fontWeight = FontWeight.Bold, color = pal.accent)
                        Text(
                            "Membuat alert server (email penting, budget, reminder) masuk ke HP seketika (<1 detik), tanpa menunggu polling 15 menit.\n" +
                                "• Mode 1 (SSE): cukup nyalakan switch di bawah saat terhubung ke server/Tailscale.\n" +
                                "• Mode 2 (ntfy): pasang app ntfy gratis di HP -> buat topik rahasia -> tempel URL-nya di bawah.",
                            fontSize = 11.5.sp,
                            lineHeight = 16.sp,
                            color = pal.textSecondary,
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Push Live SSE via Tailscale", fontSize = 14.sp)
                                Text("Koneksi langsung ke server tanpa pihak ketiga", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = sseEnabled,
                                onCheckedChange = {
                                    sseEnabled = it
                                    prefs.ssePushEnabled = it
                                    YunoPushService.syncServiceState(context)
                                },
                            )
                        }
                        OutlinedTextField(
                            value = ntfyUrl,
                            onValueChange = { ntfyUrl = it },
                            label = { Text("ntfy Topic URL (opsional)") },
                            placeholder = { Text("https://ntfy.sh/topik-pribadi-mu") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = ntfyToken,
                            onValueChange = { ntfyToken = it },
                            label = { Text("ntfy Bearer Token (opsional)") },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text("Aktifkan Webhook ntfy di Server", fontSize = 13.sp)
                            Switch(checked = ntfyEnabled, onCheckedChange = { ntfyEnabled = it })
                        }
                        OutlinedButton(
                            onClick = {
                                scope.launch {
                                    runCatching {
                                        val (cfg, msg) = YunoApiClient.savePushConfig(
                                            prefs.serverUrl,
                                            prefs.bearerToken,
                                            ntfyUrl,
                                            ntfyToken.takeIf { it.isNotBlank() },
                                            ntfyEnabled,
                                            testPush = true,
                                        )
                                        onPushConfigUpdated(cfg)
                                        onStatusMessage(msg ?: "Konfigurasi push tersimpan.")
                                    }.onFailure {
                                        onStatusMessage("Gagal simpan push: ${it.message}")
                                    }
                                }
                            },
                            enabled = manualToken.isNotBlank(),
                            modifier = Modifier.fillMaxWidth(),
                        ) { Text("Simpan & Tes Push ntfy") }
                    }
                }
            }

            3 -> {
                // SECTION 3: TTS & SINKRONISASI NOTIFIKASI HP -> DESKTOP
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Suara & Sinkronisasi Notifikasi HP", fontWeight = FontWeight.Bold, color = pal.accent)
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Bacakan Balasan Voice Note (TTS HP)", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Gunakan speaker HP saat membalas Voice Note", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = voiceTts,
                                onCheckedChange = {
                                    voiceTts = it
                                    prefs.voiceTtsAutoSpeak = it
                                },
                            )
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Izin Notification Listener", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = pal.textPrimary)
                                Text(
                                    if (notifAccessGranted) "Aktif" else "Belum aktif — ketuk tombol untuk aktifkan",
                                    fontSize = 12.sp,
                                    color = if (notifAccessGranted) pal.okText else pal.dangerText,
                                )
                            }
                            OutlinedButton(onClick = onOpenListenerSettings) { Text("Izin Sistem") }
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text("Sinkronkan Notifikasi HP ke Desktop", fontSize = 14.sp, color = pal.textPrimary)
                            Switch(
                                checked = notifEnabled,
                                onCheckedChange = {
                                    notifEnabled = it
                                    prefs.notifEnabled = it
                                },
                            )
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Blokir OTP / PIN / Kode Bank di HP", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Disaring di perangkat sebelum dikirim ke server", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = blockOtp,
                                onCheckedChange = {
                                    blockOtp = it
                                    prefs.blockOtpSensitive = it
                                },
                            )
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Baca Semua Aplikasi (Non-Allowlist)", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Disarankan MATI agar hanya app tercentang yang disinkron", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = allAppsMode,
                                onCheckedChange = {
                                    allAppsMode = it
                                    prefs.notifAllAppsMode = it
                                },
                            )
                        }

                        if (!allAppsMode) {
                            OutlinedTextField(
                                value = appSearch,
                                onValueChange = { appSearch = it },
                                label = { Text("Cari aplikasi untuk diizinkan...") },
                                modifier = Modifier.fillMaxWidth(),
                            )
                            val filtered = installedApps.filter {
                                appSearch.isBlank() ||
                                    it.label.contains(appSearch, ignoreCase = true) ||
                                    it.packageName.contains(appSearch, ignoreCase = true)
                            }.take(40)

                            filtered.forEach { app ->
                                val checked = app.packageName in allowedPkgs
                                Row(
                                    modifier = Modifier
                                        .fillMaxWidth()
                                        .clickable {
                                            val next = if (checked) allowedPkgs - app.packageName else allowedPkgs + app.packageName
                                            allowedPkgs = next
                                            prefs.allowedPackages = next
                                        }
                                        .padding(vertical = 4.dp),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    Checkbox(
                                        checked = checked,
                                        onCheckedChange = { isChk ->
                                            val next = if (isChk) allowedPkgs + app.packageName else allowedPkgs - app.packageName
                                            allowedPkgs = next
                                            prefs.allowedPackages = next
                                        },
                                    )
                                    Spacer(Modifier.width(6.dp))
                                    Column {
                                        Text(app.label, fontSize = 13.sp, color = pal.textPrimary)
                                        Text(app.packageName, fontSize = 11.sp, color = pal.textSecondary)
                                    }
                                }
                            }
                        }
                    }
                }
            }

            4 -> {
                // SECTION 4: PENGATURAN FITUR (SERVER + LOKAL)
                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Fitur Server (Tersinkron)", fontWeight = FontWeight.Bold, color = pal.accent)

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Clipboard Sync", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Sinkronisasi riwayat teks antar perangkat", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = featureSettings.clipboardSyncEnabled,
                                onCheckedChange = {
                                    onUpdateFeatureSettings(featureSettings.copy(clipboardSyncEnabled = it))
                                },
                            )
                        }

                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("Batas Riwayat Clipboard", fontSize = 12.sp, color = pal.textSecondary)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf(20, 50, 100).forEach { lim ->
                                    FilterChip(
                                        selected = featureSettings.clipboardHistoryLimit == lim,
                                        onClick = {
                                            onUpdateFeatureSettings(featureSettings.copy(clipboardHistoryLimit = lim))
                                        },
                                        label = { Text("$lim", fontSize = 12.sp) },
                                    )
                                }
                            }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Automations Engine", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Jalankan aturan event otomatis di server", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = featureSettings.automationsEnabled,
                                onCheckedChange = {
                                    onUpdateFeatureSettings(featureSettings.copy(automationsEnabled = it))
                                },
                            )
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("UI Sandbox (Widget Interaktif)", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Render widget HTML sandbox di dalam chat", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = featureSettings.uiSandboxEnabled,
                                onCheckedChange = {
                                    onUpdateFeatureSettings(featureSettings.copy(uiSandboxEnabled = it))
                                },
                            )
                        }

                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("Tema Widget", fontSize = 12.sp, color = pal.textSecondary)
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf("auto" to "Auto", "dark" to "Dark", "light" to "Light").forEach { (k, lbl) ->
                                    FilterChip(
                                        selected = featureSettings.uiSandboxDefaultTheme == k,
                                        onClick = {
                                            onUpdateFeatureSettings(featureSettings.copy(uiSandboxDefaultTheme = k))
                                        },
                                        label = { Text(lbl, fontSize = 12.sp) },
                                    )
                                }
                            }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Izinkan Widget Kirim Pesan", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Widget boleh mengirim prompt ke chat saat disentuh", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = featureSettings.uiSandboxAllowSend,
                                onCheckedChange = {
                                    onUpdateFeatureSettings(featureSettings.copy(uiSandboxAllowSend = it))
                                },
                            )
                        }
                    }
                }

                Card(colors = CardDefaults.cardColors(containerColor = pal.cardBgTranslucent), modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Text("Preferensi Perangkat (Lokal)", fontWeight = FontWeight.Bold, color = pal.accent)

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Auto-salin Clipboard Masuk", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Salin otomatis teks baru dari perangkat lain ke HP", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = autoClipSync,
                                onCheckedChange = {
                                    autoClipSync = it
                                    prefs.autoClipboardSync = it
                                },
                            )
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(Modifier.weight(1f)) {
                                Text("Render Markdown di Chat", fontSize = 14.sp, color = pal.textPrimary)
                                Text("Tampilkan format heading, tabel, list & callout", fontSize = 11.sp, color = pal.textSecondary)
                            }
                            Switch(
                                checked = markdownEnabled,
                                onCheckedChange = { onMarkdownEnabledChanged(it) },
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun SetupGuideDialog(
    prefs: PrefsStore,
    themeMode: String,
    onThemeModeChanged: (String) -> Unit,
    onBrandingChanged: (String, String) -> Unit,
    onGoToPairingTab: () -> Unit,
    onFinish: () -> Unit,
) {
    val context = LocalContext.current
    val pal = LocalYunoPalette.current
    var step by remember { mutableIntStateOf(0) }
    var chosenPreset by remember { mutableStateOf(prefs.launcherPreset) }

    val nm = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
    var hasPostNotif by remember { mutableStateOf(YunoAlerts.hasPostNotificationPermission(context)) }
    var hasOverlay by remember { mutableStateOf(Settings.canDrawOverlays(context)) }
    var hasExactAlarm by remember {
        mutableStateOf(Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms())
    }
    var hasFullScreen by remember {
        mutableStateOf(Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE || nm.canUseFullScreenIntent())
    }
    val postNotifReq = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok ->
        hasPostNotif = ok
    }

    AlertDialog(
        onDismissRequest = onFinish,
        title = {
            Text("Panduan Setup Awal (${step + 1}/3)", fontWeight = FontWeight.Bold)
        },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when (step) {
                    0 -> {
                        Text(
                            "Selamat datang! Atur tampilan dan ikon utama aplikasi sesuai seleramu.",
                            fontSize = 13.sp,
                            color = pal.textSecondary,
                        )
                        Text("Tema Aplikasi", fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, color = pal.accent)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            listOf("dark" to "Gelap", "light" to "Terang", "system" to "Sistem").forEach { (k, lbl) ->
                                SegmentedPillButton(
                                    label = lbl,
                                    selected = themeMode == k,
                                    onClick = {
                                        prefs.themeMode = k
                                        onThemeModeChanged(k)
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                        Text("Ikon Launcher", fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold, color = pal.accent)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
                            LauncherBrandingManager.PRESETS.forEach { preset ->
                                SegmentedPillButton(
                                    label = preset.label,
                                    selected = chosenPreset == preset.key,
                                    onClick = {
                                        if (LauncherBrandingManager.applyLauncherPreset(context, preset.key)) {
                                            chosenPreset = preset.key
                                            onBrandingChanged(preset.key, LauncherBrandingManager.resolveDisplayBrand(prefs))
                                        }
                                    },
                                    modifier = Modifier.weight(1f),
                                )
                            }
                        }
                    }

                    1 -> {
                        Text(
                            "Hubungkan HP ke server Assistant:",
                            fontSize = 13.5.sp,
                            fontWeight = FontWeight.SemiBold,
                            color = pal.textPrimary,
                        )
                        Text(
                            "1. Buka Web Dashboard server di browser laptop/PC.\n" +
                                "2. Klik '+ Buat Pairing Code (5 Menit)' untuk memunculkan QR Code.\n" +
                                "3. Buka tab Setup -> Koneksi -> tekan 'Scan QR' (atau ketik kode manual).",
                            fontSize = 12.5.sp,
                            lineHeight = 18.sp,
                            color = pal.textSecondary,
                        )
                        OutlinedButton(onClick = onGoToPairingTab, modifier = Modifier.fillMaxWidth()) {
                            Text("Buka Tab Koneksi & Scan QR Sekarang")
                        }
                    }

                    else -> {
                        Text(
                            "Aktifkan izin agar alarm pengingat & pop-up layar penuh tetap muncul meski aplikasi ditutup:",
                            fontSize = 12.5.sp,
                            color = pal.textSecondary,
                        )
                        OutlinedButton(
                            onClick = {
                                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                                    postNotifReq.launch(Manifest.permission.POST_NOTIFICATIONS)
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(if (hasPostNotif) "✓ Izin Notifikasi Aktif" else "1. Aktifkan Izin Notifikasi")
                        }
                        OutlinedButton(
                            onClick = {
                                context.startActivity(
                                    Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${context.packageName}"))
                                )
                                hasOverlay = Settings.canDrawOverlays(context)
                            },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(if (hasOverlay) "✓ Pop-up Atas App Aktif" else "2. Izinkan Pop-up Atas App (Wajib)")
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                            OutlinedButton(
                                onClick = {
                                    context.startActivity(
                                        Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:${context.packageName}"))
                                    )
                                    hasFullScreen = nm.canUseFullScreenIntent()
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text(if (hasFullScreen) "✓ Notifikasi Layar Penuh Aktif" else "3. Izinkan Layar Penuh (Android 14+)")
                            }
                        }
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                            OutlinedButton(
                                onClick = {
                                    context.startActivity(
                                        Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.parse("package:${context.packageName}"))
                                    )
                                    hasExactAlarm = am.canScheduleExactAlarms()
                                },
                                modifier = Modifier.fillMaxWidth(),
                            ) {
                                Text(if (hasExactAlarm) "✓ Alarm Tepat Waktu Aktif" else "4. Izinkan Alarm Tepat Waktu")
                            }
                        }
                    }
                }
            }
        },
        confirmButton = {
            if (step < 2) {
                Button(onClick = { step += 1 }) { Text("Lanjut") }
            } else {
                Button(onClick = onFinish) { Text("Mulai Pakai") }
            }
        },
        dismissButton = {
            if (step > 0) {
                TextButton(onClick = { step -= 1 }) { Text("Kembali") }
            } else {
                TextButton(onClick = onFinish) { Text("Lewati") }
            }
        },
    )
}
