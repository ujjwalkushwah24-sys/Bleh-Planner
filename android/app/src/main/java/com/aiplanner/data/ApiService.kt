package com.aiplanner.data

import android.content.Context
import com.aiplanner.BuildConfig
import okhttp3.Interceptor
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.POST
import retrofit2.http.PATCH
import retrofit2.http.Path
import retrofit2.http.Query
import java.util.concurrent.TimeUnit

/**
 * Backend base URL (build-overridable via AI_PLANNER_BASE_URL).
 * - Emulator reaches your PC at 10.0.2.2
 * - Real phone on same Wi-Fi: e.g. http://192.168.1.5:8000/
 */
object ApiClient {
    val BASE_URL: String = BuildConfig.AI_PLANNER_BASE_URL

    @Volatile var authToken: String? = null
    @Volatile var currentUser: UserDto? = null

    private val authInterceptor = Interceptor { chain ->
        val req = chain.request().newBuilder().apply {
            authToken?.let { header("Authorization", "Bearer $it") }
        }.build()
        chain.proceed(req)
    }

    val service: ApiService by lazy {
        val client = OkHttpClient.Builder()
            .addInterceptor(authInterceptor)
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(180, TimeUnit.SECONDS) // LLM chat on local GPU can take ~60s cold
            .writeTimeout(15, TimeUnit.SECONDS)
            .build()
        Retrofit.Builder()
            .baseUrl(BASE_URL)
            .client(client)
            .addConverterFactory(GsonConverterFactory.create())
            .build()
            .create(ApiService::class.java)
    }
}

object SessionStore {
    private const val PREFS = "ai_planner_session"
    private const val KEY_TOKEN = "token"
    private const val KEY_USER_ID = "user_id"

    fun save(ctx: Context, token: String, user: UserDto) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString(KEY_TOKEN, token).putInt(KEY_USER_ID, user.id).apply()
        ApiClient.authToken = token
        ApiClient.currentUser = user
    }

    fun restore(ctx: Context): Boolean {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val token = p.getString(KEY_TOKEN, null) ?: return false
        ApiClient.authToken = token
        return true
    }

    fun clear(ctx: Context) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply()
        ApiClient.authToken = null
        ApiClient.currentUser = null
    }

    fun userId(ctx: Context): Int =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getInt(KEY_USER_ID, 0)
}

// ---- DTOs mirrored from the FastAPI schemas ----
data class NotificationPrefDto(val category: String, val weekday: Int?, val enabled: Boolean)

data class UserDto(
    val id: Int, val name: String, val email: String,
    val alarm_ringtone: String, val notification_ringtone: String,
    val theme: String, val notifications_enabled: Boolean,
    val notification_prefs: List<NotificationPrefDto> = emptyList(),
)

data class UserUpdateDto(
    val name: String? = null,
    val alarm_ringtone: String? = null,
    val notification_ringtone: String? = null,
    val theme: String? = null,
    val notifications_enabled: Boolean? = null,
)

data class TaskDto(
    val id: Int, val user_id: Int, val title: String, val description: String,
    val date: String, val start_time: String, val end_time: String,
    val category: String, val status: String, val actual_minutes: Float,
    // Raw nullable overrides (null = inherit from plan / user defaults).
    val alarm_enabled: Boolean? = null, val alarm_minutes_before: Int? = null,
    val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
    // Server-resolved effective values (used for scheduling + display).
    val effective_alarm_enabled: Boolean = true, val effective_alarm_minutes_before: Int = 0,
    val effective_alarm_ringtone: String = "default",
    val effective_notification_enabled: Boolean = true,
    val effective_notification_minutes_before: Int = 0,
    val effective_notification_ringtone: String = "default",
    val alert_customized: Boolean = false,
    val plan_id: Int? = null,
    val recurring: String = "none",
)

data class TaskCreateDto(
    val title: String, val date: String, val start_time: String, val end_time: String,
    val description: String? = null, val category: String? = null,
    val plan_id: Int? = null, val recurring: String? = null,
    val alarm_enabled: Boolean? = null, val alarm_minutes_before: Int? = null,
    val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
)

data class TaskUpdateDto(
    val title: String? = null, val description: String? = null,
    val date: String? = null, val start_time: String? = null, val end_time: String? = null,
    val category: String? = null, val status: String? = null,
    val actual_minutes: Float? = null, val alarm_enabled: Boolean? = null,
    val alarm_minutes_before: Int? = null, val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
    val plan_id: Int? = null,
    val recurring: String? = null,
)

