package com.myprivatebot.mobile.data

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.File
import java.io.FileOutputStream
import java.net.HttpURLConnection
import java.net.URL

data class InstalledAppVersion(
    val versionName: String,
    val versionCode: Long,
)

data class AppReleaseInfo(
    val versionName: String,
    val versionCode: Long,
    val releaseUrl: String,
    val releaseNotes: String,
    val assetName: String,
    val downloadUrl: String,
    val assetSizeBytes: Long,
    val hasUpdate: Boolean,
)

data class ApkInstallResult(
    val started: Boolean,
    val needsPermission: Boolean = false,
    val error: String? = null,
)

object AppUpdater {
    private const val REPO_OWNER = "dian-dwi-78"
    private const val REPO_NAME = "MyPrivateBot"
    private const val LATEST_RELEASE_API = "https://api.github.com/repos/$REPO_OWNER/$REPO_NAME/releases/latest"
    private const val RELEASES_PAGE_URL = "https://github.com/$REPO_OWNER/$REPO_NAME/releases/latest"
    private const val USER_AGENT = "MyPrivateBot-Android"
    private const val UPDATES_DIR = "updates"

    fun getInstalledVersion(context: Context): InstalledAppVersion {
        val pkgInfo = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.packageManager.getPackageInfo(
                context.packageName,
                PackageManager.PackageInfoFlags.of(0),
            )
        } else {
            @Suppress("DEPRECATION")
            context.packageManager.getPackageInfo(context.packageName, 0)
        }
        val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            pkgInfo.longVersionCode
        } else {
            @Suppress("DEPRECATION")
            pkgInfo.versionCode.toLong()
        }
        val name = pkgInfo.versionName?.trim().orEmpty().ifBlank { "1.0" }
        return InstalledAppVersion(versionName = name, versionCode = code)
    }

    suspend fun checkLatestRelease(context: Context): Result<AppReleaseInfo> = withContext(Dispatchers.IO) {
        runCatching {
            val installed = getInstalledVersion(context)
            val conn = (URL(LATEST_RELEASE_API).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 15_000
                readTimeout = 20_000
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("User-Agent", USER_AGENT)
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val bodyText = stream?.bufferedReader()?.use { it.readText() }.orEmpty()
            conn.disconnect()

            if (code == 404) {
                throw IllegalStateException("Belum ada rilis GitHub yang dipublikasikan.")
            }
            if (code !in 200..299) {
                val msg = runCatching { JSONObject(bodyText).optString("message") }.getOrNull().orEmpty()
                throw IllegalStateException(
                    if (msg.isNotBlank()) "GitHub API HTTP $code: $msg" else "Gagal memeriksa rilis (HTTP $code).",
                )
            }

            val json = JSONObject(bodyText)
            val rawTag = json.optString("tag_name", "").trim()
            val remoteVersionName = rawTag.removePrefix("v").removePrefix("V").trim().ifBlank {
                json.optString("name", "").removePrefix("v").removePrefix("V").trim()
            }
            if (remoteVersionName.isBlank()) {
                throw IllegalStateException("Versi rilis tidak ditemukan.")
            }

            val releaseBody = json.optString("body", "").trim()
            val remoteVersionCode = parseVersionCode(releaseBody, remoteVersionName)
            val releaseUrl = json.optString("html_url", "").trim().ifBlank { RELEASES_PAGE_URL }

            val assets = json.optJSONArray("assets")
            var chosenName = ""
            var chosenUrl = ""
            var chosenSize = 0L
            var chosenRank = Int.MAX_VALUE
            if (assets != null) {
                for (i in 0 until assets.length()) {
                    val asset = assets.optJSONObject(i) ?: continue
                    val name = asset.optString("name", "").trim()
                    if (!name.endsWith(".apk", ignoreCase = true)) continue
                    val dlUrl = asset.optString("browser_download_url", "").trim()
                    if (dlUrl.isBlank()) continue
                    val lower = name.lowercase()
                    val rank = when {
                        lower.contains("myprivatebot") -> 0
                        lower.contains("release") -> 1
                        else -> 2
                    }
                    if (rank < chosenRank) {
                        chosenRank = rank
                        chosenName = name
                        chosenUrl = dlUrl
                        chosenSize = asset.optLong("size", 0L)
                    }
                }
            }

            val hasUpdate = if (remoteVersionName.equals(installed.versionName, ignoreCase = true)) {
                false
            } else if (remoteVersionCode > 0L) {
                remoteVersionCode > installed.versionCode
            } else {
                true
            }

            val shortNotes = releaseBody
                .lineSequence()
                .map { it.trim() }
                .filter { line ->
                    line.isNotBlank() &&
                        !line.startsWith("versionCode=", ignoreCase = true) &&
                        !line.startsWith("versionName=", ignoreCase = true)
                }
                .take(4)
                .joinToString("\n")
                .take(360)

            AppReleaseInfo(
                versionName = remoteVersionName,
                versionCode = remoteVersionCode,
                releaseUrl = releaseUrl,
                releaseNotes = shortNotes,
                assetName = chosenName,
                downloadUrl = chosenUrl,
                assetSizeBytes = chosenSize,
                hasUpdate = hasUpdate,
            )
        }
    }

    suspend fun downloadApk(
        context: Context,
        release: AppReleaseInfo,
        onProgress: (Float) -> Unit,
    ): Result<File> = withContext(Dispatchers.IO) {
        runCatching {
            if (release.downloadUrl.isBlank()) {
                throw IllegalStateException("File APK tidak tersedia pada rilis ini.")
            }
            val dir = File(context.cacheDir, UPDATES_DIR).apply { mkdirs() }
            dir.listFiles()?.forEach { oldFile ->
                if (oldFile.isFile && oldFile.name.endsWith(".apk", ignoreCase = true)) {
                    runCatching { oldFile.delete() }
                }
            }

            val safeName = release.assetName
                .ifBlank { "MyPrivateBot-v${release.versionName}.apk" }
                .replace(Regex("[^a-zA-Z0-9._-]"), "_")
                .let { if (it.endsWith(".apk", ignoreCase = true)) it else "$it.apk" }
            val outFile = File(dir, safeName)

            var currentUrl = release.downloadUrl
            var redirects = 0
            var conn: HttpURLConnection? = null
            try {
                while (true) {
                    val c = (URL(currentUrl).openConnection() as HttpURLConnection).apply {
                        requestMethod = "GET"
                        connectTimeout = 20_000
                        readTimeout = 60_000
                        instanceFollowRedirects = true
                        setRequestProperty("User-Agent", USER_AGENT)
                    }
                    val code = c.responseCode
                    if (code in setOf(301, 302, 303, 307, 308) && redirects < 6) {
                        val loc = c.getHeaderField("Location").orEmpty()
                        c.disconnect()
                        if (loc.isBlank()) throw IllegalStateException("Redirect URL kosong saat mengunduh APK.")
                        currentUrl = URL(URL(currentUrl), loc).toString()
                        redirects++
                        continue
                    }
                    if (code !in 200..299) {
                        c.disconnect()
                        throw IllegalStateException("Gagal mengunduh APK (HTTP $code).")
                    }
                    conn = c
                    break
                }

                val activeConn = conn ?: throw IllegalStateException("Koneksi unduhan tidak tersedia.")
                val totalBytes = activeConn.contentLengthLong.takeIf { it > 0L } ?: release.assetSizeBytes
                var downloaded = 0L
                var lastProgress = -1f

                BufferedInputStream(activeConn.inputStream).use { input ->
                    FileOutputStream(outFile).use { output ->
                        val buffer = ByteArray(16 * 1024)
                        while (true) {
                            val read = input.read(buffer)
                            if (read == -1) break
                            output.write(buffer, 0, read)
                            downloaded += read
                            if (totalBytes > 0L) {
                                val pct = (downloaded.toFloat() / totalBytes.toFloat()).coerceIn(0f, 1f)
                                if (pct - lastProgress >= 0.01f || pct >= 1f) {
                                    lastProgress = pct
                                    withContext(Dispatchers.Main) { onProgress(pct) }
                                }
                            }
                        }
                        output.flush()
                    }
                }
                if (!outFile.isFile || outFile.length() == 0L) {
                    throw IllegalStateException("File APK hasil unduhan kosong.")
                }
                withContext(Dispatchers.Main) { onProgress(1f) }
                outFile
            } finally {
                conn?.disconnect()
            }
        }
    }

    fun installApk(context: Context, apkFile: File): ApkInstallResult {
        if (!apkFile.isFile || apkFile.length() == 0L) {
            return ApkInstallResult(started = false, error = "File APK tidak ditemukan.")
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !context.packageManager.canRequestPackageInstalls()) {
            return runCatching {
                val settingsIntent = Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:${context.packageName}"),
                ).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(settingsIntent)
                ApkInstallResult(started = false, needsPermission = true)
            }.getOrElse {
                ApkInstallResult(started = false, error = "Gagal membuka pengaturan izin install: ${it.message}")
            }
        }

        return runCatching {
            val contentUri = FileProvider.getUriForFile(
                context,
                "${context.packageName}.fileprovider",
                apkFile,
            )
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(contentUri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(installIntent)
            ApkInstallResult(started = true)
        }.getOrElse {
            ApkInstallResult(started = false, error = "Gagal membuka installer APK: ${it.message}")
        }
    }

    fun openReleasePage(context: Context, url: String = RELEASES_PAGE_URL) {
        val target = url.trim().ifBlank { RELEASES_PAGE_URL }
        runCatching {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(target)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
        }
    }

    private fun parseVersionCode(releaseBody: String, versionName: String): Long {
        val bodyMatch = Regex("""(?im)^\s*versionCode\s*=\s*(\d+)\s*$""").find(releaseBody)
        if (bodyMatch != null) {
            bodyMatch.groupValues.getOrNull(1)?.toLongOrNull()?.let { if (it > 0L) return it }
        }
        val semverMatch = Regex("""^(\d+)\.(\d+)\.(\d+)$""").find(versionName.trim())
        if (semverMatch != null) {
            val major = semverMatch.groupValues[1].toLongOrNull() ?: return 0L
            val minor = semverMatch.groupValues[2].toLongOrNull() ?: return 0L
            val patch = semverMatch.groupValues[3].toLongOrNull() ?: return 0L
            return major * 10_000L + minor * 100L + patch
        }
        return 0L
    }
}
