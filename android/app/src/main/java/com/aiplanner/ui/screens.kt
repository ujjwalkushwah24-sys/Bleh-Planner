package com.aiplanner.ui

import android.content.Intent
import androidx.activity.result.ActivityResult
import android.media.RingtoneManager
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.res.stringResource
import com.aiplanner.ui.ThemeColors
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.aiplanner.data.NoteCreateDto
import com.aiplanner.data.NoteDto
import com.aiplanner.data.PlanCreateDto
import com.aiplanner.data.PlanDto
import com.aiplanner.data.TaskCreateDto
import com.aiplanner.data.TaskDto
import com.aiplanner.data.TaskUpdateDto
import com.aiplanner.data.UserDto
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import org.json.JSONObject

// ------------------------------------------------------------------ Planner
private val CATEGORIES = listOf("study", "workout", "diet", "work", "personal", "other")

@Composable
fun PlannerScreen(vm: PlannerViewModel, onOpenPlanChat: (PlanDto) -> Unit = {}) {
    var range by remember { mutableStateOf(PlannerRange.DAY) }
    var anchor by remember { mutableStateOf(LocalDate.now()) }
    val tasks by vm.tasks.collectAsState()
    val rootPlans by vm.rootPlans.collectAsState()
    val detail by vm.detailPlan.collectAsState()
    val error by vm.error.collectAsState()
    var showCreatePlan by remember { mutableStateOf(false) }
    var showCreateTask by remember { mutableStateOf(false) }

    LaunchedEffect(range, anchor) { vm.load(range, anchor) }
    LaunchedEffect(Unit) { vm.loadRootPlans() }

    val detailPlan = detail
    if (detailPlan != null) {
        PlanDetailScreen(vm, detailPlan, onOpenPlanChat)
        return
    }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Planner", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface)
            Spacer(Modifier.weight(1f))
            IconButton(onClick = { anchor = anchor.minusDays(if (range == PlannerRange.DAY) 1 else 7) }) { Text("‹", color = MaterialTheme.colorScheme.onSurface) }
            Text(anchor.format(DateTimeFormatter.ofPattern("MMM yyyy")), color = MaterialTheme.colorScheme.onSurface)
            IconButton(onClick = { anchor = anchor.plusDays(if (range == PlannerRange.DAY) 1 else 7) }) { Text("›", color = MaterialTheme.colorScheme.onSurface) }
        }
        SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
            PlannerRange.entries.forEachIndexed { i, r ->
                SegmentedButton(
                    selected = range == r, onClick = { range = r },
                    shape = SegmentedButtonDefaults.itemShape(i, PlannerRange.entries.size),
                    label = { Text(r.name.lowercase().replaceFirstChar { it.uppercase() }) },
                )
            }
        }
        Spacer(Modifier.height(12.dp))
        if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error)

        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            // ---- Your plans (tap to open; plans nest recursively) ----
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Your plans", style = MaterialTheme.typography.titleMedium,
                         fontWeight = FontWeight.SemiBold)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { showCreatePlan = true }) { Text("＋ New plan") }
                }
            }
            if (rootPlans.isEmpty()) {
                item {
                    Text("No plans yet. Create one manually below, or ask the AI to make one.",
                         color = MaterialTheme.colorScheme.onSurface)
                }
            }
            items(rootPlans) { plan ->
                PlanListCard(plan, onOpen = { vm.openPlan(plan.id) })
            }
            item { Spacer(Modifier.height(4.dp)) }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Schedule", style = MaterialTheme.typography.titleMedium,
                         fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onSurface)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { showCreateTask = true }) { Text("＋ New schedule") }
                }
            }
            if (tasks.isEmpty() && error == null) {
                item {
                    Text("Nothing scheduled here yet. Ask the AI (chat tab) to add something, or open a plan to add tasks.",
                         color = MaterialTheme.colorScheme.onSurface)
                }
            }
            items(tasks) { task -> TaskCard(task, onStatus = { vm.setStatus(task, it) },
                onRingtone = { uri -> vm.setTaskRingtone(task, uri) }) }
        }
    }
    if (showCreatePlan) {
        PlanFormDialog(
            title = "New plan",
            initial = null,
            onDismiss = { showCreatePlan = false },
            onSave = { dto ->
                showCreatePlan = false
                vm.createPlan(dto) { created -> created?.let { vm.openPlan(it.id) } }
            },
        )
    }
    if (showCreateTask) {
        TaskFormDialog(
            planId = null,
            onDismiss = { showCreateTask = false },
            onSave = { dto -> showCreateTask = false; vm.createTaskInPlan(dto) },
        )
    }
}

