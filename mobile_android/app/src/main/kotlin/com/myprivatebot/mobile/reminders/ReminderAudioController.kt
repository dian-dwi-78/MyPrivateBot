package com.myprivatebot.mobile.reminders

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.net.Uri
import android.os.Handler
import android.os.Looper
import com.myprivatebot.mobile.data.PrefsStore

object ReminderAudioController {
    private var mediaPlayer: MediaPlayer? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private val autoStopRunnable = Runnable { stop() }

    @Synchronized
    fun playIfEnabled(context: Context, forcePreview: Boolean = false) {
        val prefs = PrefsStore(context)
        if (!forcePreview && !prefs.reminderRingtoneEnabled) return

        stop()
        val appCtx = context.applicationContext
        val uriStr = prefs.reminderRingtoneUri.trim()
        val candidates = buildList {
            if (uriStr.isNotBlank()) add(Uri.parse(uriStr))
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)?.let { add(it) }
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)?.let { add(it) }
            RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE)?.let { add(it) }
        }

        for (uri in candidates) {
            try {
                val mp = MediaPlayer().apply {
                    setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_ALARM)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                            .build()
                    )
                    setDataSource(appCtx, uri)
                    isLooping = !forcePreview
                    prepare()
                    start()
                }
                mediaPlayer = mp
                mainHandler.removeCallbacks(autoStopRunnable)
                mainHandler.postDelayed(autoStopRunnable, if (forcePreview) 8_000L else 55_000L)
                return
            } catch (_: Throwable) {
                // Try next URI candidate cleanly
            }
        }
    }

    @Synchronized
    fun isPlaying(): Boolean {
        return try {
            mediaPlayer?.isPlaying == true
        } catch (_: Throwable) {
            false
        }
    }

    @Synchronized
    fun stop() {
        mainHandler.removeCallbacks(autoStopRunnable)
        val mp = mediaPlayer
        mediaPlayer = null
        if (mp != null) {
            try {
                if (mp.isPlaying) mp.stop()
            } catch (_: Throwable) {
            }
            try {
                mp.release()
            } catch (_: Throwable) {
            }
        }
    }
}
