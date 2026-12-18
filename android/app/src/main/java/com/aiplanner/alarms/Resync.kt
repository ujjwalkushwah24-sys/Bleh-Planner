package com.aiplanner.alarms

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.aiplanner.data.ApiClient
import com.aiplanner.data.CheckInAckDto
import com.aiplanner.data.SessionStore
import java.time.LocalDate

/**
 * Shared alarm resync: fetch the user's upcoming tasks from the backend
 * and (re)arm exact alarms. Used at boot, after login, and as a one-time
 * WorkManager job so alarms survive reboots/app kills without the UI.
 * Returns false when the backend is unreachable (caller may retry).
 */
suspend fun resyncAlarms(ctx: Context): Boolean {
    if (!SessionStore.restore(ctx)) return false
    return try {
        val user = ApiClient.service.me()
        ApiClient.currentUser = user
        val today = LocalDate.now()
        // 7 days is plenty of lead for alarms; halves payload vs 14.
        val tasks = ApiClient.service.listTasks(
            today.toString(), today.plusDays(7).toString())
        AlarmScheduler.ensureChannel(ctx, user.alarm_ringtone.takeIf { it != "default" })
        tasks.forEach { AlarmScheduler.schedule(ctx, it) }
        // Plan-level reminders for the WHOLE tree: scope=all flattens
        // every depth in one call, so nested plans' own reminders arm too.
        runCatching { ApiClient.service.listPlans("all") }.getOrNull()?.forEach {
            AlarmScheduler.schedulePlan(ctx, it)
        }
        true
    } catch (e: Exception) {
        // Backend offline (common right after boot: Wi-Fi not up yet).
        // OneTimeWork retry below covers that case.
        false
    }
}

class ResyncWorker(appCtx: Context, params: WorkerParameters) : CoroutineWorker(appCtx, params) {
    override suspend fun doWork(): Result {
        // Retry generously: at boot the network may take a while.
        return if (resyncAlarms(applicationContext) || runAttemptCount >= 5) {
            Result.success()
        } else {
            Result.retry()
        }
    }
}

class CheckInsWorker(appCtx: Context, params: WorkerParameters) : CoroutineWorker(appCtx, params) {
    override suspend fun doWork(): Result {
        if (!SessionStore.restore(applicationContext)) return Result.success()
        return try {
            // Ack only after the notification posted; any failure ->
            // retry so the check-in is redelivered, never lost.
            var allPosted = true
            ApiClient.service.checkIns().check_ins.forEach { c ->
                if (AlarmScheduler.notifyCheckIn(applicationContext, c.title, c.message)) {
                    ApiClient.service.ackCheckIn(CheckInAckDto(c.task_id, c.date))
                } else {
                    allPosted = false
                }
            }
            if (allPosted) Result.success() else Result.retry()
        } catch (e: Exception) {
            Result.retry()
        }
    }
}

object SyncScheduler {
    private const val RESYNC = "alarm_resync"
    private const val CHECKINS = "checkins"

    /** WorkManager is explicitly initialized (auto-init removed in the
     *  manifest). Ensure it here so boot receivers — which run before
     *  MainActivity — can enqueue without an IllegalStateException. */
    @Synchronized
    private fun wm(ctx: Context): WorkManager {
        val app = ctx.applicationContext
        runCatching { WorkManager.initialize(app, androidx.work.Configuration.Builder().build()) }
        return WorkManager.getInstance(app)
    }

    private var lastResyncMs = 0L

    /** One-shot resync, debounced to at most once per 30s: onResume fires
     *  on every permission-dialog round-trip, and each REPLACE re-runs a
     *  full 14-day fetch + re-arms every alarm. Boot/login paths call this
     *  directly with force=true so first wiring is never delayed. */
    fun enqueueResync(ctx: Context, force: Boolean = false) {
        val nowMs = System.currentTimeMillis()
        if (!force && nowMs - lastResyncMs < 30_000) return
        lastResyncMs = nowMs
        val req = OneTimeWorkRequestBuilder<ResyncWorker>().build()
        wm(ctx).enqueueUniqueWork(RESYNC, ExistingWorkPolicy.REPLACE, req)
    }

    /** Periodic proactive check-ins (~15 min floor imposed by WorkManager).
     *  30 min instead of 15: halves background radio wake-ups; check-ins
     *  are polite nudges, not time-critical alarms. */
    fun enqueueCheckIns(ctx: Context) {
        val req = androidx.work.PeriodicWorkRequestBuilder<CheckInsWorker>(30, java.util.concurrent.TimeUnit.MINUTES)
            .build()
        wm(ctx).enqueueUniquePeriodicWork(
            CHECKINS, androidx.work.ExistingPeriodicWorkPolicy.UPDATE, req)
    }
}

class BootResyncReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED ||
            intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            SyncScheduler.enqueueResync(context)
        }
    }
}
