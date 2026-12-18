package com.aiplanner.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiplanner.data.ApiClient
import com.aiplanner.data.DashboardDto
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch

class DashboardViewModel : ViewModel() {
    private val _data = MutableStateFlow<DashboardDto?>(null)
    val data: StateFlow<DashboardDto?> = _data

    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error

    private val _loading = MutableStateFlow(false)
    val loading: StateFlow<Boolean> = _loading

    /** History anchor: every window ends at this date (null = today). */
    private val _anchor = MutableStateFlow<java.time.LocalDate?>(null)
    val anchor: StateFlow<java.time.LocalDate?> = _anchor

    var userId: Int = 1

    fun load(anchor: java.time.LocalDate? = _anchor.value) {
        _anchor.value = anchor
        viewModelScope.launch {
            _loading.value = true
            try {
                _data.value = ApiClient.service.dashboard(
                    ApiClient.currentUser?.id ?: userId,
                    anchor?.toString())
                _error.value = null
            } catch (e: Exception) {
                _error.value = "Dashboard unavailable - is the backend running?"
            } finally {
                _loading.value = false
            }
        }
    }

    fun loadToday() = load(null)
}
