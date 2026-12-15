package com.myprivatebot.mobile.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

@Immutable
data class YunoPalette(
    val isDark: Boolean,
    val bg: Color,
    val barBg: Color,
    val barBgTranslucent: Color,
    val cardBg: Color,
    val cardBgTranslucent: Color,
    val cardAltBg: Color,
    val chipBg: Color,
    val chipSelectedBg: Color,
    val border: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val accent: Color,
    val onAccent: Color,
    val userBubble: Color,
    val userBubbleText: Color,
    val codeBg: Color,
    val codeHeaderBg: Color,
    val italicText: Color,
    val okText: Color,
    val dangerText: Color,
    val dangerBg: Color,
)

val DarkYunoPalette = YunoPalette(
    isDark = true,
    bg = Color(0xFF0B1117),
    barBg = Color(0xFF121A23),
    barBgTranslucent = Color(0xD9121A23),
    cardBg = Color(0xFF121A23),
    cardBgTranslucent = Color(0xE6121A23),
    cardAltBg = Color(0xFF18222E),
    chipBg = Color(0xFF121A23),
    chipSelectedBg = Color(0xFF06B6D4),
    border = Color(0xFF22303E),
    textPrimary = Color(0xFFF1F5F9),
    textSecondary = Color(0xFF94A3B8),
    accent = Color(0xFF06B6D4),
    onAccent = Color(0xFFFFFFFF),
    userBubble = Color(0xFF0891B2),
    userBubbleText = Color(0xFFFFFFFF),
    codeBg = Color(0xFF070B10),
    codeHeaderBg = Color(0xFF0F1722),
    italicText = Color(0xFF67E8F9),
    okText = Color(0xFF34D399),
    dangerText = Color(0xFFF87171),
    dangerBg = Color(0xFF3B1219),
)

val LightYunoPalette = YunoPalette(
    isDark = false,
    bg = Color(0xFFEEF3F7),
    barBg = Color(0xFFFFFFFF),
    barBgTranslucent = Color(0xE8FFFFFF),
    cardBg = Color(0xFFFFFFFF),
    cardBgTranslucent = Color(0xF2FFFFFF),
    cardAltBg = Color(0xFFF6F9FC),
    chipBg = Color(0xFFFFFFFF),
    chipSelectedBg = Color(0xFF06B6D4),
    border = Color(0xFFCfdBE6),
    textPrimary = Color(0xFF1E293B),
    textSecondary = Color(0xFF64748B),
    accent = Color(0xFF06B6D4),
    onAccent = Color(0xFFFFFFFF),
    userBubble = Color(0xFF06B6D4),
    userBubbleText = Color(0xFFFFFFFF),
    codeBg = Color(0xFFF1F5F9),
    codeHeaderBg = Color(0xFFE2E8F0),
    italicText = Color(0xFF0E7490),
    okText = Color(0xFF059669),
    dangerText = Color(0xFFDC2626),
    dangerBg = Color(0xFFFEE2E2),
)

val LocalYunoPalette = staticCompositionLocalOf { LightYunoPalette }

private val DarkColorScheme = darkColorScheme(
    primary = primaryDark,
    onPrimary = Color(0xFFFFFFFF),
    primaryContainer = primaryContainerDark,
    onPrimaryContainer = Color(0xFFF1F5F9),
    secondary = secondaryDark,
    tertiary = tertiaryDark,
    background = bgDark,
    onBackground = Color(0xFFF1F5F9),
    surface = surfaceDark,
    onSurface = Color(0xFFF1F5F9),
    surfaceVariant = surfaceVariantDark,
    onSurfaceVariant = Color(0xFF94A3B8),
    outline = Color(0xFF324558),
    error = crimsonAccent,
)

private val LightColorScheme = lightColorScheme(
    primary = Color(0xFF06B6D4),
    onPrimary = Color.White,
    primaryContainer = Color(0xFFE0F7FA),
    onPrimaryContainer = Color(0xFF0E7490),
    secondary = Color(0xFF0891B2),
    tertiary = Color(0xFF10B981),
    background = Color(0xFFEEF3F7),
    onBackground = Color(0xFF1E293B),
    surface = Color(0xFFFFFFFF),
    onSurface = Color(0xFF1E293B),
    surfaceVariant = Color(0xFFF6F9FC),
    onSurfaceVariant = Color(0xFF64748B),
    outline = Color(0xFFCfdBE6),
)

@Composable
fun YunoMobileTheme(
    darkTheme: Boolean = true,
    dynamicColor: Boolean = false,
    content: @Composable () -> Unit,
) {
    val palette = if (darkTheme) DarkYunoPalette else LightYunoPalette
    val colorScheme = when {
        dynamicColor && Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            val context = LocalContext.current
            if (darkTheme) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        }
        darkTheme -> DarkColorScheme
        else -> LightColorScheme
    }

    CompositionLocalProvider(LocalYunoPalette provides palette) {
        MaterialTheme(
            colorScheme = colorScheme,
            typography = Typography,
            content = content,
        )
    }
}
