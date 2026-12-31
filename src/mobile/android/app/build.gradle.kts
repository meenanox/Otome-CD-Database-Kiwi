import java.util.Properties

plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

// One version for the app: mobile/version.txt ("0.1.0" -> versionCode 100).
val appVersion = rootDir.resolve("../version.txt").readText().trim()
val appVersionCode = appVersion.split(".").map { it.toInt() }.let { (a, b, c) -> a * 10000 + b * 100 + c }

// The release signing key lives outside the repo (never committed): by default
// ~/.otome-lite/keystore.properties, or wherever OTOME_KEYSTORE points. Without it,
// release builds come out unsigned and debug builds are unaffected.
val keyProps = Properties().apply {
    val f = file(System.getenv("OTOME_KEYSTORE") ?: "${System.getProperty("user.home")}/.otome-lite/keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.otome.lite"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.otome.lite"
        minSdk = 26
        targetSdk = 37
        versionCode = appVersionCode
        versionName = appVersion
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        if (!keyProps.isEmpty) {
            create("release") {
                storeFile = file(keyProps.getProperty("storeFile"))
                storePassword = keyProps.getProperty("storePassword")
                keyAlias = keyProps.getProperty("keyAlias")
                keyPassword = keyProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        getByName("release") {
            isMinifyEnabled = false          // the Python side is loaded by name; nothing to shrink safely
            if (!keyProps.isEmpty) signingConfig = signingConfigs.getByName("release")
        }
    }
}

// The Python the phone runs is copied from the repo at build time, never edited here:
// shared_python.txt lists it, src/mobile/build_shared_python.py copies it.
val repo = rootDir.resolve("../../..")
val shared = layout.buildDirectory.dir("shared")
val sharedOut = shared.get().asFile
val buildSharedPython by tasks.registering(Exec::class) {
    inputs.files(repo.resolve("src/mobile/shared_python.txt"), repo.resolve("src/mobile/build_shared_python.py"))
    inputs.dir(file("src/stub"))
    inputs.dir(repo.resolve("src/core"))
    inputs.dir(repo.resolve("src/importers"))
    inputs.file(repo.resolve("data/JSONS/dlsite_genres.json"))
    outputs.dir(shared)
    commandLine("py", "-3.12", repo.resolve("src/mobile/build_shared_python.py").path, sharedOut.path)
}
tasks.named("preBuild") { dependsOn(buildSharedPython) }
tasks.matching { it.name.startsWith("merge") && (it.name.endsWith("PythonSources") || it.name.endsWith("Assets")) }
    .configureEach { dependsOn(buildSharedPython) }
android.sourceSets.getByName("main").assets.srcDir(sharedOut.resolve("assets"))
// The screens: src/mobile/web (index.html, app.css, app.js) at the asset root.
android.sourceSets.getByName("main").assets.srcDir(repo.resolve("src/mobile/web"))

chaquopy {
    defaultConfig {
        version = "3.12"
        buildPython("py", "-3.12")
        pip {
            install("requests")
            install("beautifulsoup4")
        }
    }
    sourceSets {
        getByName("main") {
            srcDir(sharedOut.resolve("python").path)
        }
    }
}
