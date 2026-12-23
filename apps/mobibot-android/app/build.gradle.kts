import org.gradle.api.artifacts.component.ModuleComponentIdentifier

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.mobibot.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.mobibot.android"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    flavorDimensions += "abi"
    productFlavors {
        create("production") {
            dimension = "abi"
            ndk {
                abiFilters += setOf("arm64-v8a")
            }
        }
        create("development") {
            dimension = "abi"
            ndk {
                abiFilters += setOf("arm64-v8a", "x86_64")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
    }
}

dependencies {
    implementation("com.google.mlkit:text-recognition-chinese:16.0.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517")
}

chaquopy {
    defaultConfig {
        version = "3.13"
    }
    sourceSets {
        getByName("main") {
            srcDir(rootProject.projectDir.resolve("../../packages/mobibot-sdk/src"))
        }
    }
}


tasks.register("writeProductionRuntimeCoordinates") {
    val reportFile = layout.buildDirectory.file("reports/production-runtime-coordinates.txt")
    doLast {
        val runtimeConfiguration = configurations.getByName("productionReleaseRuntimeClasspath")
        val coordinates = runtimeConfiguration.incoming.artifacts.artifacts
            .mapNotNull { artifact ->
                val component = artifact.id.componentIdentifier as? ModuleComponentIdentifier
                component?.let { "${it.group}:${it.module}:${it.version}" }
            }
            .distinct()
            .sorted()
        val output = reportFile.get().asFile
        output.parentFile.mkdirs()
        output.writeText(coordinates.joinToString("\\n") + "\\n", Charsets.UTF_8)
    }
}
