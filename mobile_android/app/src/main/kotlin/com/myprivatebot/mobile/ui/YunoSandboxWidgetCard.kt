package com.myprivatebot.mobile.ui

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Color as AndroidColor
import android.net.Uri
import android.os.SystemClock
import android.util.LruCache
import android.view.MotionEvent
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.myprivatebot.mobile.data.MobileUiDocument
import com.myprivatebot.mobile.data.YunoApiClient
import com.myprivatebot.mobile.ui.theme.LocalYunoPalette
import java.io.ByteArrayInputStream
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicLong

private const val WIDGET_MIN_HEIGHT_DP = 120
private const val WIDGET_MAX_HEIGHT_DP = 1200
private const val TOUCH_RECENCY_WINDOW_MS = 2000L
private const val SEND_COOLDOWN_MS = 800L
private const val MAX_SEND_CHARS = 16384

private object WidgetDocumentCache {
    private val docs = LruCache<String, MobileUiDocument>(64)
    private val heights = LruCache<String, Int>(64)

    fun key(serverUrl: String, widgetId: String, themeKey: String): String =
        "${serverUrl.trim().trimEnd('/')}|$widgetId|$themeKey"

    @Synchronized
    fun getDoc(key: String): MobileUiDocument? = docs.get(key)

    @Synchronized
    fun putDoc(key: String, doc: MobileUiDocument) {
        docs.put(key, doc)
    }

    @Synchronized
    fun getHeight(widgetId: String): Int? = heights.get(widgetId)

    @Synchronized
    fun putHeight(widgetId: String, heightDp: Int) {
        heights.put(widgetId, heightDp)
    }
}

private fun constantTimeEquals(a: String, b: String): Boolean {
    if (a.isEmpty() || b.isEmpty()) return false
    return MessageDigest.isEqual(
        a.toByteArray(Charsets.UTF_8),
        b.toByteArray(Charsets.UTF_8),
    )
}

private class YunoWidgetJsBridge(
    private val webView: WebView,
    private val lastTouchElapsedMs: AtomicLong,
    private val onResizeMain: (Int) -> Unit,
    private val onSendMessageMain: (String) -> Unit,
    private val onOpenLinkMain: (Uri) -> Unit,
) {
    @Volatile
    var expectedToken: String = ""

    @Volatile
    var expectedWidgetId: String = ""

    @Volatile
    var allowSend: Boolean = false

    @Volatile
    var isSendingNow: Boolean = false

    private val lastSendElapsedMs = AtomicLong(0L)

    private fun isAuthorized(tok: String?, wid: String?): Boolean {
        val expectedTok = expectedToken
        val expectedWid = expectedWidgetId
        if (expectedTok.isEmpty() || expectedWid.isEmpty()) return false
        if (tok.isNullOrEmpty() || wid != expectedWid) return false
        return constantTimeEquals(tok, expectedTok)
    }

    private fun hasRecentUserTouch(): Boolean {
        val lastTouch = lastTouchElapsedMs.get()
        if (lastTouch <= 0L) return false
        val delta = SystemClock.elapsedRealtime() - lastTouch
        return delta in 0L..TOUCH_RECENCY_WINDOW_MS
    }

    @JavascriptInterface
    fun onResize(tok: String, wid: String, heightPx: Int) {
        if (!isAuthorized(tok, wid)) return
        val clamped = heightPx.coerceIn(WIDGET_MIN_HEIGHT_DP, WIDGET_MAX_HEIGHT_DP)
        webView.post {
            onResizeMain(clamped)
        }
    }

    @JavascriptInterface
    fun onSendMessage(tok: String, wid: String, text: String) {
        if (!allowSend) return
        if (!isAuthorized(tok, wid)) return
        if (!hasRecentUserTouch()) return
        val trimmed = text.trim()
        if (trimmed.isEmpty() || trimmed.length > MAX_SEND_CHARS) return
        if (isSendingNow) return

        val now = SystemClock.elapsedRealtime()
        val prev = lastSendElapsedMs.get()
        if (now - prev < SEND_COOLDOWN_MS) return
        if (!lastSendElapsedMs.compareAndSet(prev, now)) return

        webView.post {
            if (allowSend && !isSendingNow) {
                onSendMessageMain(trimmed)
            }
        }
    }

    @JavascriptInterface
    fun onOpenLink(tok: String, wid: String, url: String) {
        if (!isAuthorized(tok, wid)) return
        if (!hasRecentUserTouch()) return
        val uri = runCatching { Uri.parse(url.trim()) }.getOrNull() ?: return
        val scheme = uri.scheme?.lowercase().orEmpty()
        if ((scheme != "http" && scheme != "https") || uri.host.isNullOrBlank()) return

        webView.post {
            onOpenLinkMain(uri)
        }
    }
}

