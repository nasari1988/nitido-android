package com.limpio.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import androidx.fragment.app.FragmentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.CleaningServices
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Handyman
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import coil3.ImageLoader
import coil3.compose.setSingletonImageLoaderFactory
import coil3.request.crossfade
import coil3.video.VideoFrameDecoder
import coil3.gif.AnimatedImageDecoder
import coil3.gif.GifDecoder
import androidx.compose.runtime.LaunchedEffect

class MainActivity : FragmentActivity() {

    private val cleaner: MainViewModel by viewModels()
    private val organizer: OrganizerViewModel by viewModels()
    private val browse: BrowseViewModel by viewModels()
    private val dups: DupViewModel by viewModels()
    private val selfTest: SelfTestViewModel by viewModels()
    private val music: MusicViewModel by viewModels()
    private val space: SpaceViewModel by viewModels()
    private val apps: AppsViewModel by viewModels()
    private var hasPermission by mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) Vault.clearTemps(this)
        Appearance.load(this)
        setContent {
            setSingletonImageLoaderFactory { ctx ->
                ImageLoader.Builder(ctx)
                    .components {
                        add(VideoFrameDecoder.Factory())
                        if (Build.VERSION.SDK_INT >= 28) add(AnimatedImageDecoder.Factory()) else add(GifDecoder.Factory())
                    }
                    .crossfade(true)
                    .build()
            }
            ArchivosTheme {
                Box(Modifier.fillMaxSize()) {
                    GlassBackground()
                    if (hasPermission) ArchivosApp(browse, cleaner, dups, organizer, selfTest, music, space, apps)
                    else PermissionScreen()
                }
            }
        }
    }

    override fun onStop() {
        super.onStop()
        // La carpeta segura se bloquea al salir de la app.
        if (!isChangingConfigurations) {
            browse.closeVaultViewer()
            Vault.lock(this)
        }
    }

    override fun onResume() {
        super.onResume()
        apps.refreshIfLoaded()
        hasPermission = checkPermission()
        cleaner.refreshStorage()
        if (!hasPermission) return
        // Al volver a la app los archivos pudieron cambiar desde otra app: actualizar.
        if (cleaner.result != null && cleaner.onHome &&
            System.currentTimeMillis() - cleaner.scannedAt > 20_000
        ) cleaner.scan()
        if (organizer.groups != null && organizer.open == null) organizer.scan()
        if (browse.viewer == null) browse.load()
        dups.pruneMissing()
    }

    private fun checkPermission(): Boolean =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            Environment.isExternalStorageManager()
        } else {
            ContextCompat.checkSelfPermission(this, Manifest.permission.WRITE_EXTERNAL_STORAGE) ==
                PackageManager.PERMISSION_GRANTED
        }

    @Composable
    private fun PermissionScreen() {
        val launcher = rememberLauncherForActivityResult(
            ActivityResultContracts.RequestMultiplePermissions()
        ) { hasPermission = checkPermission() }
        val request = {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                try {
                    startActivity(
                        Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION)
                            .setData(Uri.parse("package:$packageName"))
                    )
                } catch (e: Exception) {
                    startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
                }
            } else {
                launcher.launch(
                    arrayOf(
                        Manifest.permission.READ_EXTERNAL_STORAGE,
                        Manifest.permission.WRITE_EXTERNAL_STORAGE
                    )
                )
            }
        }
        Scaffold { pad ->
            Column(
                Modifier.fillMaxSize().padding(pad).padding(28.dp).glass().padding(24.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                Icon(
                    Icons.Filled.Folder, null,
                    Modifier.size(72.dp), tint = MaterialTheme.colorScheme.primary
                )
                Spacer(Modifier.height(20.dp))
                Text("Archivos", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                Spacer(Modifier.height(12.dp))
                Text(
                    "Para explorar, limpiar y organizar tus archivos, Archivos necesita acceso a " +
                        "todos los archivos. Todo se procesa en tu teléfono.",
                    style = MaterialTheme.typography.bodyLarge
                )
                Spacer(Modifier.height(24.dp))
                Button(onClick = { request() }, modifier = Modifier.fillMaxWidth()) {
                    Text("Dar permiso")
                }
            }
        }
    }
}

