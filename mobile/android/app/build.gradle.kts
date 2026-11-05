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

// The Python the phone runs is copied from the repo at build time, never edited here.
// M0 only needs the rukoji reader; M1 replaces this list with the packaging script.
val sharedPython = layout.buildDirectory.dir("shared-python")
val syncSharedPython by tasks.registering(Sync::class) {
    into(sharedPython)
    from(rootDir.resolve("../../importers")) {
        include("base.py", "rukoji.py")
        into("importers")
    }
    from(file("src/stub")) // importers/__init__.py without the PC-only sources
}
tasks.named("preBuild") { dependsOn(syncSharedPython) }
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }
    .configureEach { dependsOn(syncSharedPython) }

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
            srcDir(sharedPython.get().asFile.path)
        }
    }
}
