package com.myprivatebot.mobile

import com.myprivatebot.mobile.notifications.YunoNotificationListenerService
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PrivacyFilterTest {
    @Test
    fun blocksSensitiveOtpAndTransactionPins() {
        assertTrue(YunoNotificationListenerService.isSensitiveOtpText("Bank", "Kode OTP Anda 123456"))
        assertTrue(YunoNotificationListenerService.isSensitiveOtpText("Auth", "Your verification code is 9988"))
        assertTrue(YunoNotificationListenerService.isSensitiveOtpText("Alert", "Jangan bagikan PIN transaksi"))
        assertFalse(YunoNotificationListenerService.isSensitiveOtpText("HRD", "Undangan interview besok pukul 09:00"))
    }

    @Test
    fun filtersTrivialNoiseNotifications() {
        assertTrue(YunoNotificationListenerService.isNoiseNotification("WhatsApp", "Checking for new messages"))
        assertTrue(YunoNotificationListenerService.isNoiseNotification("WhatsApp", "3 pesan baru dari 2 chat"))
        assertTrue(YunoNotificationListenerService.isNoiseNotification("System", "Downloading..."))
        assertFalse(YunoNotificationListenerService.isNoiseNotification("Alice", "Besok rapat jam 10 ya"))
    }
}
