package com.aiplanner

import java.net.URI

object ReleaseConfig {
    fun normalizeBaseUrl(raw: String, release: Boolean): String {
        val value = raw.trim()
        val uri = runCatching { URI(value) }
            .getOrElse { throw IllegalArgumentException("Invalid backend URL", it) }
        require(uri.scheme != null && uri.host != null) { "Backend URL must include a scheme and host" }
        if (release) require(uri.scheme.equals("https", ignoreCase = true)) {
            "Release backend URL must use HTTPS"
        }
        require(uri.userInfo == null && uri.fragment == null) {
            "Backend URL must not include credentials or fragments"
        }
        return if (value.endsWith('/')) value else "$value/"
    }
}
