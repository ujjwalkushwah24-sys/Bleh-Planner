package ui.components

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

data class Task(val id: Int, val name: String, val time: String, val note: String)

@Composable
fun MainDashboard(tasks: List<Task>) {
    Scaffold(
        topBar = {
            SmallTopAppBar(title = { Text("Bleh!! Planner") })
        }
    ) { padding ->
        LazyColumn(contentPadding = padding) {
            items(tasks) { task ->
                TaskItem(task.name, task.time, task.note)
            }
        }
    }
}
