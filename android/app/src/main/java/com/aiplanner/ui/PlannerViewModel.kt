package com.aiplanner.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiplanner.data.ApiClient
import com.aiplanner.data.NoteDto
import com.aiplanner.data.PlanCreateDto
import com.aiplanner.data.PlanDto
import com.aiplanner.data.TaskCreateDto
import com.aiplanner.data.TaskDto
import com.aiplanner.data.TaskUpdateDto
import java.time.LocalDate
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject

enum class PlannerRange { DAY, WEEK, MONTH }

class PlannerViewModel : ViewModel() {
    private val _tasks = MutableStateFlow<List<TaskDto>>(emptyList())
    val tasks: StateFlow<List<TaskDto>> = _tasks

    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error

    // ---- Recursive plans ----
    private val _rootPlans = MutableStateFlow<List<PlanDto>>(emptyList())
    val rootPlans: StateFlow<List<PlanDto>> = _rootPlans

    private val _detailPlan = MutableStateFlow<PlanDto?>(null)
    val detailPlan: StateFlow<PlanDto?> = _detailPlan

    private val _childPlans = MutableStateFlow<List<PlanDto>>(emptyList())
    val childPlans: StateFlow<List<PlanDto>> = _childPlans

    private val _planTasks = MutableStateFlow<List<TaskDto>>(emptyList())
    val planTasks: StateFlow<List<TaskDto>> = _planTasks

    private val _planNotes = MutableStateFlow<List<NoteDto>>(emptyList())
    val planNotes: StateFlow<List<NoteDto>> = _planNotes

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy

    /** fired after any mutation so MainActivity can re-arm alarms */
    var onMutated: (() -> Unit)? = null

    private fun jsonBody(build: JSONObject.() -> JSONObject): okhttp3.RequestBody =
        build(JSONObject()).toString().toRequestBody("application/json".toMediaType())


    fun load(range: PlannerRange, anchor: LocalDate = LocalDate.now()) {
        val (start, end) = when (range) {
            PlannerRange.DAY -> anchor to anchor
            PlannerRange.WEEK -> anchor.minusDays(anchor.dayOfWeek.value - 1L) to
                anchor.plusDays((7 - anchor.dayOfWeek.value).toLong())
            PlannerRange.MONTH -> anchor.withDayOfMonth(1) to anchor.withDayOfMonth(anchor.lengthOfMonth())
        }
        viewModelScope.launch {
            try {
                _tasks.value = ApiClient.service.listTasks(start.toString(), end.toString())
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Can't reach backend at ${ApiClient::class.simpleName}. " +
                    "Check ApiClient.BASE_URL and that run.py is running."
            }
        }
    }

    fun setStatus(task: TaskDto, status: String) {
        viewModelScope.launch {
            ApiClient.service.updateTask(task.id, TaskUpdateDto(status = status))
            load(PlannerRange.DAY, LocalDate.parse(task.date))
            // Plan detail has its own task list + progress counts; refresh
            // them too or Done/Partial/Skip looks like it did nothing.
            if (_planTasks.value.any { it.id == task.id }) mutated()
        }
    }

    /** Save a per-task alarm ringtone (""/"default" = user's global tone). */
    fun setTaskRingtone(task: TaskDto, tone: String) {
        viewModelScope.launch {
            ApiClient.service.updateTask(task.id, TaskUpdateDto(alarm_ringtone = tone))
            load(if (task.date == LocalDate.now().toString()) PlannerRange.DAY else PlannerRange.WEEK,
                 LocalDate.parse(task.date))
            if (_planTasks.value.any { it.id == task.id }) mutated()
        }
    }

    fun refresh() = load(PlannerRange.DAY)

    // ---------------- plans ----------------
    fun loadRootPlans() {
        viewModelScope.launch {
            try {
                _rootPlans.value = ApiClient.service.listPlans()
            } catch (e: Exception) {
                _error.value = "Couldn't load your plans - is the backend running?"
            }
        }
    }

    /** Load one plan's focused detail: itself, direct children, its own
     *  tasks (today ± wide window via plan filter) and notes. Rest of the
     *  hierarchy is reached by opening child plans, not dumped here. */
    fun openPlan(planId: Int) {
        viewModelScope.launch {
            _busy.value = true
            try {
                val plan = ApiClient.service.getPlan(planId)
                _detailPlan.value = plan
                // Direct children come from the plan payload's `children`
                // summaries; hydrate each (small N) for full detail rows.
                _childPlans.value = plan.children.mapNotNull { child ->
                    runCatching { ApiClient.service.getPlan(child.id) }.getOrNull()
                }
                val today = LocalDate.now()
                _planTasks.value = ApiClient.service.listTasks(
                    today.minusDays(366).toString(), today.plusDays(366).toString(),
                    planId = planId)
                _planNotes.value = ApiClient.service.listNotes(planId)
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't open that plan - is the backend running?"
            } finally {
                _busy.value = false
            }
        }
    }

    fun closePlan() {
        _detailPlan.value = null
        _childPlans.value = emptyList()
        _planTasks.value = emptyList()
        _planNotes.value = emptyList()
    }

    private fun mutated() {
        onMutated?.invoke()
        _detailPlan.value?.let { openPlan(it.id) }
        loadRootPlans()
    }

    fun createPlan(dto: PlanCreateDto, onDone: (PlanDto?) -> Unit = {}) {
        viewModelScope.launch {
            _busy.value = true
            try {
                val created = ApiClient.service.createPlan(dto)
                _error.value = null
                onDone(created)
                mutated()
            } catch (e: Exception) {
                _error.value = "Couldn't create the plan (backend unreachable or invalid parent)."
                onDone(null)
            } finally {
                _busy.value = false
            }
        }
    }

    /** Generic PATCH via raw JSON so explicit nulls (reset-to-inherit,
     *  move-to-root) and absent keys stay distinct. */
    fun patchPlan(planId: Int, build: JSONObject.() -> JSONObject) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.updatePlanRaw(planId, jsonBody(build))
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't save those changes. (A plan can't be moved inside its own subtree.)"
            } finally {
                _busy.value = false
                mutated()
            }
        }
    }

    fun deletePlan(planId: Int) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.deletePlan(planId)
                if (_detailPlan.value?.id == planId) closePlan()
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't delete that plan."
            } finally {
                _busy.value = false
                loadRootPlans()
                onMutated?.invoke()
            }
        }
    }

    fun createTaskInPlan(dto: TaskCreateDto) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.createTask(dto)
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't add that task."
            } finally {
                _busy.value = false
                mutated()
            }
        }
    }

    fun deleteTask(taskId: Int) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.deleteTask(taskId)
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't delete that task."
            } finally {
                _busy.value = false
                mutated()
                load(PlannerRange.DAY, LocalDate.now())
            }
        }
    }

    fun addNote(planId: Int, title: String, content: String) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.createNote(
                    com.aiplanner.data.NoteCreateDto(plan_id = planId, title = title, content = content))
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't add that note."
            } finally {
                _busy.value = false
                mutated()
            }
        }
    }

    fun deleteNote(noteId: Int) {
        viewModelScope.launch {
            _busy.value = true
            try {
                ApiClient.service.deleteNote(noteId)
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Couldn't delete that note."
            } finally {
                _busy.value = false
                mutated()
            }
        }
    }
}
