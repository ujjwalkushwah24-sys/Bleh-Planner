package com.aiplanner

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.work.Configuration
import androidx.work.WorkManager
import com.aiplanner.alarms.AlarmScheduler
import com.aiplanner.alarms.SyncScheduler
import com.aiplanner.data.ApiClient
import com.aiplanner.data.SessionStore
import com.aiplanner.data.UserUpdateDto
import com.aiplanner.ui.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private enum class Tab(val label: String, val icon: String) {
    PLANNER("Planner", "▦"), DASHBOARD("Dashboard", "▥"),
    CHAT("AI Chat", "✦"), SETTINGS("Settings", "⚙")
}

class MainActivity : ComponentActivity() {
    // Permission grants wire everything up: returning from system
    // Settings with exact alarms now allowed re-arms all alarms.
    override fun onResume() {
        super.onResume()
        requestExactAlarmPermission()
        SyncScheduler.enqueueResync(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        requestNotificationPermission()
        requestExactAlarmPermission()
        AlarmScheduler.ensureChannel(this)
        // Explicit WorkManager init (auto-init removed in the manifest);
        // done here so session restore order is deterministic.
        runCatching {
            WorkManager.initialize(this, Configuration.Builder().build())
        }

        setContent {
            var themePref by remember { mutableStateOf<String?>(null) }
            val ctx = LocalContext.current
            val systemDark = androidx.compose.foundation.isSystemInDarkTheme()
            val scheme = when (themePref) {
                "dark" -> darkColorScheme()
                "light" -> lightColorScheme()
                else -> if (systemDark) darkColorScheme() else lightColorScheme()
            }
            // Status-bar icons must follow the theme; otherwise light
            // theme shows white icons on a white bar (invisible clock).
            LaunchedEffect(scheme) {
                val isDark = scheme == darkColorScheme()
                @Suppress("DEPRECATION")
                window.statusBarColor = android.graphics.Color.TRANSPARENT
                @Suppress("DEPRECATION")
                window.decorView.systemUiVisibility = if (isDark) 0 else
                    android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR
            }
            MaterialTheme(colorScheme = scheme) {
                val authVm: AuthViewModel = viewModel()
                val plannerVm: PlannerViewModel = viewModel()
                val chatVm: ChatViewModel = viewModel()
                val dashVm: DashboardViewModel = viewModel()
                var tab by remember { mutableStateOf(Tab.CHAT) }
                var booting by remember { mutableStateOf(true) }
                var planChat by remember { mutableStateOf<com.aiplanner.data.PlanDto?>(null) }
                val user by authVm.user.collectAsState()
                val scope = rememberCoroutineScope()

                plannerVm.onMutated = {
                    plannerVm.planTasks.value.forEach { AlarmScheduler.schedule(ctx, it) }
                }

                LaunchedEffect(Unit) {
                    val ok = authVm.restore(ctx)
                    if (ok) {
                        themePref = authVm.user.value?.theme
                        chatVm.onActionsExecuted = { plannerVm.refresh(); dashVm.load() }
                        // Background systems: boot-resync of alarms +
                        // periodic proactive check-ins while app closed.
                        SyncScheduler.enqueueResync(ctx, force = true)
                        SyncScheduler.enqueueCheckIns(ctx)
                        // Wire-up moment: permissions may have just been
                        // granted (or first launch) - ask again now.
                        requestNotificationPermission()
                        requestExactAlarmPermission()
                    }
                    booting = false
                }

                // Proactive check-ins: one fetch on launch, then every
                // 5 minutes while open (was 60s - battery). Background
                // coverage comes from the WorkManager job.
                LaunchedEffect(user?.id) {
                    if (user == null) return@LaunchedEffect
                    while (true) {
                        try {
                            ApiClient.service.checkIns().check_ins.forEach { c ->
                                // Ack only after the notification posted:
                                // a failed notify/ack leaves it due and
                                // the next tick retries (never lost).
                                if (AlarmScheduler.notifyCheckIn(ctx, c.title, c.message)) {
                                    ApiClient.service.ackCheckIn(
                                        com.aiplanner.data.CheckInAckDto(c.task_id, c.date))
                                }
                            }
                        } catch (e: Exception) { /* backend offline: retry next tick */ }
                        delay(300_000)
                    }
                }

                when {
                    booting -> Surface { Text("Loading…") }
                    user == null -> AuthScreen(authVm) { themePref = it.theme }
                    else -> {
                        // Re-arm alarms for loaded tasks whenever the planner loads.
                        LaunchedEffect(plannerVm.tasks.collectAsState().value) {
                            plannerVm.tasks.value.forEach { AlarmScheduler.schedule(ctx, it) }
                        }
                        BackHandler(enabled = planChat != null || plannerVm.detailPlan.value != null) {
                            when {
                                planChat != null -> planChat = null
                                plannerVm.detailPlan.value != null -> plannerVm.closePlan()
                            }
                        }
                        Scaffold(
                            bottomBar = {
                                NavigationBar {
                                    Tab.entries.forEach { t ->
                                        NavigationBarItem(
                                            selected = tab == t && planChat == null && plannerVm.detailPlan.value == null,
                                            onClick = { tab = t; planChat = null; plannerVm.closePlan() },
                                            icon = { Text(t.icon) },
                                            label = { Text(t.label) },
                                        )
                                    }
                                }
                            }
                        ) { padding ->
                            Surface(Modifier.padding(padding)) {
                                val pc = planChat
                                when {
                                    pc != null -> ChatScreen(
                                        chatVm, planContext = pc,
                                        onBack = { planChat = null })
                                    tab == Tab.PLANNER -> PlannerScreen(plannerVm) { plan ->
                                        // Overlay only: leaving tab=PLANNER makes
                                        // Back return to the Planner, not global chat.
                                        planChat = plan
                                        chatVm.loadPlanHistory(plan.id)
                                    }
                                    tab == Tab.DASHBOARD -> DashboardScreen(dashVm)
                                    tab == Tab.CHAT -> ChatScreen(chatVm)
                                    else -> SettingsScreen(
                                        user = user,
                                        onSave = { name, alarm, notif, theme, enabled ->
                                            themePref = theme
                                            scope.launch {
                                                try {
                                                    val updated = ApiClient.service.updateUser(
                                                        user!!.id,
                                                        UserUpdateDto(name, alarm, notif, theme, enabled))
                                                    authVm.refreshUser(updated)
                                                } catch (e: Exception) { /* offline message shown elsewhere */ }
                                            }
                                        },
                                        onLogout = { authVm.logout(ctx) },
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.POST_NOTIFICATIONS), 42)
        }
    }

    /** Android 12+: exact alarms need a user grant in system settings.
     *  Without it the app silently falls back to inexact (late) alarms,
     *  so send the user to the grant screen once per launch. */
    private fun requestExactAlarmPermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            val am = getSystemService(android.app.AlarmManager::class.java)
            if (am != null && !am.canScheduleExactAlarms()) {
                runCatching {
                    startActivity(android.content.Intent(
                        android.provider.Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                        android.net.Uri.parse("package:$packageName")))
                }
            }
        }
    }
}
