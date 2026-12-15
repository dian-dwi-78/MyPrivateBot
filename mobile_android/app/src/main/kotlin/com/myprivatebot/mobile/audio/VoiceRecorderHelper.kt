package com.myprivatebot.mobile.audio

import android.content.Context
import android.media.MediaRecorder
import android.os.Build
import android.util.Base64
import java.io.File

class VoiceRecorderHelper(private val context: Context) {
    private var recorder: MediaRecorder? = null
    private var outFile: File? = null

    fun startRecording(): Boolean {
        stopSilently()
        return try {
            val file = File(context.cacheDir, "yuno_voice_${System.currentTimeMillis()}.m4a")
            val mr = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                MediaRecorder(context)
            } else {
                @Suppress("DEPRECATION")
                MediaRecorder()
            }
            mr.apply {
                setAudioSource(MediaRecorder.AudioSource.MIC)
                setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                setAudioSamplingRate(16000)
                setAudioEncodingBitRate(64000)
                setOutputFile(file.absolutePath)
                prepare()
                start()
            }
            outFile = file
            recorder = mr
            true
        } catch (_: Throwable) {
            stopSilently()
            false
        }
    }

    fun stopAndReadBase64(): String? {
        return try {
            recorder?.apply {
                stop()
                release()
            }
            recorder = null
            val bytes = outFile?.takeIf { it.exists() }?.readBytes()
            outFile?.delete()
            outFile = null
            if (bytes != null && bytes.isNotEmpty()) {
                Base64.encodeToString(bytes, Base64.NO_WRAP)
            } else {
                null
            }
        } catch (_: Throwable) {
            stopSilently()
            null
        }
    }

    fun stopSilently() {
        try {
            recorder?.reset()
            recorder?.release()
        } catch (_: Throwable) {
        }
        recorder = null
        outFile?.delete()
        outFile = null
    }
}
