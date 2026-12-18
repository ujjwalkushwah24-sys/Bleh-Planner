package com.aiplanner.data

import android.content.Context
import com.google.android.gms.auth.api.signin.GoogleSignIn
import com.google.android.gms.auth.api.signin.GoogleSignInOptions
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.GoogleAuthProvider
import kotlinx.coroutines.tasks.await

/** Firebase email/password session bridge for the production client.
 *
 * The backend verifies the Firebase ID token and links it to the existing
 * numeric user by verified email. Legacy JWT sessions remain supported by
 * SessionStore so existing accounts are not forced through a migration.
 */
object FirebaseSession {
    private val auth: FirebaseAuth by lazy { FirebaseAuth.getInstance() }

    fun isGoogleSignInConfigured(context: Context): Boolean = context.resources.getIdentifier(
        "default_web_client_id", "string", context.packageName,
    ) != 0

    fun googleSignInIntent(context: Context): android.content.Intent {
        val resourceId = context.resources.getIdentifier(
            "default_web_client_id", "string", context.packageName,
        )
        require(resourceId != 0) {
            "Google sign-in is not configured. Download the refreshed Firebase configuration first."
        }
        return GoogleSignIn.getClient(
            context,
            GoogleSignInOptions.Builder(GoogleSignInOptions.DEFAULT_SIGN_IN)
                .requestIdToken(context.getString(resourceId))
                .requestEmail()
                .build(),
        ).signInIntent
    }

    suspend fun signInWithGoogle(context: Context, data: android.content.Intent?): String {
        val account = GoogleSignIn.getSignedInAccountFromIntent(data).await()
        val idToken = account.idToken ?: error("Google sign-in did not return an ID token")
        val result = auth.signInWithCredential(GoogleAuthProvider.getCredential(idToken, null)).await()
        val user = result.user ?: error("Firebase did not return a user")
        user.reload().await()
        require(user.isEmailVerified) { "Verify your Google email before signing in." }
        return user.getIdToken(true).await()?.token
            ?: error("Firebase did not return an ID token")
    }

    suspend fun signIn(email: String, password: String): String {
        val result = auth.signInWithEmailAndPassword(email.trim(), password).await()
        val user = result.user ?: error("Firebase did not return a user")
        user.reload().await()
        require(user.isEmailVerified) { "Verify your email before signing in." }
        return user.getIdToken(true).await()?.token
            ?: error("Firebase did not return an ID token")
    }

    suspend fun register(name: String, email: String, password: String): String {
        val result = auth.createUserWithEmailAndPassword(email.trim(), password).await()
        val user = result.user ?: error("Firebase did not return a user")
        val profile = com.google.firebase.auth.userProfileChangeRequest {
            displayName = name.trim()
        }
        user.updateProfile(profile).await()
        user.sendEmailVerification().await()
        auth.signOut()
        throw IllegalStateException("Account created. Check your email, then sign in.")
    }

    suspend fun restore(): String? {
        val user = auth.currentUser ?: return null
        user.reload().await()
        if (!user.isEmailVerified) {
            auth.signOut()
            return null
        }
        return user.getIdToken(true).await()?.token
    }

    fun signOut() {
        auth.signOut()
    }
}
