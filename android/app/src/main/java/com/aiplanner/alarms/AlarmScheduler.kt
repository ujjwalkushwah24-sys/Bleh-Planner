package com.aiplanner.alarms

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.aiplanner.data.ApiClient
import com.aiplanner.data.TaskDto
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId

/**
 * Schedules exact alarms (AlarmManager.setExactAndAllowWhileIdle) so task
 * alerts fire on time even in Doze. Alarms re-arm after reboot via
 * BootReceiver; notifications use the user's chosen ringtone channel.
 */
object AlarmScheduler {
    const val CHANNEL_ID = "task_alerts"

    fun ensureChannel(ctx: Context, soundUri: String? = null) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            val channel = NotificationChannel(
                CHANNEL_ID, "Task alarms", NotificationManager.IMPORTANCE_HIGH
            ).apply {
                description = "Alerts for scheduled tasks"
                if (!soundUri.isNullOrBlank() && soundUri != "default") {
                    setSound(android.net.Uri.parse(soundUri), null)
                }
            }
            nm.createNotificationChannel(channel)
        }
    }

    // Android 8+ plays the CHANNEL's sound, not the notification's:
    // per-notification setSound() is ignored. A channel's sound is
    // immutable after creation, so each distinct tone needs its own
    // channel id. Ids are namespaced by the tone's hash, created lazily
    // on first alarm with that tone.
    fun channelIdForTone(tone: String?): String {
        if (tone.isNullOrBlank() || tone == "default") return CHANNEL_ID
        return "task_tone_" + tone.hashCode().toUInt().toString(16)
    }

    fun ensureToneChannel(ctx: Context, tone: String?) {
        if (tone.isNullOrBlank() || tone == "default") {
            ensureChannel(ctx)
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = ctx.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(
                NotificationChannel(
                    channelIdForTone(tone), "Task alarms", NotificationManager.IMPORTANCE_HIGH
                ).apply {
                    description = "Alerts for scheduled tasks"
                    runCatching { setSound(android.net.Uri.parse(tone), null) }
                }
            )
        }
    }

    // PendingIntent request-code namespaces (ids must never collide):
    //   task alarm        = task.id
    //   task notification = task.id + 500_000
    //   plan alarm        = 1_000_000 + plan.id
    //   plan notification = 2_000_000 + plan.id
    private const val NOTIF_OFFSET = 500_000
    private const val PLAN_ALARM_BASE = 1_000_000
    private const val PLAN_NOTIF_BASE = 2_000_000

    /** Arm one trigger. Prefer setAlarmClock: ColorOS re-batches
     *  setExactAndAllowWhileIdle alarms into a 1h window even with the
     *  exact-alarm permission (seen in dumpsys: window=+1h), but clock
     *  alarms must fire on time. Falls back gracefully without it. */
    private fun setExact(ctx: Context, triggerMillis: Long, pi: PendingIntent) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        try {
            val show = PendingIntent.getActivity(
                ctx, 0,
                Intent(ctx, com.aiplanner.MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            am.setAlarmClock(AlarmManager.AlarmClockInfo(triggerMillis, show), pi)
        } catch (e: SecurityException) {
            try {
                am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMillis, pi)
            } catch (e2: SecurityException) {
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, triggerMillis, pi)
            }
        }
    }

    /** Effective-value-aware scheduling. Alarm and notification are
     *  *separate* triggers with their own offsets and tones; either can
     *  be enabled alone. Both use exact alarms. */
    fun schedule(ctx: Context, task: TaskDto) {
        val user = com.aiplanner.data.ApiClient.currentUser
        if (user != null && !user.notifications_enabled) return
        val date = LocalDate.parse(task.date)
        val start = LocalTime.parse(task.start_time.take(8))
        val baseMillis = LocalDateTime.of(date, start)
            .atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        val now = System.currentTimeMillis()

        fun arm(code: Int, triggerMillis: Long, kind: String, tone: String?, body: String) {
            if (triggerMillis <= now) return
            val intent = Intent(ctx, AlarmReceiver::class.java).apply {
                putExtra("task_id", task.id)
                putExtra("title", task.title)
                putExtra("category", task.category)
                putExtra("kind", kind)
                putExtra("body", body)
                tone?.takeIf { it.isNotBlank() && it != "default" }?.let { putExtra("sound", it) }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            val pi = PendingIntent.getBroadcast(ctx, code, intent, flags)
            setExact(ctx, triggerMillis, pi)
        }

        if (task.effective_alarm_enabled) {
            arm(task.id,
                baseMillis - task.effective_alarm_minutes_before * 60_000L,
                "alarm", task.effective_alarm_ringtone,
                "Starting now (${task.category})")
        }
        // Per-category/weekday notification rules (Settings/chat): most
        // specific match wins (exact-day pref over category-wide pref).
        val dayIdx = date.dayOfWeek.value - 1 // Mon=0 .. Sun=6
        val catPrefs = user?.notification_prefs.orEmpty().filter { it.category == task.category }
        val notifAllowed = (catPrefs.firstOrNull { it.weekday == dayIdx }
            ?: catPrefs.firstOrNull { it.weekday == null })?.enabled ?: true
        if (task.effective_notification_enabled && notifAllowed) {
            arm(task.id + NOTIF_OFFSET,
                baseMillis - task.effective_notification_minutes_before * 60_000L,
                "notification", task.effective_notification_ringtone,
                "Upcoming: ${task.title} (${task.category})")
        }
    }

    /** Plan-level reminder from its scheduled_date/start_time + effective
     *  alerts - same split as tasks, own PendingIntent namespace. */
    fun schedulePlan(ctx: Context, plan: com.aiplanner.data.PlanDto) {
        val user = com.aiplanner.data.ApiClient.currentUser
        if (user != null && !user.notifications_enabled) return
        val dateStr = plan.scheduled_date ?: return
        val startStr = plan.start_time ?: "09:00:00"
        val date = runCatching { LocalDate.parse(dateStr) }.getOrNull() ?: return
        val start = runCatching { LocalTime.parse(startStr.take(8)) }.getOrNull() ?: return
        val baseMillis = LocalDateTime.of(date, start)
            .atZone(ZoneId.systemDefault()).toInstant().toEpochMilli()
        val now = System.currentTimeMillis()

        fun arm(code: Int, triggerMillis: Long, kind: String, tone: String?, body: String) {
            if (triggerMillis <= now) return
            val intent = Intent(ctx, AlarmReceiver::class.java).apply {
                putExtra("task_id", -plan.id) // negative id: a plan, not a task
                putExtra("title", plan.title)
                putExtra("category", plan.category)
                putExtra("kind", kind)
                putExtra("body", body)
                tone?.takeIf { it.isNotBlank() && it != "default" }?.let { putExtra("sound", it) }
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
            val pi = PendingIntent.getBroadcast(ctx, code, intent, flags)
            setExact(ctx, triggerMillis, pi)
        }

        if (plan.effective_alarm_enabled) {
            arm(PLAN_ALARM_BASE + plan.id,
                baseMillis - plan.effective_alarm_minutes_before * 60_000L,
                "alarm", plan.effective_alarm_ringtone, "Plan starting now")
        }
        if (plan.effective_notification_enabled) {
            arm(PLAN_NOTIF_BASE + plan.id,
                baseMillis - plan.effective_notification_minutes_before * 60_000L,
                "notification", plan.effective_notification_ringtone,
                "Upcoming plan: ${plan.title}")
        }
    }

    /** @return true only if the notification actually posted. Callers ack
     * the check-in on the backend only then, so a failed notify retries
     * next tick instead of silently losing the check-in. */
    fun notifyCheckIn(ctx: Context, title: String, message: String): Boolean {
        ensureToneChannel(ctx, ApiClient.currentUser?.notification_ringtone)
        val notif = NotificationCompat.Builder(ctx, channelIdForTone(ApiClient.currentUser?.notification_ringtone))
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(message))
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .build()
        return try {
            NotificationManagerCompat.from(ctx).notify(9001, notif)
            true
        } catch (e: SecurityException) {
            Log.w("AlarmScheduler", "check-in notify denied (no POST_NOTIFICATIONS?)", e)
            false
        }
    }

    fun cancel(ctx: Context, taskId: Int) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        listOf(taskId, taskId + NOTIF_OFFSET).forEach { code ->
            val intent = Intent(ctx, AlarmReceiver::class.java)
            val pi = PendingIntent.getBroadcast(ctx, code, intent, flags)
            am.cancel(pi)
        }
    }
}

