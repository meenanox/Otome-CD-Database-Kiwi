plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "com.otome.lite"
    compileSdk = 37

    defaultConfig {
        applicationId = "com.otome.lite"
        minSdk = 26
        targetSdk = 37
        versionCode = 1
        versionName = "0.0.1-m0"
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }
}

// The Python the phone runs is copied from the repo at build time, never edited here:
// mobile/shared_python.txt lists it, mobile/build_shared_python.py copies it.
val repo = rootDir.resolve("../..")
val shared = layout.buildDirectory.dir("shared")
val sharedOut = shared.get().asFile
val buildSharedPython by tasks.registering(Exec::class) {
    inputs.files(repo.resolve("mobile/shared_python.txt"), repo.resolve("mobile/build_shared_python.py"))
    inputs.dir(file("src/stub"))
    inputs.dir(repo.resolve("core"))
    inputs.dir(repo.resolve("importers"))
    inputs.file(repo.resolve("JSONS/dlsite_genres.json"))
    outputs.dir(shared)
    commandLine("py", "-3.12", repo.resolve("mobile/build_shared_python.py").path, sharedOut.path)
}
tasks.named("preBuild") { dependsOn(buildSharedPython) }
tasks.matching { it.name.startsWith("merge") && (it.name.endsWith("PythonSources") || it.name.endsWith("Assets")) }
    .configureEach { dependsOn(buildSharedPython) }
android.sourceSets.getByName("main").assets.srcDir(sharedOut.resolve("assets"))
// The screens: mobile/web (index.html, app.css, app.js) at the asset root.
android.sourceSets.getByName("main").assets.srcDir(repo.resolve("mobile/web"))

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