@Composable
private fun PlanListCard(plan: PlanDto, onOpen: () -> Unit) {
    Card(
        onClick = onOpen,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("▸", color = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(6.dp))
                Text(plan.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold,
                     modifier = Modifier.weight(1f))
                Text(plan.category, style = MaterialTheme.typography.labelSmall,
                     color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (plan.description.isNotBlank()) {
                Text(plan.description, style = MaterialTheme.typography.bodySmall,
                     color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
            }
            Text("${plan.completed_count}/${plan.total_count} done • " +
                 "${plan.child_plan_count} sub-plan(s) • ${plan.task_count} task(s)",
                 style = MaterialTheme.typography.labelMedium)
            if (plan.total_count > 0) {
                Spacer(Modifier.height(6.dp))
                LinearProgressIndicator(
                    progress = { (plan.progress_percent / 100.0).toFloat().coerceIn(0f, 1f) },
                    modifier = Modifier.fillMaxWidth(),
                )
            }
        }
    }
}

/** Focused view of one plan: children, its tasks, its notes. Movement up
 *  the tree uses breadcrumbs; down uses child-plan cards. The whole
 *  hierarchy is never dumped into one page. */
@Composable
private fun PlanDetailScreen(vm: PlannerViewModel, plan: PlanDto, onOpenPlanChat: (PlanDto) -> Unit) {
    val children by vm.childPlans.collectAsState()
    val tasks by vm.planTasks.collectAsState()
    val notes by vm.planNotes.collectAsState()
    val busy by vm.busy.collectAsState()
    val error by vm.error.collectAsState()
    var showAddChild by remember(plan.id) { mutableStateOf(false) }
    var showAddTask by remember(plan.id) { mutableStateOf(false) }
    var showEditPlan by remember(plan.id) { mutableStateOf(false) }
    var showDeleteConfirm by remember(plan.id) { mutableStateOf(false) }
    var showAddNote by remember(plan.id) { mutableStateOf(false) }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        // Breadcrumbs: tap any ancestor to jump straight back up.
        Row(verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.fillMaxWidth()) {
            TextButton(onClick = { vm.closePlan() },
                       contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp)) {
                Text("‹ Plans")
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically) {
                run {
                    plan.breadcrumbs.forEachIndexed { i, bc ->
                        if (i > 0) Text(" / ", color = MaterialTheme.colorScheme.onSurfaceVariant)
                        TextButton(onClick = { vm.openPlan(bc.id) },
                                   contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp)) {
                            Text(bc.title, style = MaterialTheme.typography.labelMedium)
                        }
                    }
                }
            }
        }
        if (error != null) Text(error!!, color = MaterialTheme.colorScheme.error)

        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                Column {
                    Text(plan.title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                    if (plan.description.isNotBlank()) {
                        Text(plan.description, style = MaterialTheme.typography.bodyMedium)
                    }
                    if (plan.objective.isNotBlank()) {
                        Text("Objective: ${plan.objective}", style = MaterialTheme.typography.bodySmall,
                             color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    val sched = listOfNotNull(plan.scheduled_date, plan.start_time?.take(5))
                        .joinToString(" ")
                    if (sched.isNotBlank()) {
                        Text("Scheduled: $sched", style = MaterialTheme.typography.labelMedium)
                    }
                    Spacer(Modifier.height(6.dp))
                    Text("${plan.completed_count}/${plan.total_count} done " +
                         "(${plan.progress_percent.toInt()}%)",
                         style = MaterialTheme.typography.titleSmall)
                    if (plan.total_count > 0) {
                        LinearProgressIndicator(
                            progress = { (plan.progress_percent / 100.0).toFloat().coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    Spacer(Modifier.height(8.dp))
                    PlanAlertEditor(
                        customized = plan.alert_customized,
                        notifEnabled = plan.notification_enabled,
                        notifMinutes = plan.notification_minutes_before,
                        notifTone = plan.notification_ringtone,
                        alarmEnabled = plan.alarm_enabled,
                        alarmMinutes = plan.alarm_minutes_before,
                        alarmTone = plan.alarm_ringtone,
                        effNotifEnabled = plan.effective_notification_enabled,
                        effNotifMinutes = plan.effective_notification_minutes_before,
                        effNotifTone = plan.effective_notification_ringtone,
                        effAlarmEnabled = plan.effective_alarm_enabled,
                        effAlarmMinutes = plan.effective_alarm_minutes_before,
                        effAlarmTone = plan.effective_alarm_ringtone,
                        onSave = { fields ->
                            vm.patchPlan(plan.id) {
                                fields.forEach { (k, v) ->
                                    if (v == null) put(k, JSONObject.NULL) else put(k, v)
                                }
                                this
                            }
                        },
                    )
                    Spacer(Modifier.height(8.dp))
                    // Two rows: three buttons in one Row squeezed Delete
                    // into an empty tall pill on phone widths.
                    Button(onClick = { onOpenPlanChat(plan) }, modifier = Modifier.fillMaxWidth()) {
                        Text("✦ Ask AI about this plan")
                    }
                    Spacer(Modifier.height(6.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedButton(onClick = { showEditPlan = true }) { Text("Edit") }
                        OutlinedButton(onClick = { showDeleteConfirm = true }) {
                            Text("Delete", color = MaterialTheme.colorScheme.error)
                        }
                    }
                }
            }

            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Sub-plans", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onSurface)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { showAddChild = true }) { Text("＋ Add sub-plan") }
                }
            }
            if (children.isEmpty()) {
                item { Text("No sub-plans yet.", color = MaterialTheme.colorScheme.onSurface) }
            }
            items(children) { child -> PlanListCard(child, onOpen = { vm.openPlan(child.id) }) }

            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Tasks in this plan", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onSurface)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { showAddTask = true }) { Text("＋ Add task") }
                }
            }
            if (tasks.isEmpty()) {
                item { Text("No tasks here yet.", color = MaterialTheme.colorScheme.onSurface) }
            }
            items(tasks) { task ->
                TaskCard(task,
                    onStatus = { vm.setStatus(task, it) },
                    onRingtone = { uri -> vm.setTaskRingtone(task, uri) },
                    onDelete = { vm.deleteTask(task.id) })
            }

            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Notes", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.onSurface)
                    Spacer(Modifier.weight(1f))
                    TextButton(onClick = { showAddNote = true }) { Text("＋ Add note") }
                }
            }
            if (notes.isEmpty()) {
                item { Text("No notes yet.", color = MaterialTheme.colorScheme.onSurface) }
            }
            items(notes) { note ->
                NoteCard(note, onDelete = { vm.deleteNote(note.id) })
            }
            if (busy) item { Text("Working…", color = MaterialTheme.colorScheme.onSurface) }
        }
    }

    if (showAddChild) {
        PlanFormDialog(
            title = "New sub-plan",
            initial = null,
            onDismiss = { showAddChild = false },
            onSave = { dto ->
                showAddChild = false
                vm.createPlan(dto.copy(parent_id = plan.id))
            },
        )
    }
    if (showEditPlan) {
        PlanFormDialog(
            title = "Edit plan",
            initial = plan,
            editing = true,
            onDismiss = { showEditPlan = false },
            onSave = { dto ->
                showEditPlan = false
                vm.patchPlan(plan.id) {
                    put("title", dto.title)
                    dto.description?.let { put("description", it) }
                    dto.objective?.let { put("objective", it) }
                    dto.category?.let { put("category", it) }
                    dto.scheduled_date?.let { put("scheduled_date", it) }
                    dto.start_time?.let { put("start_time", it) }
                    this
                }
            },
        )
    }
    if (showAddTask) {
        TaskFormDialog(
            planId = plan.id,
            onDismiss = { showAddTask = false },
            onSave = { dto -> showAddTask = false; vm.createTaskInPlan(dto) },
        )
    }
    if (showAddNote) {
        NoteFormDialog(
            onDismiss = { showAddNote = false },
            onSave = { title, content ->
                showAddNote = false
                vm.addNote(plan.id, title, content)
            },
        )
    }
    if (showDeleteConfirm) {
        AlertDialog(
            onDismissRequest = { showDeleteConfirm = false },
            title = { Text("Delete this plan?") },
            text = { Text("“${plan.title}” and everything inside it (sub-plans, tasks, notes) will be deleted. This can't be undone from here.") },
            confirmButton = {
                TextButton(onClick = {
                    showDeleteConfirm = false
                    vm.deletePlan(plan.id)
                }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = {
                TextButton(onClick = { showDeleteConfirm = false }) { Text("Cancel") }
            },
        )
    }
}

@Composable
private fun NoteCard(note: NoteDto, onDelete: () -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Column(Modifier.padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("✎", color = MaterialTheme.colorScheme.primary)
                Spacer(Modifier.width(6.dp))
                Text(note.title.ifBlank { "Note" }, style = MaterialTheme.typography.titleSmall,
                     fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                IconButton(onClick = onDelete) { Text("🗑") }
            }
            if (note.content.isNotBlank()) {
                Text(note.content, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

/** Create/edit form for a plan. Sensible defaults; parent is fixed by the
 *  caller (new sub-plan) or unchanged (edit). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlanFormDialog(
    title: String,
    initial: PlanDto?,
    editing: Boolean = false,
    onDismiss: () -> Unit,
    onSave: (PlanCreateDto) -> Unit,
) {
    var name by remember(initial?.id) { mutableStateOf(initial?.title ?: "") }
    var desc by remember(initial?.id) { mutableStateOf(initial?.description ?: "") }
    var objective by remember(initial?.id) { mutableStateOf(initial?.objective ?: "") }
    var category by remember(initial?.id) { mutableStateOf(initial?.category ?: "other") }
    var dateText by remember(initial?.id) { mutableStateOf(initial?.scheduled_date ?: "") }
    var timeText by remember(initial?.id) { mutableStateOf(initial?.start_time?.take(5) ?: "") }
    var formError by remember { mutableStateOf<String?>(null) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()),
                   verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it }, label = { Text("Name") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(desc, { desc = it }, label = { Text("Description (optional)") },
                                  modifier = Modifier.fillMaxWidth(), maxLines = 3)
                OutlinedTextField(objective, { objective = it }, label = { Text("Objective (optional)") },
                                  modifier = Modifier.fillMaxWidth(), maxLines = 2)
                Text("Category", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    CATEGORIES.forEach { c ->
                        FilterChip(selected = category == c, onClick = { category = c },
                                   label = { Text(c) })
                    }
                }
                OutlinedTextField(dateText, { dateText = it },
                                  label = { Text("Scheduled date (optional, yyyy-mm-dd)") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(timeText, { timeText = it },
                                  label = { Text("Start time (optional, hh:mm)") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                if (formError != null) Text(formError!!, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = {
            TextButton(
                enabled = name.isNotBlank(),
                onClick = {
                    val d = dateText.trim()
                    val t = timeText.trim()
                    val badDate = d.isNotBlank() && runCatching { LocalDate.parse(d) }.isFailure
                    val badTime = t.isNotBlank() && runCatching { LocalTime.parse(t) }.isFailure
                    if (badDate || badTime) {
                        formError = "Use yyyy-mm-dd and hh:mm (24-hour)."
                    } else {
                        onSave(PlanCreateDto(
                            title = name.trim(),
                            description = desc.ifBlank { null },
                            objective = objective.ifBlank { null },
                            category = category,
                            scheduled_date = d.ifBlank { null },
                            start_time = t.ifBlank { null }?.let { "$it:00" },
                        ))
                    }
                },
            ) { Text(if (editing) "Save" else "Create") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun TaskFormDialog(planId: Int? = null, onDismiss: () -> Unit, onSave: (TaskCreateDto) -> Unit) {
    var title by remember { mutableStateOf("") }
    var desc by remember { mutableStateOf("") }
    var dateText by remember { mutableStateOf(LocalDate.now().toString()) }
    var startText by remember { mutableStateOf("07:00") }
    var endText by remember { mutableStateOf("08:00") }
    var category by remember { mutableStateOf("workout") }
    var formError by remember { mutableStateOf<String?>(null) }

    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Add task") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()),
                   verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(title, { title = it }, label = { Text("Task name") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(desc, { desc = it }, label = { Text("Description (optional)") },
                                  modifier = Modifier.fillMaxWidth(), maxLines = 2)
                OutlinedTextField(dateText, { dateText = it }, label = { Text("Date (yyyy-mm-dd)") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(startText, { startText = it }, label = { Text("Start hh:mm") },
                                      modifier = Modifier.weight(1f), singleLine = true)
                    OutlinedTextField(endText, { endText = it }, label = { Text("End hh:mm") },
                                      modifier = Modifier.weight(1f), singleLine = true)
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    CATEGORIES.forEach { c ->
                        FilterChip(selected = category == c, onClick = { category = c },
                                   label = { Text(c) })
                    }
                }
                if (formError != null) Text(formError!!, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = {
            TextButton(enabled = title.isNotBlank(), onClick = {
                val bad = runCatching { LocalDate.parse(dateText.trim()) }.isFailure ||
                    runCatching { LocalTime.parse(startText.trim()) }.isFailure ||
                    runCatching { LocalTime.parse(endText.trim()) }.isFailure
                if (bad) formError = "Use yyyy-mm-dd and hh:mm (24-hour)."
                else onSave(TaskCreateDto(
                    title = title.trim(), date = dateText.trim(),
                    start_time = "${startText.trim()}:00", end_time = "${endText.trim()}:00",
                    description = desc.ifBlank { null }, category = category,
                    plan_id = planId,
                ))
            }) { Text("Add") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

@Composable
private fun NoteFormDialog(onDismiss: () -> Unit, onSave: (String, String) -> Unit) {
    var title by remember { mutableStateOf("") }
    var content by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Add note") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(title, { title = it }, label = { Text("Title (optional)") },
                                  modifier = Modifier.fillMaxWidth(), singleLine = true)
                OutlinedTextField(content, { content = it }, label = { Text("Note") },
                                  modifier = Modifier.fillMaxWidth(), maxLines = 5)
            }
        },
        confirmButton = {
            TextButton(enabled = content.isNotBlank(), onClick = { onSave(title.trim(), content.trim()) }) {
                Text("Add")
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

/** Separate notification vs alarm overrides with inherited/customized
 *  state shown. Null raw value = inherited (shown as the effective value);
 *  "Reset" sends explicit nulls. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlanAlertEditor(
    customized: Boolean,
    notifEnabled: Boolean?, notifMinutes: Int?, notifTone: String?,
    alarmEnabled: Boolean?, alarmMinutes: Int?, alarmTone: String?,
    effNotifEnabled: Boolean, effNotifMinutes: Int, effNotifTone: String,
    effAlarmEnabled: Boolean, effAlarmMinutes: Int, effAlarmTone: String,
    onSave: (Map<String, Any?>) -> Unit,
) {
    // Null state = inherit: seed from RAW values only, so saving an
    // untouched field sends null (inherit) instead of freezing the
    // effective value. Display falls back to effective via shown* below.
    var nEnabled by remember(customized, notifEnabled) { mutableStateOf(notifEnabled) }
    var nMinutes by remember(customized, notifMinutes) { mutableStateOf(notifMinutes?.toString() ?: "") }
    var nTone by remember(customized, notifTone) { mutableStateOf(notifTone ?: "") }
    var aEnabled by remember(customized, alarmEnabled) { mutableStateOf(alarmEnabled) }
    var aMinutes by remember(customized, alarmMinutes) { mutableStateOf(alarmMinutes?.toString() ?: "") }
    var aTone by remember(customized, alarmTone) { mutableStateOf(alarmTone ?: "") }
    val shownNEnabled = nEnabled ?: effNotifEnabled
    val shownNMinutes = nMinutes.ifBlank { effNotifMinutes.toString() }
    val shownAEnabled = aEnabled ?: effAlarmEnabled
    val shownAMinutes = aMinutes.ifBlank { effAlarmMinutes.toString() }
    var expanded by remember(customized) { mutableStateOf(false) }

    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Alerts", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.weight(1f))
                Text(if (customized) "customized here" else "inherited",
                     style = MaterialTheme.typography.labelSmall,
                     color = MaterialTheme.colorScheme.onSurfaceVariant)
                TextButton(onClick = { expanded = !expanded }) {
                    Text(if (expanded) "Hide" else "Configure")
                }
            }
            if (expanded) {
                Text("Notifications (gentle reminder)", style = MaterialTheme.typography.labelLarge)
                AlertToggleRow("Enabled", shownNEnabled) { nEnabled = it }
                AlertMinutesRow("Remind me before (minutes, blank/0 = at start)", shownNMinutes, effNotifMinutes) { nMinutes = it }
                ToneFieldRow("Notification tone (blank = inherited default)", nTone.ifBlank { effNotifTone }, RingtoneManager.TYPE_NOTIFICATION) { nTone = it }
                Spacer(Modifier.height(4.dp))
                Text("Alarm (exact, wakes phone)", style = MaterialTheme.typography.labelLarge)
                AlertToggleRow("Enabled", shownAEnabled) { aEnabled = it }
                AlertMinutesRow("Alarm before (minutes)", shownAMinutes, effAlarmMinutes) { aMinutes = it }
                ToneFieldRow("Alarm tone (blank = inherited default)", aTone.ifBlank { effAlarmTone }, RingtoneManager.TYPE_ALARM) { aTone = it }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Button(onClick = {
                        // Blank minutes = untouched: resend the RAW value, so
                        // an existing override survives and inherit stays
                        // inherit. A typed value writes (incl. back to the
                        // effective number, which simply customizes it).
                        val nm = nMinutes.trim().let {
                            if (it.isBlank()) notifMinutes else it.toIntOrNull() ?: 0
                        }
                        val am = aMinutes.trim().let {
                            if (it.isBlank()) alarmMinutes else it.toIntOrNull() ?: 0
                        }
                        onSave(mapOf(
                            "notification_enabled" to nEnabled,
                            "notification_minutes_before" to nm,
                            "notification_ringtone" to nTone.ifBlank { null },
                            "alarm_enabled" to aEnabled,
                            "alarm_minutes_before" to am,
                            "alarm_ringtone" to aTone.ifBlank { null },
                        ))
                    }) { Text("Save alerts") }
                    if (customized) {
                        OutlinedButton(onClick = {
                            onSave(mapOf(
                                "notification_enabled" to null,
                                "notification_minutes_before" to null,
                                "notification_ringtone" to null,
                                "alarm_enabled" to null,
                                "alarm_minutes_before" to null,
                                "alarm_ringtone" to null,
                            ))
                        }) { Text("Reset to inherited") }
                    }
                }
            }
        }
    }
}

@Composable
private fun AlertToggleRow(label: String, value: Boolean, onChange: (Boolean) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
        Switch(value, onChange)
    }
}

@Composable
private fun AlertMinutesRow(label: String, value: String, effective: Int, onChange: (String) -> Unit) {
    OutlinedTextField(value, { onChange(it.filter { c -> c.isDigit() }.take(4)) },
        label = { Text("$label (now: $effective)") },
        modifier = Modifier.fillMaxWidth(), singleLine = true)
}

/** Ringtone picker row with preview. [displayTone] is what to show;
 *  picking writes the URI (or "" for default) via [onPicked]. */
@Composable
private fun ToneFieldRow(label: String, displayTone: String, type: Int, onPicked: (String) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var playing by remember { mutableStateOf(false) }
    var ringtone by remember { mutableStateOf<android.media.Ringtone?>(null) }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()) { res ->
        val uri: Uri? = if (android.os.Build.VERSION.SDK_INT >= 33) {
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
        } else {
            @Suppress("DEPRECATION")
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
        }
        onPicked(uri?.toString() ?: "default")
    }
    val title = if (displayTone.isBlank() || displayTone == "default") "Default"
        else runCatching { RingtoneManager.getRingtone(ctx, Uri.parse(displayTone))?.getTitle(ctx) }
            .getOrNull() ?: displayTone.takeLast(28)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.bodySmall)
            Text(title, style = MaterialTheme.typography.bodySmall,
                 color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (displayTone.isNotBlank() && displayTone != "default") {
            TextButton(onClick = {
                if (playing) {
                    ringtone?.stop(); playing = false; ringtone = null
                } else {
                    val r = runCatching { RingtoneManager.getRingtone(ctx, Uri.parse(displayTone)) }.getOrNull()
                    r?.play(); ringtone = r; playing = r != null
                }
            }) { Text(if (playing) "Stop" else "▶") }
        }
        OutlinedButton(onClick = {
            val i = Intent(RingtoneManager.ACTION_RINGTONE_PICKER).apply {
                putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, type)
                putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
                putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, true)
                if (displayTone.isNotBlank() && displayTone != "default") {
                    putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, Uri.parse(displayTone))
                }
            }
            launcher.launch(i)
        }) { Text("Choose") }
    }
}