class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val title = intent.getStringExtra("title") ?: "Task"
        val category = intent.getStringExtra("category") ?: ""
        val kind = intent.getStringExtra("kind") ?: "alarm"
        val body = intent.getStringExtra("body")
            ?: if (category.isNotBlank()) "Starting now ($category)" else "Starting now"
        val taskId = intent.getIntExtra("task_id", 0)
        // Distinct notification id per kind so alarm + reminder for the
        // same item (or a plan vs its task) never overwrite each other.
        val notifId = when {
            taskId < 0 -> if (kind == "notification") -taskId + 3_000_000 else -taskId + 2_000_000
            kind == "notification" -> taskId + 500_000
            else -> taskId
        }

        val tone = intent.getStringExtra("sound")
        AlarmScheduler.ensureToneChannel(context, tone)
        val notif = NotificationCompat.Builder(context, AlarmScheduler.channelIdForTone(tone))
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title)
            .setContentText(body)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            .apply {
                // Pre-Oreo fallback; on Oreo+ the channel carries the sound.
                tone?.let { runCatching { setSound(android.net.Uri.parse(it)) } }
            }
            .build()
        try {
            NotificationManagerCompat.from(context).notify(notifId, notif)
        } catch (e: SecurityException) {
            // POST_NOTIFICATIONS denied - nothing to do.
        }
    }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED) {
            // Enqueue a one-time WorkManager resync (runs even if the app
            // is never opened; retries until the backend/network is back).
            SyncScheduler.enqueueResync(context, force = true)
        }
    }
}
