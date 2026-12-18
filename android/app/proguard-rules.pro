# Retrofit + Gson: keep DTO field names so JSON keys survive R8 shrinking.
-keep class com.aiplanner.data.** { *; }
-keepattributes Signature, InnerClasses, EnclosingMethod
-dontwarn retrofit2.**
-dontwarn okhttp3.**
-dontwarn okio.**
-keep class retrofit2.** { *; }
