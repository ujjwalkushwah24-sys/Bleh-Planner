import java.net.URI

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.google.gms.google-services")
}

android {
    namespace = "com.aiplanner"
    compileSdk = 35

    val rawReleaseApiUrl = providers.gradleProperty("AI_PLANNER_RELEASE_URL")
        .orElse(providers.environmentVariable("AI_PLANNER_RELEASE_URL"))
        .orNull
        ?.trim()
    val isReleaseTask = gradle.startParameter.taskNames.any { it.lowercase().contains("release") }
    val releaseApiUrl = rawReleaseApiUrl?.let { value ->
        val uri = runCatching { URI(value) }
            .getOrElse { error("AI_PLANNER_RELEASE_URL must be a valid absolute URL") }
        require(uri.scheme.equals("https", ignoreCase = true) && !uri.host.isNullOrBlank()) {
            "AI_PLANNER_RELEASE_URL must be an absolute HTTPS URL for release builds"
        }
        require(uri.userInfo == null && uri.fragment == null) {
            "AI_PLANNER_RELEASE_URL must not contain credentials or a fragment"
        }
        if (value.endsWith('/')) value else "$value/"
    }
    if (isReleaseTask) {
        require(!releaseApiUrl.isNullOrBlank()) {
            "AI_PLANNER_RELEASE_URL must be set for release builds"
        }
    }

    defaultConfig {
        applicationId = "com.aiplanner"
        // USB phone testing: `adb reverse tcp:8000 tcp:8000` makes the
        // phone's 127.0.0.1:8000 reach this PC. Wi-Fi: use the PC LAN IP.
        buildConfigField(
            "String",
            "AI_PLANNER_BASE_URL",
            "\"${if (isReleaseTask) releaseApiUrl else "http://127.0.0.1:8000/"}\"",
        )
        minSdk = 26
        targetSdk = 35
        versionCode = 5
        versionName = "1.3.1"
    }

    signingConfigs {
        create("release") {
            val store = System.getenv("AI_PLANNER_KEYSTORE")
            val storePassword = System.getenv("AI_PLANNER_KEYSTORE_PASSWORD")
            val alias = System.getenv("AI_PLANNER_KEY_ALIAS")
            val keyPassword = System.getenv("AI_PLANNER_KEY_PASSWORD")
            if (isReleaseTask) {
                require(!store.isNullOrBlank() && !storePassword.isNullOrBlank()) {
                    "AI_PLANNER_KEYSTORE and AI_PLANNER_KEYSTORE_PASSWORD are required for release builds"
                }
                require(!alias.isNullOrBlank() && !keyPassword.isNullOrBlank()) {
                    "AI_PLANNER_KEY_ALIAS and AI_PLANNER_KEY_PASSWORD are required for release builds"
                }
                require(file(store).isFile) { "AI_PLANNER_KEYSTORE must point to an existing keystore" }
                storeFile = file(store)
                this.storePassword = storePassword
                keyAlias = alias
                this.keyPassword = keyPassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            signingConfig = signingConfigs.getByName("release")
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.09.03"))
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.6")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.6")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("com.squareup.retrofit2:retrofit:2.11.0")
    implementation("com.squareup.retrofit2:converter-gson:2.11.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation(platform("com.google.firebase:firebase-bom:33.7.0"))
    implementation("com.google.firebase:firebase-auth")
    implementation("com.google.android.gms:play-services-auth:21.2.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.8.1")
    testImplementation("junit:junit:4.13.2")
}