@Composable
private fun TaskCard(task: TaskDto, onStatus: (String) -> Unit = {}, onRingtone: (String) -> Unit = {},
                     onDelete: (() -> Unit)? = null) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var showToneMenu by remember(task.id) { mutableStateOf(false) }
    var picked by remember(task.id) { mutableStateOf(task.alarm_ringtone ?: "") }
    var showDelete by remember(task.id) { mutableStateOf(false) }
    val sysPicker = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()) { res ->
        val uri: Uri? = if (android.os.Build.VERSION.SDK_INT >= 33) {
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
        } else {
            @Suppress("DEPRECATION")
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
        }
        picked = uri?.toString() ?: ""
        onRingtone(picked)
    }
    val filePicker = rememberLauncherForActivityResult(
        ActivityResultContracts.GetContent()) { uri: Uri? ->
        if (uri != null) {
            // Persist read access + copy into app storage so the stored URI
            // keeps working if the user moves/deletes the source file.
            val flags = android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION
            runCatching { ctx.contentResolver.takePersistableUriPermission(uri, flags) }
            val stored = runCatching {
                // Reject oversized picks (>10 MB) before copying: a ringtone
                // never needs more, and this caps app storage growth.
                val size = ctx.contentResolver.openAssetFileDescriptor(uri, "r")?.use { it.length } ?: -1L
                check(size in 1..10_000_000) { "audio file too large or unreadable" }
                val dest = java.io.File(ctx.filesDir, "ringtones/${task.id}_${System.currentTimeMillis()}.audio")
                dest.parentFile?.mkdirs()
                // Prune this task's previous custom tones (only latest kept).
                dest.parentFile?.listFiles()?.filter {
                    it.name.startsWith("${task.id}_")
                }?.forEach { it.delete() }
                ctx.contentResolver.openInputStream(uri)?.use { input ->
                    dest.outputStream().use { input.copyTo(it) }
                }
                android.net.Uri.fromFile(dest).toString()
            }.getOrNull() ?: uri.toString()
            picked = stored
            onRingtone(stored)
        }
    }
    val accent = when (task.category) {
        "study" -> Color(0xFF4F8FF7); "workout" -> Color(0xFFEF6A5A)
        "diet" -> Color(0xFF51B981); "work" -> Color(0xFFB07FE8); else -> Color(0xFF9AA0A6)
    }
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant),
    ) {
        Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(width = 5.dp, height = 48.dp).padding(end = 4.dp)) {
                Canvas(Modifier.fillMaxSize()) {
                    drawRoundRect(accent, cornerRadius = androidx.compose.ui.geometry.CornerRadius(6f, 6f))
                }
            }
            Column(Modifier.weight(1f)) {
                Text(task.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                Text("${task.start_time.take(5)} – ${task.end_time.take(5)}  •  ${task.category}" +
                    (if (task.description.isNotBlank()) "  •  ${task.description}" else ""),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Status: ${task.status}", style = MaterialTheme.typography.labelMedium)
                if (picked.isNotBlank() && picked != "default") {
                    Text("🔔 custom alarm tone", style = MaterialTheme.typography.labelSmall,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else if (task.effective_alarm_ringtone.isNotBlank() &&
                           task.effective_alarm_ringtone != "default") {
                    Text("🔔 alarm tone from plan/defaults", style = MaterialTheme.typography.labelSmall,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (onDelete != null) {
                    TextButton(onClick = { showDelete = true },
                               contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp)) {
                        Text("Delete", color = MaterialTheme.colorScheme.error)
                    }
                }
                TextButton(onClick = { showToneMenu = true },
                           contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp)) {
                    Text("Alarm tone")
                }
                DropdownMenu(expanded = showToneMenu, onDismissRequest = { showToneMenu = false }) {
                    DropdownMenuItem(text = { Text("Use my default alarm tone") }, onClick = {
                        showToneMenu = false; picked = ""; onRingtone("")
                    })
                    DropdownMenuItem(text = { Text("Pick system alarm sound…") }, onClick = {
                        showToneMenu = false
                        sysPicker.launch(Intent(RingtoneManager.ACTION_RINGTONE_PICKER).apply {
                            putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, RingtoneManager.TYPE_ALARM)
                            putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
                            putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, true)
                            if (picked.isNotBlank()) putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, Uri.parse(picked))
                        })
                    })
                    DropdownMenuItem(text = { Text("Use a local audio file…") }, onClick = {
                        showToneMenu = false; filePicker.launch("audio/*")
                    })
                }
            }
            Column {
                listOf("completed" to "Done", "partial" to "Partial", "skipped" to "Skip").forEach { (s, label) ->
                    TextButton(onClick = { onStatus(s) }, contentPadding = PaddingValues(horizontal = 8.dp, vertical = 2.dp)) {
                        Text(label, style = MaterialTheme.typography.labelMedium)
                    }
                }
            }
        }
    }
    if (showDelete && onDelete != null) {
        AlertDialog(
            onDismissRequest = { showDelete = false },
            title = { Text("Delete task?") },
            text = { Text("“${task.title}” will be removed.") },
            confirmButton = {
                TextButton(onClick = { showDelete = false; onDelete() }) {
                    Text("Delete", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton(onClick = { showDelete = false }) { Text("Cancel") } },
        )
    }
}

// ----------------------------------------------------------------- Dashboard
private fun Map<String, Any>.f(key: String): Float = (this[key] as? Number)?.toFloat() ?: 0f
private fun Map<String, Any>.i(key: String): Int = (this[key] as? Number)?.toInt() ?: 0
private fun Map<String, Any>.s(key: String): String = this[key]?.toString() ?: ""

@Composable
fun DashboardScreen(vm: DashboardViewModel) {
    val data by vm.data.collectAsState()
    val error by vm.error.collectAsState()
    val loading by vm.loading.collectAsState()
    val anchor by vm.anchor.collectAsState()
    LaunchedEffect(Unit) { vm.load() }

    val effectiveAnchor = anchor ?: LocalDate.now()
    val isToday = effectiveAnchor == LocalDate.now()
    var selected7 by remember { mutableStateOf<String?>(null) }
    var selected30 by remember { mutableStateOf<String?>(null) }

    LazyColumn(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Column {
                Text("Dashboard", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                Text("History ends ${effectiveAnchor.format(DateTimeFormatter.ofPattern("EEE d MMM yyyy"))}" +
                    if (isToday) " (today)" else "",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(6.dp))
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = { vm.load(effectiveAnchor.minusDays(7)) }) { Text("‹ Earlier week") }
                    OutlinedButton(onClick = { vm.loadToday() }, enabled = !isToday) { Text("Today") }
                    OutlinedButton(onClick = { vm.load(effectiveAnchor.plusDays(7)) },
                                   enabled = effectiveAnchor.isBefore(LocalDate.now())) { Text("Later ›") }
                }
                Spacer(Modifier.height(4.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = { vm.load(effectiveAnchor.minusDays(30)) }) { Text("‹ Earlier month") }
                    OutlinedButton(onClick = { vm.load(effectiveAnchor.plusDays(30)) },
                                   enabled = effectiveAnchor.plusDays(30).isBefore(LocalDate.now().plusDays(1))) { Text("Later month ›") }
                }
            }
        }
        if (error != null) item { Text(error!!, color = MaterialTheme.colorScheme.error) }
        if (loading && data == null) item { Text("Loading…", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        val d = data
        if (d == null) {
            if (!loading && error == null) item {
                Text("No dashboard data yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        } else {
            item {
                Column {
                    Text("Overall completion: ${"%.1f".format(d.completion_percent)}%",
                         style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text("All-time, across every plan and task.",
                         style = MaterialTheme.typography.bodySmall,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            item {
                Column {
                    Text("Last 7 days (ending ${effectiveAnchor.format(DateTimeFormatter.ofPattern("d MMM"))})",
                         style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    ScrollableBarChart(
                        bars = d.weekly.map { it to (it.s("date") to it.f("completion_percent")) },
                        selected = selected7,
                        onSelect = { selected7 = it },
                    )
                    Text(chartDetail(d.weekly, selected7) ?: "Tap a bar for that day's counts.",
                         style = MaterialTheme.typography.bodySmall,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            item {
                Column {
                    Text("Last 30 days — swipe sideways to scroll older bars",
                         style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    ScrollableBarChart(
                        bars = d.monthly.map { it to (it.s("date") to it.f("completion_percent")) },
                        selected = selected30,
                        onSelect = { selected30 = it },
                    )
                    Text(chartDetail(d.monthly, selected30) ?: "Tap a bar for that day's counts.",
                         style = MaterialTheme.typography.bodySmall,
                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            item {
                Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp)) {
                    Column(Modifier.padding(14.dp)) {
                        Text("Your AI summary", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Spacer(Modifier.height(4.dp))
                        Text(d.ai_summary)
                        Spacer(Modifier.height(8.dp))
                        d.insights.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall) }
                    }
                }
            }
            item {
                Text("Category breakdown", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                val cats = d.category_breakdown.entries.toList()
                if (cats.isEmpty()) {
                    Text("No category data yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        cats.forEach { (k, v) ->
                            val label = if (v is Number) "${"%.1f".format(v.toDouble())}%" else v.toString()
                            Text("• $k — $label", style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                }
            }
        }
    }
}

private fun chartDetail(rows: List<Map<String, Any>>, selectedDate: String?): String? {
    if (selectedDate.isNullOrBlank()) return null
    val row = rows.firstOrNull { it.s("date") == selectedDate } ?: return null
    return "${row.s("date")}: ${row.i("completed")}/${row.i("planned")} done " +
        "(${row.f("completion_percent").toInt()}%)"
}

/** Horizontally scrollable bar chart: fixed bar width, labels under bars,
 *  tap a bar to select it (detail line rendered by the caller). */
@Composable
private fun ScrollableBarChart(
    bars: List<Pair<Map<String, Any>, Pair<String, Float>>>,
    selected: String?,
    onSelect: (String) -> Unit,
) {
    if (bars.isEmpty()) {
        Text("No data for this window yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        return
    }
    val primary = MaterialTheme.colorScheme.primary
    val dim = MaterialTheme.colorScheme.onSurfaceVariant
    val barWidthDp = 46
    val labelEvery = if (bars.size > 14) 5 else 1
    Column {
        Row(Modifier.horizontalScroll(rememberScrollState())) {
            bars.forEachIndexed { idx, entry ->
                val date = entry.second.first
                val value = entry.second.second
                val isSel = date == selected
                val barColor = if (isSel) dim else primary
                val barHeight = (110f * (value / 100f).coerceIn(0f, 1f)).coerceAtLeast(2f)
                Column(
                    horizontalAlignment = Alignment.CenterHorizontally,
                    modifier = Modifier.width(barWidthDp.dp)
                        .clickable { onSelect(date) }
                        .padding(horizontal = 2.dp),
                ) {
                    Box(
                        Modifier.height(110.dp).fillMaxWidth(),
                        contentAlignment = Alignment.BottomCenter,
                    ) {
                        Canvas(
                            Modifier.width((barWidthDp - 10).dp).height(barHeight.dp),
                        ) {
                            drawRoundRect(
                                color = barColor,
                                topLeft = Offset.Zero,
                                size = Size(size.width, size.height),
                                cornerRadius = androidx.compose.ui.geometry.CornerRadius(6f, 6f),
                            )
                        }
                    }
                    Text(
                        if (idx % labelEvery == 0) date.drop(5) else "",
                        style = MaterialTheme.typography.labelSmall,
                        maxLines = 1,
                        color = if (isSel) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

// --------------------------------------------------------------------- Chat
@Composable
fun ChatScreen(vm: ChatViewModel, planContext: PlanDto? = null, onBack: (() -> Unit)? = null) {
    val messages by vm.messages.collectAsState()
    val loading by vm.loading.collectAsState()
    var input by remember { mutableStateOf("") }

    Column(Modifier.fillMaxSize().padding(16.dp)) {
        if (planContext != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (onBack != null) {
                    TextButton(onClick = onBack,
                               contentPadding = PaddingValues(horizontal = 4.dp, vertical = 2.dp)) {
                        Text("‹ Back")
                    }
                }
                Column(Modifier.weight(1f)) {
                    Text("AI Chat — ${planContext.title}",
                         style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface)
                    Text("Knows only this plan's stored contents. Suggestions are labelled as ideas, not saved items.",
                         style = MaterialTheme.typography.bodySmall,
                         color = MaterialTheme.colorScheme.onSurface)
                }
            }
            Text("Try: “Explain the exercises in this plan”, “Why is the second exercise like that?”, “Mark the second exercise complete”",
                 style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface)
        } else {
            Text("AI Chat", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onSurface)
            Text("Try: “Add chest workout every Monday at 6 pm”, “I only studied for 30 minutes today”, “I want to gain weight”",
                 style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface)
        }
        Spacer(Modifier.height(12.dp))
        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(messages) { msg ->
                Column(horizontalAlignment = if (msg.fromUser) Alignment.End else Alignment.Start) {
                    Surface(
                        shape = RoundedCornerShape(16.dp),
                        color = if (msg.fromUser) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.surfaceVariant,
                        contentColor = if (msg.fromUser) MaterialTheme.colorScheme.onPrimary
                                       else MaterialTheme.colorScheme.onSurface,
                    ) {
                        Text(msg.text, Modifier.padding(12.dp), style = MaterialTheme.typography.bodyMedium)
                    }
                    if (!msg.resolved && msg.pendingId != null) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(onClick = { vm.confirm(msg.pendingId) }, enabled = !loading) {
                                Text("Confirm")
                            }
                            OutlinedButton(onClick = { vm.cancel(msg.pendingId) }, enabled = !loading) {
                                Text("Cancel")
                            }
                        }
                    } else if (!msg.resolved && msg.undoId != null) {
                        OutlinedButton(onClick = { vm.undo(msg.undoId) }, enabled = !loading) {
                            Text("Undo")
                        }
                    }
                }
            }
            if (loading) item { Text("Thinking…", color = MaterialTheme.colorScheme.onSurface) }
        }
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = Alignment.CenterVertically) {
            OutlinedTextField(
                value = input, onValueChange = { input = it },
                modifier = Modifier.weight(1f),
                placeholder = { Text("Message your planner friend…", color = MaterialTheme.colorScheme.onSurfaceVariant) },
                colors = OutlinedTextFieldDefaults.colors(focusedTextColor = MaterialTheme.colorScheme.onSurface),
                shape = RoundedCornerShape(24.dp),
            )
            Spacer(Modifier.width(8.dp))
            FilledIconButton(onClick = {
                vm.send(input, planContext?.id)
                input = ""
            }, enabled = input.isNotBlank() && !loading) {
                Text("➤")
            }
        }
    }
}

// ----------------------------------------------------------------- Settings
@Composable
fun AuthScreen(vm: AuthViewModel, onLoggedIn: (UserDto) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val busy by vm.busy.collectAsState()
    val error by vm.error.collectAsState()
    var isRegister by remember { mutableStateOf(false) }
    var name by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var useFirebase by remember { mutableStateOf(false) }
    val googleLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult(),
    ) { result: ActivityResult ->
        if (result.resultCode == android.app.Activity.RESULT_OK) {
            vm.googleLogin(ctx, result.data) { vm.user.value?.let(onLoggedIn) }
        }
    }
    val googleConfigured = com.aiplanner.data.FirebaseSession.isGoogleSignInConfigured(ctx)

    Column(
        Modifier.fillMaxSize()
            .background(ThemeColors.brandInk)
            .padding(24.dp)
            .verticalScroll(rememberScrollState()),
        verticalArrangement = Arrangement.Center,
    ) {
        Surface(
            modifier = Modifier.size(72.dp),
            shape = RoundedCornerShape(22.dp),
            color = ThemeColors.brandPink,
        ) {
            Box(contentAlignment = Alignment.Center) {
                Text("B!", color = Color.White, style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Black)
            }
        }
        Spacer(Modifier.height(18.dp))
        Text("Bleh!! Planner", style = MaterialTheme.typography.headlineLarge,
            fontWeight = FontWeight.ExtraBold, color = Color.White)
        Text(stringResource(com.aiplanner.R.string.app_tagline),
            style = MaterialTheme.typography.bodyMedium, color = ThemeColors.brandMuted)
        Spacer(Modifier.height(6.dp))
        Text(if (isRegister) "Create your account" else "Log in to continue",
             style = MaterialTheme.typography.titleMedium, color = ThemeColors.brandPurple, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(20.dp))
        if (isRegister) {
            OutlinedTextField(name, { name = it }, label = { Text("Name", color = ThemeColors.brandPurple) },
                              modifier = Modifier.fillMaxWidth(),
                              colors = OutlinedTextFieldDefaults.colors(focusedTextColor = Color.White, unfocusedTextColor = Color.White, cursorColor = ThemeColors.brandPink, focusedBorderColor = ThemeColors.brandPink, unfocusedBorderColor = ThemeColors.brandPurple))
            Spacer(Modifier.height(10.dp))
        }
        OutlinedTextField(email, { email = it },
                          label = { Text("Email", color = ThemeColors.brandPurple) },
                          placeholder = { Text("demo@example.com", color = Color.Gray) },
                          modifier = Modifier.fillMaxWidth(),
                          colors = OutlinedTextFieldDefaults.colors(focusedTextColor = Color.White, unfocusedTextColor = Color.White, cursorColor = ThemeColors.brandPink, focusedBorderColor = ThemeColors.brandPink, unfocusedBorderColor = ThemeColors.brandPurple))
        Spacer(Modifier.height(10.dp))
        OutlinedTextField(password, { password = it },
                          label = { Text("Password", color = ThemeColors.brandPurple) },
                          placeholder = { Text("••••••••", color = Color.Gray) },
            visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(),
            colors = OutlinedTextFieldDefaults.colors(focusedTextColor = Color.White, unfocusedTextColor = Color.White, cursorColor = ThemeColors.brandPink, focusedBorderColor = ThemeColors.brandPink, unfocusedBorderColor = ThemeColors.brandPurple))
        if (error != null) {
            Spacer(Modifier.height(10.dp))
            Text(error!!, color = MaterialTheme.colorScheme.error, fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.height(16.dp))
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text("Use Firebase account", color = ThemeColors.brandPurple)
            Switch(checked = useFirebase, onCheckedChange = { useFirebase = it })
        }
        if (useFirebase && !googleConfigured) {
            Text(
                "Google sign-in is not enabled in the downloaded Firebase configuration yet.",
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodySmall,
            )
        }
        if (useFirebase) {
            OutlinedButton(
                onClick = {
                    runCatching { googleLauncher.launch(com.aiplanner.data.FirebaseSession.googleSignInIntent(ctx)) }
                        .onFailure { vm.showError("Google sign-in is not configured. Download the refreshed Firebase configuration first.") }
                },
                enabled = !busy && googleConfigured,
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Continue with Google") }
            Spacer(Modifier.height(8.dp))
        }
        Button(
            onClick = {
                if (useFirebase) {
                    if (isRegister) vm.firebaseRegister(name, email, password)
                    else vm.firebaseLogin(ctx, email, password) { vm.user.value?.let(onLoggedIn) }
                } else if (isRegister) {
                    vm.register(ctx, name, email, password) { vm.user.value?.let(onLoggedIn) }
                } else {
                    vm.login(ctx, email, password) { vm.user.value?.let(onLoggedIn) }
                }
            },
            enabled = !busy && email.isNotBlank() && password.isNotBlank(),
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(12.dp),
            colors = ButtonDefaults.buttonColors(
                containerColor = ThemeColors.brandPink,
                contentColor = Color.White,
                disabledContainerColor = ThemeColors.brandPink.copy(alpha = 0.45f),
                disabledContentColor = Color.White.copy(alpha = 0.9f),
            ),
        ) { Text(if (busy) "Please wait" else if (isRegister) "Create account" else "Log in", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold) }
        Spacer(Modifier.height(12.dp))
        TextButton(onClick = { isRegister = !isRegister }, modifier = Modifier.fillMaxWidth()) {
            Text(if (isRegister) "Already have an account? Log in" else "New here? Create an account", fontWeight = FontWeight.Bold, color = ThemeColors.brandPurple)
        }
    }
}

/** Native system ringtone picker row. Shows the current tone's title
 *  (or "Default"), updates [current] via [onPicked] with the URI string
 *  the backend stores ("default" stays the stored value for default). */
@Composable
private fun RingtoneRow(label: String, current: String, type: Int, onPicked: (String) -> Unit) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var playing by remember(current) { mutableStateOf(false) }
    var ringtone by remember(current) { mutableStateOf<android.media.Ringtone?>(null) }
    val launcher = rememberLauncherForActivityResult(
        ActivityResultContracts.StartActivityForResult()) { res ->
        val uri: Uri? = if (android.os.Build.VERSION.SDK_INT >= 33) {
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI, Uri::class.java)
        } else {
            @Suppress("DEPRECATION")
            res.data?.getParcelableExtra(RingtoneManager.EXTRA_RINGTONE_PICKED_URI)
        }
        onPicked(uri?.toString() ?: "default")
    }
    val title = if (current.isBlank() || current == "default") "Default"
        else runCatching { RingtoneManager.getRingtone(ctx, Uri.parse(current))?.getTitle(ctx) }
            .getOrNull() ?: current.takeLast(28)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(label, style = MaterialTheme.typography.labelLarge)
            Text(title, style = MaterialTheme.typography.bodySmall,
                 color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (current.isNotBlank() && current != "default") {
            TextButton(onClick = {
                if (playing) {
                    ringtone?.stop(); playing = false; ringtone = null
                } else {
                    val r = runCatching { RingtoneManager.getRingtone(ctx, Uri.parse(current)) }.getOrNull()
                    r?.play(); ringtone = r; playing = r != null
                }
            }) { Text(if (playing) "Stop" else "▶ Preview") }
        }
        OutlinedButton(onClick = {
            val i = Intent(RingtoneManager.ACTION_RINGTONE_PICKER).apply {
                putExtra(RingtoneManager.EXTRA_RINGTONE_TYPE, type)
                putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_DEFAULT, true)
                putExtra(RingtoneManager.EXTRA_RINGTONE_SHOW_SILENT, true)
                if (current.isNotBlank() && current != "default") {
                    putExtra(RingtoneManager.EXTRA_RINGTONE_EXISTING_URI, Uri.parse(current))
                }
            }
            launcher.launch(i)
        }) { Text("Choose") }
    }
}

@Composable
fun SettingsScreen(
    user: UserDto?,
    onSave: (name: String, alarm: String, notif: String, theme: String, notifs: Boolean) -> Unit,
    onLogout: () -> Unit = {},
) {
    var name by remember(user?.id) { mutableStateOf(user?.name ?: "") }
    var alarm by remember(user?.id) { mutableStateOf(user?.alarm_ringtone ?: "") }
    var notif by remember(user?.id) { mutableStateOf(user?.notification_ringtone ?: "") }
    var theme by remember(user?.id) { mutableStateOf(user?.theme ?: "system") }
    var enabled by remember(user?.id) { mutableStateOf(user?.notifications_enabled ?: true) }

    Column(Modifier.fillMaxSize().padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Text("Everything here can also be changed by chatting with the AI.",
             style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        OutlinedTextField(name, { name = it }, label = { Text("Name") }, modifier = Modifier.fillMaxWidth())
        // Native ringtone pickers (system UI) with preview. One field per
        // tone - alarm and notification are separate settings.
        RingtoneRow("Alarm ringtone (global default)", alarm, RingtoneManager.TYPE_ALARM) { alarm = it }
        RingtoneRow("Notification ringtone (global default)", notif, RingtoneManager.TYPE_NOTIFICATION) { notif = it }
        Text("Per-plan and per-task tones override these; a blank override means “inherit”.",
             style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Theme"); Spacer(Modifier.width(8.dp))
            listOf("system", "light", "dark").forEach { t ->
                FilterChip(selected = theme == t, onClick = { theme = t }, label = { Text(t) })
                Spacer(Modifier.width(6.dp))
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Notifications", Modifier.weight(1f))
            Switch(enabled, { enabled = it })
        }
        Button(
            onClick = { onSave(name, alarm, notif, theme, enabled) },
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Save settings") }
        // Exact-alarm permission lives in system Settings (Android 12+).
        // Entry point here too, so it's one tap from Settings whenever
        // the user wants on-time alarms. Re-read on every resume so its
        // label is fresh after returning from the system screen.
        val sctx = androidx.compose.ui.platform.LocalContext.current
        var exactOk by remember {
            mutableStateOf(
                if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
                    sctx.getSystemService(android.app.AlarmManager::class.java)?.canScheduleExactAlarms() ?: true
                } else true
            )
        }
        var battExempt by remember {
            mutableStateOf(
                (sctx.getSystemService(android.os.PowerManager::class.java)
                    ?.isIgnoringBatteryOptimizations(sctx.packageName) ?: false)
            )
        }
        val lifecycleOwner = androidx.compose.ui.platform.LocalLifecycleOwner.current
        androidx.compose.runtime.DisposableEffect(lifecycleOwner) {
            val observer = androidx.lifecycle.LifecycleEventObserver { _, event ->
                if (event == androidx.lifecycle.Lifecycle.Event.ON_RESUME) {
                    if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
                        exactOk = sctx.getSystemService(android.app.AlarmManager::class.java)
                            ?.canScheduleExactAlarms() ?: true
                    }
                    battExempt = sctx.getSystemService(android.os.PowerManager::class.java)
                        ?.isIgnoringBatteryOptimizations(sctx.packageName) ?: false
                }
            }
            lifecycleOwner.lifecycle.addObserver(observer)
            onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
        }
        OutlinedButton(
            onClick = {
                if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.S) {
                    sctx.startActivity(android.content.Intent(
                        android.provider.Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM,
                        Uri.parse("package:${sctx.packageName}")))
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text(if (exactOk) "Exact alarms: allowed ✓" else "Allow exact alarms (on-time alerts)") }
        // Battery optimization exemption: without it some OEMs (ColorOS etc.)
        // delay exact alarms / kill background sync. One tap requests it.
        OutlinedButton(
            onClick = {
                if (!battExempt) {
                    sctx.startActivity(android.content.Intent(
                        android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:${sctx.packageName}")))
                }
            },
            modifier = Modifier.fillMaxWidth(),
        ) { Text(if (battExempt) "Battery optimization: ignored ✓ (on-time alarms)" else "Allow in background (ignore battery optimization)") }
        if (!user?.notification_prefs.isNullOrEmpty()) {
            Text("Notification rules", style = MaterialTheme.typography.titleSmall)
            user!!.notification_prefs.forEach { pref ->
                val day = pref.weekday?.let {
                    listOf("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun").getOrElse(it) { "?" } } ?: "every day"
                Text("${pref.category} notifications ${if (pref.enabled) "on" else "off"} - $day",
                     style = MaterialTheme.typography.bodySmall)
            }
        }
        OutlinedButton(onClick = onLogout, modifier = Modifier.fillMaxWidth()) { Text("Log out") }
    }
}