// ---- Recursive plans + notes (mirrors backend schemas) ----
data class BreadcrumbDto(val id: Int, val title: String)

data class ChildPlanDto(
    val id: Int, val title: String, val category: String = "other",
    val completed_count: Int = 0, val total_count: Int = 0,
    // Schedule + resolved alerts so resync can arm nested plan reminders
    // from the parent payload without fetching each child first.
    val scheduled_date: String? = null, val start_time: String? = null,
    val effective_alarm_enabled: Boolean = true, val effective_alarm_minutes_before: Int = 0,
    val effective_alarm_ringtone: String = "default",
    val effective_notification_enabled: Boolean = true,
    val effective_notification_minutes_before: Int = 0,
    val effective_notification_ringtone: String = "default",
)

data class PlanDto(
    val id: Int, val user_id: Int, val parent_id: Int? = null, val title: String,
    val description: String = "", val objective: String = "", val category: String = "other",
    val sort_order: Int = 0, val scheduled_date: String? = null, val start_time: String? = null,
    val alarm_enabled: Boolean? = null, val alarm_minutes_before: Int? = null,
    val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
    val effective_alarm_enabled: Boolean = true, val effective_alarm_minutes_before: Int = 0,
    val effective_alarm_ringtone: String = "default",
    val effective_notification_enabled: Boolean = true,
    val effective_notification_minutes_before: Int = 0,
    val effective_notification_ringtone: String = "default",
    val alert_customized: Boolean = false,
    val completed_count: Int = 0, val total_count: Int = 0, val progress_percent: Double = 0.0,
    val child_plan_count: Int = 0, val task_count: Int = 0, val note_count: Int = 0,
    val children: List<ChildPlanDto> = emptyList(),
    val breadcrumbs: List<BreadcrumbDto> = emptyList(),
)

data class PlanCreateDto(
    val title: String, val description: String? = null, val objective: String? = null,
    val category: String? = null, val parent_id: Int? = null,
    val scheduled_date: String? = null, val start_time: String? = null,
    val sort_order: Int? = null,
    val alarm_enabled: Boolean? = null, val alarm_minutes_before: Int? = null,
    val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
)

/** PATCH payload: alert fields set to null mean "reset to inherit". Gson
 *  serializes nulls by default, so only fields the caller actually sets
 *  may be non-null when they mean "leave unchanged" - call sites build
 *  these with named args and the server treats absent keys vs explicit
 *  null via model_fields_set, so DTOs must NOT be built with blanket
 *  nulls for fields meant to stay untouched. */
data class PlanUpdateDto(
    val title: String? = null, val description: String? = null, val objective: String? = null,
    val category: String? = null, val sort_order: Int? = null,
    val scheduled_date: String? = null, val start_time: String? = null,
    val alarm_enabled: Boolean? = null, val alarm_minutes_before: Int? = null,
    val alarm_ringtone: String? = null,
    val notification_enabled: Boolean? = null, val notification_minutes_before: Int? = null,
    val notification_ringtone: String? = null,
)

data class NoteDto(
    val id: Int, val user_id: Int, val plan_id: Int? = null, val title: String = "",
    val content: String = "", val sort_order: Int = 0,
)

data class NoteCreateDto(
    val plan_id: Int? = null, val title: String = "", val content: String = "",
    val sort_order: Int? = null,
)

data class NoteUpdateDto(
    val title: String? = null, val content: String? = null, val sort_order: Int? = null,
)

data class ChatRequestDto(val user_id: Int? = null, val message: String, val plan_id: Int? = null)

data class PlanHistoryDto(
    val messages: List<ChatHistoryMessageDto> = emptyList(),
)

data class ChatHistoryMessageDto(val id: Int, val role: String, val content: String)
data class ChatResponseDto(
    val status: String = "ok",
    val reply: String,
    val actions: List<Map<String, Any>> = emptyList(),
    val pending_id: Int? = null,
    val pending_summary: List<String> = emptyList(),
    val undo_id: Int? = null,
    val warnings: List<String> = emptyList(),
)