@Composable
fun ArchivosApp(
    browse: BrowseViewModel,
    cleaner: MainViewModel,
    dups: DupViewModel,
    organizer: OrganizerViewModel,
    selfTest: SelfTestViewModel,
    music: MusicViewModel,
    space: SpaceViewModel,
    apps: AppsViewModel,
) {
    val ctx = LocalContext.current
    LaunchedEffect(Unit) {
        PlayPrefs.load(ctx); Playlists.load(ctx); Music.connect(ctx)
        // Los originales guardados más de 7 días se borran solos.
        kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { ConvertBackup.load(ctx); ConvertBackup.purge(ctx) }
    }
    // Con la carpeta segura abierta: sin capturas ni vista previa en Recientes. Al cerrarse, se cierra el visor.
    LaunchedEffect(Vault.unlocked) {
        val window = ctx.findActivity()?.window
        if (Vault.unlocked) window?.addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
        else {
            browse.closeVaultViewer()
            window?.clearFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE)
        }
    }
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var tool by rememberSaveable { mutableStateOf<String?>(null) }
    val nav = listOf(
        NavItem(Icons.Filled.Folder, "Explorar"),
        NavItem(Icons.Filled.CleaningServices, "Limpiar"),
        NavItem(Icons.Filled.Handyman, "Herramientas"),
    )
    Box(Modifier.fillMaxSize()) {
        Scaffold(
            containerColor = Color.Transparent,
            contentWindowInsets = WindowInsets(0, 0, 0, 0),
            bottomBar = {
                Column {
                MiniPlayer()
                GlassNavBar(nav, tab) { i ->
                    when {
                        i == tab && i == 0 -> browse.goHome()
                        i == tab && i == 2 -> tool = null
                        else -> tab = i
                    }
                }
                }
            }
        ) { pad ->
            Box(Modifier.fillMaxSize().padding(bottom = pad.calculateBottomPadding())) {
                when (tab) {
                    0 -> BrowseTab(
                        browse,
                        music,
                        onMoveToVault = { paths ->
                            Vault.pendingImport = paths
                            tool = "safe"
                            tab = 2
                        },
                        cleanable = cleaner.result?.let { cleaner.quickCleanItems().sumOf { it.size } },
                        onClean = { tab = 1 },
                    )
                    1 -> CleanerTab(cleaner)
                    else -> ToolsTab(
                        tool = tool,
                        onTool = { tool = it },
                        dups = dups,
                        organizer = organizer,
                        selfTest = selfTest,
                        space = space,
                        apps = apps,
                        browse = browse,
                        onLargeFiles = {
                            cleaner.openWhenReady(Category.LARGE)
                            tab = 1
                        },
                        onExplore = { folder ->
                            tab = 0
                            if (folder != null) browse.openFolder(folder)
                        },
                    )
                }
            }
        }
        // Pantallas completas encima de todo (incluida la barra inferior).
        if (browse.viewer != null) MediaViewer(browse)
        if (Music.showNowPlaying) NowPlayingScreen()
        if (BatchJob.visible && Playback.video == null) BatchScreen(onBackups = { tab = 2; tool = "backup" })
        if (ConvertJob.target != null && Playback.video == null) ConvertScreen(
            onPlay = { Playback.playVideo(listOf(it), 0) },
            onBackups = { tab = 2; tool = "backup" }
        )
        Playback.video?.let { req -> androidx.compose.runtime.key(req) {
            if (req.native) NativePlayerScreen(req, onClose = { Playback.video = null })
            else VideoPlayerScreen(req, onClose = { Playback.video = null })
        } }
        DetailsDialog(browse)
    }
}