@SuppressLint("SetJavaScriptEnabled", "ClickableViewAccessibility")
@Composable
fun YunoSandboxWidgetCard(
    widgetId: String,
    title: String,
    initialHeightDp: Int,
    themeKey: String,
    serverUrl: String,
    bearerToken: String,
    isSending: Boolean,
    onSendWidgetPrompt: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    val pal = LocalYunoPalette.current
    val cleanTheme = if (themeKey.trim().lowercase() == "light") "light" else "dark"
    val cacheKey = remember(serverUrl, widgetId, cleanTheme) {
        WidgetDocumentCache.key(serverUrl, widgetId, cleanTheme)
    }

    var doc by remember(cacheKey) { mutableStateOf(WidgetDocumentCache.getDoc(cacheKey)) }
    var isLoading by remember(cacheKey) { mutableStateOf(doc == null) }
    var errorMsg by remember(cacheKey) { mutableStateOf<String?>(null) }
    var retryNonce by remember { mutableIntStateOf(0) }

    var heightDp by remember(widgetId) {
        mutableIntStateOf(
            (WidgetDocumentCache.getHeight(widgetId) ?: initialHeightDp)
                .coerceIn(WIDGET_MIN_HEIGHT_DP, WIDGET_MAX_HEIGHT_DP),
        )
    }

    val latestIsSending = rememberUpdatedState(isSending)
    val latestOnSendPrompt = rememberUpdatedState(onSendWidgetPrompt)

    LaunchedEffect(cacheKey, bearerToken, retryNonce) {
        val cached = WidgetDocumentCache.getDoc(cacheKey)
        if (cached != null) {
            doc = cached
            isLoading = false
            errorMsg = null
            return@LaunchedEffect
        }
        if (serverUrl.isBlank() || bearerToken.isBlank()) {
            isLoading = false
            errorMsg = "Server belum dikonfigurasi."
            return@LaunchedEffect
        }
        isLoading = true
        errorMsg = null
        runCatching {
            YunoApiClient.fetchUiWidgetDocument(
                baseUrl = serverUrl,
                token = bearerToken,
                widgetId = widgetId,
                theme = cleanTheme,
            )
        }.onSuccess { fetched ->
            if (fetched.srcdoc.isBlank()) {
                errorMsg = "Konten widget kosong."
            } else {
                WidgetDocumentCache.putDoc(cacheKey, fetched)
                doc = fetched
                if (WidgetDocumentCache.getHeight(widgetId) == null) {
                    heightDp = fetched.height.coerceIn(WIDGET_MIN_HEIGHT_DP, WIDGET_MAX_HEIGHT_DP)
                }
            }
            isLoading = false
        }.onFailure { err ->
            errorMsg = err.message?.ifBlank { "Gagal memuat widget." } ?: "Gagal memuat widget."
            isLoading = false
        }
    }

    val displayTitle = (doc?.title?.takeIf { it.isNotBlank() } ?: title).ifBlank { "Widget" }

    Column(
        modifier = modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(pal.codeBg)
            .border(1.dp, pal.border, RoundedCornerShape(14.dp)),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .background(pal.codeHeaderBg)
                .padding(horizontal = 12.dp, vertical = 7.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = "Widget: $displayTitle",
                fontSize = 11.5.sp,
                fontWeight = FontWeight.SemiBold,
                color = pal.textPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier
                    .weight(1f)
                    .padding(end = 8.dp),
            )
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(pal.chipBg)
                    .border(1.dp, pal.border, RoundedCornerShape(999.dp))
                    .padding(horizontal = 8.dp, vertical = 2.dp),
            ) {
                Text(
                    text = "Sandbox",
                    fontSize = 10.sp,
                    fontWeight = FontWeight.Medium,
                    color = pal.accent,
                )
            }
        }

        val currentDoc = doc
        when {
            isLoading && currentDoc == null -> {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(min = 120.dp)
                        .padding(16.dp),
                    horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    CircularProgressIndicator(
                        modifier = Modifier.size(16.dp),
                        strokeWidth = 2.dp,
                        color = pal.accent,
                    )
                    Text(
                        text = "Memuat widget...",
                        fontSize = 12.sp,
                        color = pal.textSecondary,
                        modifier = Modifier.padding(start = 10.dp),
                    )
                }
            }

            errorMsg != null && currentDoc == null -> {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .background(pal.dangerBg)
                        .padding(12.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        text = errorMsg.orEmpty(),
                        fontSize = 12.sp,
                        color = pal.dangerText,
                    )
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(pal.chipBg)
                            .border(1.dp, pal.border, RoundedCornerShape(999.dp))
                            .clickable { retryNonce++ }
                            .padding(horizontal = 12.dp, vertical = 5.dp),
                    ) {
                        Text(
                            text = "Coba lagi",
                            fontSize = 11.5.sp,
                            fontWeight = FontWeight.Medium,
                            color = pal.accent,
                        )
                    }
                }
            }

            currentDoc != null -> {
                var webViewRef by remember { mutableStateOf<WebView?>(null) }
                var bridgeRef by remember { mutableStateOf<YunoWidgetJsBridge?>(null) }

                bridgeRef?.isSendingNow = latestIsSending.value
                bridgeRef?.allowSend = currentDoc.allowSend

                DisposableEffect(Unit) {
                    onDispose {
                        webViewRef?.let { wv ->
                            runCatching {
                                wv.stopLoading()
                                wv.removeJavascriptInterface("YunoAndroidBridge")
                                wv.setOnTouchListener(null)
                                wv.loadUrl("about:blank")
                                wv.destroy()
                            }
                        }
                        webViewRef = null
                        bridgeRef = null
                    }
                }

                AndroidView(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(heightDp.dp),
                    factory = { ctx ->
                        val touchTracker = AtomicLong(0L)
                        WebView(ctx).apply {
                            layoutParams = ViewGroup.LayoutParams(
                                ViewGroup.LayoutParams.MATCH_PARENT,
                                ViewGroup.LayoutParams.MATCH_PARENT,
                            )
                            setBackgroundColor(AndroidColor.TRANSPARENT)
                            isVerticalScrollBarEnabled = false
                            isHorizontalScrollBarEnabled = false
                            overScrollMode = View.OVER_SCROLL_NEVER

                            settings.apply {
                                javaScriptEnabled = true
                                allowFileAccess = false
                                allowContentAccess = false
                                domStorageEnabled = false
                                databaseEnabled = false
                                setSupportMultipleWindows(false)
                                javaScriptCanOpenWindowsAutomatically = false
                                mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                            }

                            webViewClient = object : WebViewClient() {
                                override fun shouldInterceptRequest(
                                    view: WebView?,
                                    request: WebResourceRequest?,
                                ): WebResourceResponse? {
                                    val url = request?.url ?: return emptyWebResource()
                                    val raw = url.toString()
                                    val scheme = url.scheme?.lowercase().orEmpty()
                                    val allowed = raw.equals("about:blank", ignoreCase = true) ||
                                        raw.equals("about:srcdoc", ignoreCase = true) ||
                                        scheme == "data" ||
                                        scheme == "blob"
                                    return if (allowed) null else emptyWebResource()
                                }

                                override fun shouldOverrideUrlLoading(
                                    view: WebView?,
                                    request: WebResourceRequest?,
                                ): Boolean = true
                            }

                            setOnTouchListener { _, event ->
                                when (event.actionMasked) {
                                    MotionEvent.ACTION_DOWN,
                                    MotionEvent.ACTION_UP,
                                    -> touchTracker.set(SystemClock.elapsedRealtime())
                                }
                                false
                            }

                            val bridge = YunoWidgetJsBridge(
                                webView = this,
                                lastTouchElapsedMs = touchTracker,
                                onResizeMain = { newHeight ->
                                    heightDp = newHeight
                                    WidgetDocumentCache.putHeight(widgetId, newHeight)
                                },
                                onSendMessageMain = { text ->
                                    if (currentDoc.allowSend && !latestIsSending.value) {
                                        latestOnSendPrompt.value(text)
                                    }
                                },
                                onOpenLinkMain = { uri ->
                                    runCatching {
                                        val intent = Intent(Intent.ACTION_VIEW, uri).apply {
                                            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                                        }
                                        ctx.startActivity(intent)
                                    }
                                },
                            )
                            bridge.isSendingNow = latestIsSending.value
                            bridge.allowSend = currentDoc.allowSend
                            addJavascriptInterface(bridge, "YunoAndroidBridge")

                            bridgeRef = bridge
                            webViewRef = this
                        }
                    },
                    update = { wv ->
                        bridgeRef?.isSendingNow = latestIsSending.value
                        bridgeRef?.allowSend = currentDoc.allowSend
                        val loadKey = "${currentDoc.widgetId}|${currentDoc.bridgeToken}|${currentDoc.allowSend}"
                        if (wv.tag != loadKey) {
                            bridgeRef?.apply {
                                expectedToken = currentDoc.bridgeToken
                                expectedWidgetId = currentDoc.widgetId
                                allowSend = currentDoc.allowSend
                            }
                            wv.tag = loadKey
                            wv.loadDataWithBaseURL(
                                null,
                                currentDoc.srcdoc,
                                "text/html",
                                "UTF-8",
                                null,
                            )
                        }
                    },
                )
            }
        }
    }
}

private fun emptyWebResource(): WebResourceResponse =
    WebResourceResponse("text/plain", "utf-8", ByteArrayInputStream(ByteArray(0)))
