package com.myprivatebot.mobile.branding

import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import com.myprivatebot.mobile.data.PrefsStore
import java.io.File

data class LauncherPreset(
    val key: String,
    val label: String,
    val aliasClassName: String,
)

object LauncherBrandingManager {
    val PRESETS = listOf(
        LauncherPreset("mpb", "MyPrivateBot", "com.myprivatebot.mobile.LauncherMyPrivateBot"),
        LauncherPreset("assistant", "Assistant", "com.myprivatebot.mobile.LauncherAssistant"),
    )

    fun applyLauncherPreset(context: Context, key: String): Boolean {
        val target = PRESETS.firstOrNull { it.key == key } ?: return false
        val pm = context.applicationContext.packageManager
        val pkg = context.applicationContext.packageName

        pm.setComponentEnabledSetting(
            ComponentName(pkg, target.aliasClassName),
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED,
            PackageManager.DONT_KILL_APP,
        )
        PRESETS.filter { it.key != target.key }.forEach { other ->
            pm.setComponentEnabledSetting(
                ComponentName(pkg, other.aliasClassName),
                PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                PackageManager.DONT_KILL_APP,
            )
        }
        PrefsStore(context).launcherPreset = target.key
        return true
    }

    fun resolveDisplayBrand(prefs: PrefsStore): String {
        val custom = prefs.customBrandName.trim()
        if (custom.isNotBlank()) return custom
        return PRESETS.firstOrNull { it.key == prefs.launcherPreset }?.label ?: "MyPrivateBot"
    }

    fun saveGalleryAvatar(context: Context, uri: Uri): String? {
        return try {
            val outFile = File(context.applicationContext.filesDir, "custom_avatar.img")
            val bytes = context.applicationContext.contentResolver.openInputStream(uri)?.use { it.readBytes() }
            if (bytes == null || bytes.isEmpty() || bytes.size > 5 * 1024 * 1024) return null
            outFile.writeBytes(bytes)
            PrefsStore(context).customAvatarPath = outFile.absolutePath
            outFile.absolutePath
        } catch (_: Throwable) {
            null
        }
    }

    fun clearGalleryAvatar(context: Context) {
        val prefs = PrefsStore(context)
        val p = prefs.customAvatarPath
        if (p.isNotBlank()) {
            runCatching { File(p).delete() }
        }
        prefs.customAvatarPath = ""
    }

    fun saveCustomWallpaper(context: Context, uri: Uri): String? {
        return try {
            val outFile = File(context.applicationContext.filesDir, "custom_wallpaper.img")
            val bytes = context.applicationContext.contentResolver.openInputStream(uri)?.use { it.readBytes() }
            if (bytes == null || bytes.isEmpty() || bytes.size > 12 * 1024 * 1024) return null
            outFile.writeBytes(bytes)
            PrefsStore(context).customWallpaperPath = outFile.absolutePath
            outFile.absolutePath
        } catch (_: Throwable) {
            null
        }
    }

    fun clearCustomWallpaper(context: Context) {
        val prefs = PrefsStore(context)
        val p = prefs.customWallpaperPath
        if (p.isNotBlank()) {
            runCatching { File(p).delete() }
        }
        prefs.customWallpaperPath = ""
    }
}
