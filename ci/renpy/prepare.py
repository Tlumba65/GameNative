#!/usr/bin/env python3
"""
Builds the `renpyandroid` Gradle module that lets PocketPlay run PC builds of
Ren'Py games natively.

Inputs are the official Ren'Py SDK and its Android packaging kit (RAPT), both
downloaded by fetch.sh. Nothing produced here is committed; CI regenerates it.

    prepare.py <sdk_dir> <rapt_dir> <out_module_dir>
"""

import fnmatch
import gzip
import hashlib
import os
import shutil
import sys
import tarfile

ABIS = ["arm64-v8a"]

# Same rules as rapt/blocklist.txt.
BLOCK_SUFFIXES = ("~", ".bak", ".rpy", ".swp", ".pyo", ".pyx", ".pxd")


def blocked(rel):
    parts = rel.replace("\\", "/").split("/")
    if any(p.startswith(".") for p in parts):
        return True
    return rel.endswith(BLOCK_SUFFIXES)


def stage_private(sdk, stage):
    """main.py + renpy/ (engine, sourceless .pyc, no common) + lib/python3.x."""
    os.makedirs(stage)
    shutil.copy2(os.path.join(sdk, "renpy.py"), os.path.join(stage, "main.py"))

    src_renpy = os.path.join(sdk, "renpy")
    dst_renpy = os.path.join(stage, "renpy")
    n_pyc = n_py = 0

    for root, dirs, files in os.walk(src_renpy):
        rel_root = os.path.relpath(root, src_renpy)
        if rel_root == ".":
            dirs[:] = [d for d in dirs if d != "common"]
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        out_root = os.path.normpath(os.path.join(dst_renpy, rel_root))
        os.makedirs(out_root, exist_ok=True)
        cache = os.path.join(root, "__pycache__")

        for fn in files:
            src = os.path.join(root, fn)
            if fn.endswith(".py"):
                stem = fn[:-3]
                pyc = None
                if os.path.isdir(cache):
                    hits = fnmatch.filter(os.listdir(cache), stem + ".cpython-*.pyc")
                    hits = [h for h in hits if ".opt-" not in h]
                    if hits:
                        pyc = os.path.join(cache, sorted(hits)[-1])
                if pyc:
                    shutil.copy2(pyc, os.path.join(out_root, stem + ".pyc"))
                    n_pyc += 1
                else:
                    shutil.copy2(src, os.path.join(out_root, fn))
                    n_py += 1
            elif not blocked(fn):
                shutil.copy2(src, os.path.join(out_root, fn))

    libs = [d for d in os.listdir(os.path.join(sdk, "lib")) if d.startswith("python3")]
    if len(libs) != 1:
        raise SystemExit(f"expected exactly one lib/python3.x in the SDK, found {libs}")
    shutil.copytree(
        os.path.join(sdk, "lib", libs[0]),
        os.path.join(stage, "lib", libs[0]),
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    print(f"private: {n_pyc} engine modules as .pyc, {n_py} as .py, stdlib {libs[0]}")


def make_tar(stage, dest):
    added = 0
    with tarfile.open(dest, "w:gz", format=tarfile.GNU_FORMAT) as tf:
        for root, dirs, files in os.walk(stage):
            dirs.sort()
            for name in sorted(dirs) + sorted(files):
                full = os.path.join(root, name)
                rel = os.path.relpath(full, stage)
                if blocked(rel):
                    continue
                tf.add(full, rel, recursive=False)
                added += 1
    return added


def make_assets_tree(src, dst):
    """Copy src to dst, prefixing every path segment with 'x-' (as RAPT does)."""
    count = 0
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src)
        dirs[:] = sorted(d for d in dirs if not blocked(d))
        segs = [] if rel_root == "." else rel_root.split(os.sep)
        out_root = os.path.join(dst, *["x-" + s for s in segs])
        os.makedirs(out_root, exist_ok=True)
        for fn in sorted(files):
            if blocked(fn):
                continue
            old = os.path.join(root, fn)
            new = os.path.join(out_root, "x-" + fn)
            if fn.endswith(".gz"):
                # AAPT gunzips *.gz assets; double-gzip so it lands back as the original.
                with open(old, "rb") as r, gzip.open(new + ".gz", "wb") as w:
                    shutil.copyfileobj(r, w)
            else:
                shutil.copy2(old, new)
            count += 1
    return count


def patch(path, old, new, count=1):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    if s.count(old) != count:
        raise SystemExit(f"{path}: expected {count} occurrence(s) of {old!r}, found {s.count(old)}")
    with open(path, "w", encoding="utf-8") as f:
        f.write(s.replace(old, new))


BUILD_GRADLE = """\
plugins {
    id "com.android.library"
}

android {
    namespace = "org.renpy.android"
    compileSdk = 36

    defaultConfig {
        minSdk = 26
        consumerProguardFiles "consumer-rules.pro"
    }

    buildTypes {
        create("release-signed") { initWith(getByName("release")) }
        create("release-gold") { initWith(getByName("release")) }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    androidResources {
        // private.mp3 is a tarball the runtime reads as a stream; keep it stored, as RAPT does.
        noCompress += ["mp3"]
    }
}

dependencies {
    api "com.google.android.play:asset-delivery:2.3.0"
    implementation "com.google.android.play:age-signals:0.0.3"
    implementation "androidx.core:core:1.13.1"
    implementation "androidx.activity:activity:1.10.0"
}
"""

CONSUMER_RULES = """\
# The native runtime calls into these classes by name over JNI.
-keep class org.renpy.** { *; }
-keep class org.libsdl.** { *; }
-keep class org.jnius.** { *; }
-keep class org.kamranzafar.jtar.** { *; }
-dontwarn org.renpy.iap.**
-dontwarn org.slf4j.**
"""

