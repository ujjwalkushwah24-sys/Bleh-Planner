package ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable

private val MidnightColorScheme = darkColorScheme(
    primary = Amber,
    background = Navy,
    surface = Navy,
    onPrimary = Navy,
    onBackground = White,
    onSurface = White
)

@Composable
fun MidnightTheme(
    content: @Composable () -> Unit
) {
    MaterialTheme(
        colorScheme = MidnightColorScheme,
        content = content
    )
}
