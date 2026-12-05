package com.limpio.app

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.filled.OpenInNew
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.GridView
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** Selector "Todos | Por carpeta" arriba de una categoría. */
@Composable
fun CategoryModeTabs(vm: BrowseViewModel) {
    val grouped = vm.showingGroups
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)
            .glass(RoundedCornerShape(14.dp)).padding(4.dp)
    ) {
        ModeTab("Todos", Icons.Filled.GridView, !grouped, Modifier.weight(1f)) { vm.setGrouped(false) }
        ModeTab("Por carpeta", Icons.Filled.Folder, grouped, Modifier.weight(1f)) { vm.setGrouped(true) }
    }
}

@Composable
private fun ModeTab(label: String, icon: ImageVector, on: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val bg = if (on) MaterialTheme.colorScheme.onSurface else Color.Transparent
    // Texto claro sobre la píldora oscura (y al revés en modo oscuro).
    val txt = if (on) (if (MaterialTheme.colorScheme.onSurface.luminanceHigh()) Color.Black else Color.White)
        else MaterialTheme.colorScheme.onSurfaceVariant
    Row(
        modifier.clip(RoundedCornerShape(10.dp)).background(bg).clickable(onClick = onClick).padding(vertical = 8.dp),
        horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically
    ) {
        Icon(icon, null, Modifier.size(16.dp), tint = txt)
        Spacer(Modifier.width(6.dp))
        Text(label, color = txt, style = MaterialTheme.typography.labelLarge, fontWeight = if (on) FontWeight.Bold else FontWeight.Normal)
    }
}

private fun Color.luminanceHigh() = (0.299f * red + 0.587f * green + 0.114f * blue) > 0.5f

/** Carpetas donde hay archivos de esta categoría. */
@Composable
fun FolderGroupList(vm: BrowseViewModel) {
    val ctx = LocalContext.current
    val groups = vm.folderGroups()
    val cat = (vm.screen as? Screen.Cat)?.cat
    var sortMenu by remember { mutableStateOf(false) }
    LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(12.dp, 4.dp, 12.dp, 24.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "${vm.entries.size} ${cat?.label?.lowercase().orEmpty()} en ${groups.size} ${if (groups.size == 1) "carpeta" else "carpetas"} · " +
                        formatSize(ctx, vm.entries.sumOf { it.size }),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f)
                )
                Box {
                    TextButton(onClick = { sortMenu = true }) {
                        Text(vm.groupSort.label, style = MaterialTheme.typography.labelMedium)
                        Icon(Icons.Filled.ArrowDropDown, null)
                    }
                    DropdownMenu(expanded = sortMenu, onDismissRequest = { sortMenu = false }) {
                        GroupSort.entries.forEach { g ->
                            DropdownMenuItem(text = { Text(g.label) }, onClick = { sortMenu = false; vm.sortGroups(g) })
                        }
                    }
                }
            }
        }
        items(groups, key = { it.path }) { g -> FolderGroupRow(vm, g, cat) }
    }
}

@Composable
private fun FolderGroupRow(vm: BrowseViewModel, g: FolderGroup, cat: BrowseCategory?) {
    val ctx = LocalContext.current
    Row(
        Modifier.fillMaxWidth().glass(RoundedCornerShape(16.dp)).clickable { vm.openCategoryFolder(g.path) }.padding(10.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        // Mosaico de 4 miniaturas
        Column(Modifier.size(60.dp).clip(RoundedCornerShape(12.dp))) {
            for (r in 0..1) Row(Modifier.weight(1f)) {
                for (c in 0..1) {
                    val p = g.samples.getOrNull(r * 2 + c)
                    Box(Modifier.weight(1f).fillMaxSize().background(MaterialTheme.colorScheme.onSurface.copy(alpha = 0.06f))) {
                        if (p != null) FileThumb(p, false, modifier = Modifier.fillMaxSize())
                    }
                }
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(g.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                "${g.count} ${cat?.label?.lowercase().orEmpty()} · ${formatSize(ctx, g.size)}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                g.path.removePrefix(vm.root).trim('/').substringBeforeLast('/', "").replace("/", " › ").ifEmpty { "Almacenamiento interno" },
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1, overflow = TextOverflow.Ellipsis
            )
        }
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** Dentro de una carpeta de la categoría: ruta y acceso a la carpeta completa. */
@Composable
fun CategoryFolderBar(vm: BrowseViewModel, s: Screen.Cat) {
    val ctx = LocalContext.current
    val folder = s.folder ?: return
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp)) {
        Text(
            "${s.cat.label} › ${java.io.File(folder).name}",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary
        )
        Row(
            Modifier.fillMaxWidth().padding(top = 6.dp).glass(RoundedCornerShape(14.dp)).padding(start = 12.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text(
                "${vm.entries.size} ${s.cat.label.lowercase()} · ${formatSize(ctx, vm.entries.sumOf { it.size })}",
                style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f)
            )
            TextButton(onClick = { vm.openFolder(folder) }) {
                Icon(Icons.AutoMirrored.Filled.OpenInNew, null, Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Abrir carpeta completa")
            }
        }
    }
}
