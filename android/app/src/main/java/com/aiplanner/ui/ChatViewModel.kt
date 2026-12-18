package com.aiplanner.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiplanner.data.ApiClient
import com.aiplanner.data.ChatRequestDto
import com.aiplanner.data.ChatResponseDto
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class ChatMessage(
    val text: String,
    val fromUser: Boolean,
    val pendingId: Int? = null,
    val pendingSummary: List<String> = emptyList(),
    val undoId: Int? = null,
    val resolved: Boolean = false,
)

class ChatViewModel : ViewModel() {
    private val _messages = MutableStateFlow(
        listOf(ChatMessage("Hey! I'm your planner friend. Ask me to add, move or complete tasks, set goals, or anything else.", false))
    )
    val messages: StateFlow<List<ChatMessage>> = _messages

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading

    var userId: Int = 1
    var onActionsExecuted: (() -> Unit)? = null  // Planner/Dashboard refresh hook

    private fun appendResponse(resp: ChatResponseDto) {
        val body = buildString {
            append(resp.reply)
            if (resp.pending_summary.isNotEmpty()) {
                append("\n\n")
                append(resp.pending_summary.joinToString("\n") { "• $it" })
            }
            if (resp.warnings.isNotEmpty()) {
                append("\n\n⚠ ")
                append(resp.warnings.joinToString(" "))
            }
        }
        _messages.update {
            it + ChatMessage(
                text = body,
                fromUser = false,
                pendingId = resp.pending_id,
                pendingSummary = resp.pending_summary,
                undoId = resp.undo_id,
            )
        }
        if (resp.actions.isNotEmpty()) onActionsExecuted?.invoke()
    }

    private fun resolveMessage(id: Int?, undoId: Int?) {
        _messages.update { list ->
            list.map { msg ->
                when {
                    id != null && msg.pendingId == id -> msg.copy(resolved = true)
                    undoId != null && msg.undoId == undoId -> msg.copy(resolved = true)
                    else -> msg
                }
            }
        }
    }

    /** Plan the contextual chat is scoped to (null = global chat). */
    var scopedPlanId: Int? = null

    fun send(text: String, planId: Int? = scopedPlanId) {
        if (text.isBlank() || _loading.value) return
        _messages.update { it + ChatMessage(text, true) }
        _loading.value = true
        viewModelScope.launch {
            try {
                val resp = ApiClient.service.chat(ChatRequestDto(message = text, plan_id = planId))
                appendResponse(resp)
            } catch (e: Exception) {
                _messages.update {
                    it + ChatMessage("I couldn't reach the planner backend just now. Is run.py running on your PC?", false)
                }
            } finally {
                _loading.value = false
            }
        }
    }

    /** Preload a plan's stored conversation (recoverable history). */
    fun loadPlanHistory(planId: Int) {
        viewModelScope.launch {
            try {
                val hist = ApiClient.service.planChatHistory(planId)
                if (hist.messages.isNotEmpty()) {
                    _messages.value = hist.messages.map { m ->
                        ChatMessage(m.content, m.role == "user")
                    }
                }
            } catch (e: Exception) { /* history is best-effort; chat still works */ }
        }
    }

    fun confirm(pendingId: Int) {
        if (_loading.value) return
        _loading.value = true
        viewModelScope.launch {
            try {
                val resp = ApiClient.service.confirmChat(pendingId)
                resolveMessage(pendingId, null)
                appendResponse(resp)
            } catch (e: Exception) {
                _messages.update {
                    it + ChatMessage("I couldn't reach the planner backend just now, so nothing was confirmed.", false)
                }
            } finally {
                _loading.value = false
            }
        }
    }

    fun cancel(pendingId: Int) {
        if (_loading.value) return
        _loading.value = true
        viewModelScope.launch {
            try {
                val resp = ApiClient.service.cancelChat(pendingId)
                resolveMessage(pendingId, null)
                appendResponse(resp)
            } catch (e: Exception) {
                _messages.update {
                    it + ChatMessage("I couldn't reach the planner backend just now, so the pending change is still unconfirmed.", false)
                }
            } finally {
                _loading.value = false
            }
        }
    }

    fun undo(undoId: Int) {
        if (_loading.value) return
        _loading.value = true
        viewModelScope.launch {
            try {
                val resp = ApiClient.service.undoChat(undoId)
                resolveMessage(null, undoId)
                appendResponse(resp)
            } catch (e: Exception) {
                _messages.update {
                    it + ChatMessage("I couldn't reach the planner backend just now, so nothing was undone.", false)
                }
            } finally {
                _loading.value = false
            }
        }
    }
}