MANIFEST = """\
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <uses-permission android:name="android.permission.WAKE_LOCK" />
    <uses-permission android:name="android.permission.VIBRATE" />

    <application>
        <!-- Own process: Python + SDL expect to own it, and exit by killing it. -->
        <activity
            android:name="org.renpy.android.PythonSDLActivity"
            android:process=":renpy"
            android:exported="false"
            android:alwaysRetainTaskState="true"
            android:configChanges="layoutDirection|locale|orientation|uiMode|screenLayout|screenSize|smallestScreenSize|keyboard|keyboardHidden|navigation"
            android:launchMode="singleTop"
            android:screenOrientation="sensorLandscape"
            android:theme="@android:style/Theme.NoTitleBar.Fullscreen"
            android:hardwareAccelerated="true" />

        <provider
            android:name="org.renpy.android.RenPyFileProvider"
            android:authorities="${applicationId}.renpyfileprovider"
            android:exported="false"
            android:grantUriPermissions="true">
            <meta-data
                android:name="android.support.FILE_PROVIDER_PATHS"
                android:resource="@xml/file_paths" />
        </provider>
    </application>
</manifest>
"""

CONSTANTS = """\
package org.renpy.android;

public class Constants {
    // No in-app purchasing.
    public static String store = "none";

    // No Play asset packs: games are loaded from a folder on storage.
    public static String assetPacks[ ] = { };
}
"""

KEEP_XML = """\
<?xml version="1.0" encoding="utf-8"?>
<resources xmlns:tools="http://schemas.android.com/tools"
    tools:keep="@string/private_version" />
"""


def main():
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    sdk, rapt, out = (os.path.abspath(a) for a in sys.argv[1:])
    proto = os.path.join(rapt, "prototype", "renpyandroid", "src", "main")

    if os.path.exists(out):
        shutil.rmtree(out)
    main_dir = os.path.join(out, "src", "main")
    os.makedirs(main_dir)

    # Java sources + resources straight from RAPT.
    shutil.copytree(os.path.join(proto, "java"), os.path.join(main_dir, "java"))
    shutil.copytree(os.path.join(proto, "res"), os.path.join(main_dir, "res"))
    with open(os.path.join(main_dir, "java", "org", "renpy", "android", "Constants.java"), "w") as f:
        f.write(CONSTANTS)

    # Native runtime.
    for abi in ABIS:
        d = os.path.join(main_dir, "jniLibs", abi)
        os.makedirs(d)
        shutil.copy2(os.path.join(proto, "jniLibs", abi, "librenpython.so"), d)

    # PocketPlay changes to the activity:
    #  - the game lives in the folder passed by the launcher, not in the app's external dir
    #  - the engine is unpacked into its own subfolder so the unpacker's cleanup of
    #    `lib/` and `renpy/` can never touch PocketPlay's other files
    act = os.path.join(main_dir, "java", "org", "renpy", "android", "PythonSDLActivity.java")
    patch(
        act,
        "        File externalStorage = getExternalFilesDir(null);\n",
        "        File externalStorage = getExternalFilesDir(null);\n"
        "        String pocketGameDir = getIntent() != null ? getIntent().getStringExtra(\"pocketplay_game_dir\") : null;\n"
        "        if (pocketGameDir != null && !pocketGameDir.isEmpty()) {\n"
        "            externalStorage = new File(pocketGameDir);\n"
        "        }\n"
        "        File pocketPrivate = new File(getFilesDir(), \"renpy_runtime\");\n"
        "        pocketPrivate.mkdirs();\n",
    )
    patch(act, '        unpackData("private", getFilesDir());\n', '        unpackData("private", pocketPrivate);\n')
    patch(
        act,
        '        nativeSetEnv("ANDROID_PRIVATE", getFilesDir().getAbsolutePath());\n',
        '        nativeSetEnv("ANDROID_PRIVATE", pocketPrivate.getAbsolutePath());\n',
    )
    patch(act, 'getPackageName() + ".fileprovider"', 'getPackageName() + ".renpyfileprovider"')

    # Engine: private tarball + common assets.
    assets = os.path.join(main_dir, "assets")
    os.makedirs(assets)
    stage = os.path.join(out, "_stage_private")
    stage_private(sdk, stage)
    private_mp3 = os.path.join(assets, "private.mp3")
    n = make_tar(stage, private_mp3)
    shutil.rmtree(stage)
    with open(private_mp3, "rb") as f:
        version = hashlib.md5(f.read()).hexdigest()

    n_common = make_assets_tree(
        os.path.join(sdk, "renpy", "common"),
        os.path.join(assets, "x-renpy", "x-common"),
    )
    print(f"private.mp3: {n} entries, {os.path.getsize(private_mp3) // 1024} KiB, version {version}")
    print(f"assets x-renpy/x-common: {n_common} files")

    values = os.path.join(main_dir, "res", "values")
    os.makedirs(values, exist_ok=True)
    with open(os.path.join(values, "renpy_runtime.xml"), "w") as f:
        f.write(f'<resources>\n    <string name="private_version">{version}</string>\n</resources>\n')
    raw = os.path.join(main_dir, "res", "raw")
    os.makedirs(raw, exist_ok=True)
    with open(os.path.join(raw, "renpy_keep.xml"), "w") as f:
        f.write(KEEP_XML)

    with open(os.path.join(main_dir, "AndroidManifest.xml"), "w") as f:
        f.write(MANIFEST)
    with open(os.path.join(out, "build.gradle"), "w") as f:
        f.write(BUILD_GRADLE)
    with open(os.path.join(out, "consumer-rules.pro"), "w") as f:
        f.write(CONSUMER_RULES)
    print("module written to", out)


if __name__ == "__main__":
    main()
