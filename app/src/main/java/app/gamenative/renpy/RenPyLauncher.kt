package app.gamenative.renpy

import android.app.Activity
import android.content.Context
import android.content.Intent
import app.gamenative.utils.CustomGameScanner
import java.io.File
import timber.log.Timber

/**
 * Routes Ren'Py games to the bundled Ren'Py player (the `renpyandroid` module) instead of Wine.
 *
 * The player is referenced by class name only, so the app still builds when the module has not
 * been generated; in that case Ren'Py games simply fall through to the normal launch path.
 */
object RenPyLauncher {
    private const val TAG = "RenPyLauncher"
    private const val PLAYER_ACTIVITY = "org.renpy.android.PythonSDLActivity"
    private const val EXTRA_GAME_DIR = "pocketplay_game_dir"
    private val SCRIPT_EXTENSIONS = listOf(".rpa", ".rpyc", ".rpy")

    /** A PC build of a Ren'Py game: a `game/` folder holding scripts or archives. */
    fun isRenPyGame(folder: File): Boolean {
        val gameDir = File(folder, "game")
        if (!gameDir.isDirectory) return false
        if (File(folder, "renpy").isDirectory) return true
        val names = gameDir.list() ?: return false
        return names.any { name -> SCRIPT_EXTENSIONS.any { name.endsWith(it, ignoreCase = true) } }
    }

    fun isPlayerBundled(): Boolean = try {
        Class.forName(PLAYER_ACTIVITY, false, RenPyLauncher::class.java.classLoader)
        true
    } catch (e: ClassNotFoundException) {
        false
    }

    /** Starts the player and returns true when [appId] is a custom game built on Ren'Py. */
    fun tryLaunch(context: Context, appId: String): Boolean {
        val folderPath = CustomGameScanner.getFolderPathFromAppId(appId) ?: return false
        val folder = File(folderPath)
        if (!isRenPyGame(folder)) return false
        if (!isPlayerBundled()) {
            Timber.tag(TAG).w("Ren'Py game at %s but the player is not bundled in this build", folderPath)
            return false
        }
        return try {
            val intent = Intent().setClassName(context, PLAYER_ACTIVITY).putExtra(EXTRA_GAME_DIR, folder.absolutePath)
            if (context !is Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
            Timber.tag(TAG).i("Launched Ren'Py player for %s", folderPath)
            true
        } catch (e: Exception) {
            Timber.tag(TAG).e(e, "Could not start the Ren'Py player for %s", folderPath)
            false
        }
    }
}