data class DashboardDto(
    val daily: List<Map<String, Any>>, val weekly: List<Map<String, Any>>,
    val monthly: List<Map<String, Any>>, val completion_percent: Double,
    val category_breakdown: Map<String, Any>, val insights: List<String>,
    val ai_summary: String,
    val anchor: String? = null,
)

data class RegisterRequest(val name: String, val email: String, val password: String)
data class LoginRequest(val email: String, val password: String)
data class TokenDto(val access_token: String, val token_type: String, val user: UserDto)

data class CheckInDto(val task_id: Int, val title: String, val date: String, val end_time: String, val message: String)
data class CheckInsDto(val check_ins: List<CheckInDto>)
data class CheckInAckDto(val task_id: Int, val date: String)

interface ApiService {
    @POST("users")
    suspend fun register(@Body body: RegisterRequest): TokenDto

    @POST("users/login")
    suspend fun login(@Body body: LoginRequest): TokenDto

    @GET("users/me")
    suspend fun me(): UserDto

    @GET("users/{id}")
    suspend fun getUser(@Path("id") id: Int): UserDto

    @PATCH("users/{id}")
    suspend fun updateUser(@Path("id") id: Int, @Body body: UserUpdateDto): UserDto

    @GET("tasks")
    suspend fun listTasks(
        @Query("start") start: String,
        @Query("end") end: String,
        @Query("category") category: String? = null,
        @Query("plan_id") planId: Int? = null,
    ): List<TaskDto>

    @POST("tasks")
    suspend fun createTask(@Body body: TaskCreateDto): TaskDto

    @PATCH("tasks/{id}")
    suspend fun updateTask(@Path("id") id: Int, @Body body: TaskUpdateDto): TaskDto

    @retrofit2.http.DELETE("tasks/{id}")
    suspend fun deleteTask(@Path("id") id: Int): Map<String, Any>

    // ---- Recursive plans ----
    /** scope=all flattens the whole tree (alarm resync); default roots. */
    @GET("plans")
    suspend fun listPlans(@retrofit2.http.Query("scope") scope: String? = null): List<PlanDto>

    @GET("plans/{id}")
    suspend fun getPlan(@Path("id") id: Int): PlanDto

    @POST("plans")
    suspend fun createPlan(@Body body: PlanCreateDto): PlanDto

    /** Raw-JSON move: parent assignment needs explicit-null support
     *  (null = move to root), which the data-class DTO cannot express
     *  field-presence-wise. Callers pass a fully-formed JSON body. */
    @PATCH("plans/{id}")
    suspend fun updatePlanRaw(@Path("id") id: Int, @Body body: okhttp3.RequestBody): PlanDto

    @retrofit2.http.DELETE("plans/{id}")
    suspend fun deletePlan(@Path("id") id: Int): Map<String, Any>

    @GET("plans/notes")
    suspend fun listNotes(@Query("plan_id") planId: Int? = null): List<NoteDto>

    @POST("plans/notes")
    suspend fun createNote(@Body body: NoteCreateDto): NoteDto

    @PATCH("plans/notes/{id}")
    suspend fun updateNote(@Path("id") id: Int, @Body body: NoteUpdateDto): NoteDto

    @retrofit2.http.DELETE("plans/notes/{id}")
    suspend fun deleteNote(@Path("id") id: Int): Map<String, Any>

    @POST("chat")
    suspend fun chat(@Body body: ChatRequestDto): ChatResponseDto

    @GET("chat/plan/{id}")
    suspend fun planChatHistory(@Path("id") planId: Int): PlanHistoryDto

    @POST("chat/{pending_id}/confirm")
    suspend fun confirmChat(@Path("pending_id") pendingId: Int): ChatResponseDto

    @POST("chat/{pending_id}/cancel")
    suspend fun cancelChat(@Path("pending_id") pendingId: Int): ChatResponseDto

    @POST("chat/{undo_id}/undo")
    suspend fun undoChat(@Path("undo_id") undoId: Int): ChatResponseDto

    @GET("dashboard/{user_id}")
    suspend fun dashboard(
        @Path("user_id") userId: Int,
        @Query("end") end: String? = null,
    ): DashboardDto

    @GET("check-ins")
    suspend fun checkIns(): CheckInsDto

    /** Record a check-in as sent; call ONLY after its notification posted. */
    @POST("check-ins/ack")
    suspend fun ackCheckIn(@Body body: CheckInAckDto)
}
