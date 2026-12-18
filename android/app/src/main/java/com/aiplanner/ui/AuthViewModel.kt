package com.aiplanner.ui

import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.aiplanner.alarms.SyncScheduler
import com.aiplanner.data.ApiClient
import com.aiplanner.data.FirebaseSession
import com.aiplanner.data.LoginRequest
import com.aiplanner.data.RegisterRequest
import com.aiplanner.data.SessionStore
import com.aiplanner.data.UserDto
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import retrofit2.HttpException

class AuthViewModel : ViewModel() {
    private val _user = MutableStateFlow<UserDto?>(ApiClient.currentUser)
    val user: StateFlow<UserDto?> = _user

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy

    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error

    /** Returns true if a stored token still validates against the backend. */
    suspend fun restore(ctx: Context): Boolean {
        val firebaseToken = runCatching { FirebaseSession.restore() }.getOrNull()
        if (firebaseToken != null) {
            ApiClient.authToken = firebaseToken
            return runCatching {
                val me = ApiClient.service.me()
                _user.value = me
                ApiClient.currentUser = me
                true
            }.getOrElse {
                FirebaseSession.signOut()
                ApiClient.authToken = null
                false
            }
        }
        if (!SessionStore.restore(ctx)) return false
        return try {
            val me = ApiClient.service.me()
            _user.value = me
            ApiClient.currentUser = me
            true
        } catch (e: Exception) {
            SessionStore.clear(ctx)
            false
        }
    }

    fun googleLogin(ctx: Context, data: android.content.Intent?, onDone: () -> Unit) {
        viewModelScope.launch {
            _busy.value = true; _error.value = null
            try {
                SessionStore.clear(ctx)
                ApiClient.authToken = FirebaseSession.signInWithGoogle(ctx, data)
                val me = ApiClient.service.me()
                ApiClient.currentUser = me
                _user.value = me
                SyncScheduler.enqueueResync(ctx, force = true); SyncScheduler.enqueueCheckIns(ctx)
                onDone()
            } catch (e: Exception) {
                ApiClient.authToken = null
                _error.value = "Google sign-in could not be completed. Check Firebase configuration and try again."
            } finally { _busy.value = false }
        }
    }

    fun firebaseLogin(ctx: Context, email: String, password: String, onDone: () -> Unit) {
        viewModelScope.launch {
            _busy.value = true; _error.value = null
            try {
                SessionStore.clear(ctx)
                ApiClient.authToken = FirebaseSession.signIn(email, password)
                val me = ApiClient.service.me()
                ApiClient.currentUser = me
                _user.value = me
                SyncScheduler.enqueueResync(ctx, force = true); SyncScheduler.enqueueCheckIns(ctx)
                onDone()
            } catch (e: Exception) {
                ApiClient.authToken = null
                _error.value = e.message ?: "Firebase sign-in failed."
            } finally { _busy.value = false }
        }
    }

    fun firebaseRegister(name: String, email: String, password: String) {
        viewModelScope.launch {
            _busy.value = true; _error.value = null
            try {
                FirebaseSession.register(name, email, password)
            } catch (e: Exception) {
                _error.value = e.message ?: "Check your email to verify the account."
            } finally { _busy.value = false }
        }
    }

    fun login(ctx: Context, email: String, password: String, onDone: () -> Unit) {
        viewModelScope.launch {
            _busy.value = true; _error.value = null
            try {
                val resp = ApiClient.service.login(LoginRequest(email.trim(), password))
                SessionStore.save(ctx, resp.access_token, resp.user)
                _user.value = resp.user
                SyncScheduler.enqueueResync(ctx, force = true); SyncScheduler.enqueueCheckIns(ctx)
                onDone()
            } catch (e: HttpException) {
                _error.value = if (e.code() == 401) "Invalid email or password." else httpError(e)
            } catch (e: Exception) {
                _error.value = networkError(e)
            } finally { _busy.value = false }
        }
    }

    fun register(ctx: Context, name: String, email: String, password: String, onDone: () -> Unit) {
        viewModelScope.launch {
            _busy.value = true; _error.value = null
            try {
                val resp = ApiClient.service.register(RegisterRequest(name.trim(), email.trim(), password))
                SessionStore.save(ctx, resp.access_token, resp.user)
                _user.value = resp.user
                SyncScheduler.enqueueResync(ctx, force = true); SyncScheduler.enqueueCheckIns(ctx)
                onDone()
            } catch (e: HttpException) {
                _error.value = if (e.code() == 409) "That email is already registered — log in instead."
                               else if (e.code() == 422) "Check the fields: a valid email and a password of 8+ characters."
                               else httpError(e)
            } catch (e: Exception) {
                _error.value = networkError(e)
            } finally { _busy.value = false }
        }
    }

    fun logout(ctx: Context) {
        FirebaseSession.signOut()
        SessionStore.clear(ctx)
        _user.value = null
    }

    fun refreshUser(u: UserDto) { _user.value = u; ApiClient.currentUser = u }

    fun showError(message: String) { _error.value = message }

    private fun httpError(e: HttpException) = when (e.code()) {
        422 -> "Please enter a valid email and password."
        429 -> "Too many attempts. Please try again shortly."
        in 500..599 -> "The service is temporarily unavailable. Please try again."
        else -> "We couldn't sign you in right now. Please try again."
    }
    private fun networkError(e: Exception) =
        "Can't reach the backend at ${ApiClient.BASE_URL}. Check it's running " +
        "(emulator: 10.0.2.2 works; real phone: use your PC's LAN IP). ${e.message ?: ""}"
}
