package com.aiplanner

import org.junit.Assert.assertEquals
import org.junit.Test

class ReleaseConfigTest {
    @Test
    fun releaseUrlMustBeHttpsAndHasTrailingSlash() {
        assertEquals(
            "https://api.example.test/",
            ReleaseConfig.normalizeBaseUrl("https://api.example.test", release = true),
        )
    }

    @Test(expected = IllegalArgumentException::class)
    fun releaseUrlRejectsCleartextHttp() {
        ReleaseConfig.normalizeBaseUrl("http://127.0.0.1:8000/", release = true)
    }

    @Test
    fun debugUrlMayUseLocalHttp() {
        assertEquals(
            "http://127.0.0.1:8000/",
            ReleaseConfig.normalizeBaseUrl("http://127.0.0.1:8000", release = false),
        )
    }

    @Test(expected = IllegalArgumentException::class)
    fun urlRejectsMissingHost() {
        ReleaseConfig.normalizeBaseUrl("https:///planner", release = true)
    }
}
