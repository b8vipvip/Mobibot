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
        output.writeText(coordinates.joinToString("\n") + "\n", Charsets.UTF_8)
    }
}


val licenseAuditPomArtifacts = configurations.create("licenseAuditPomArtifacts") {
    isCanBeConsumed = false
    isCanBeResolved = true
}

tasks.register("resolveLicenseAuditPoms") {
    doLast {
        val runtimeCoordinates = layout.buildDirectory
            .file("reports/production-runtime-coordinates.txt").get().asFile
        val buildEnvironment = rootProject.file("../../artifacts/android-build-environment.txt")
        val coordinates = sortedSetOf<String>()
        val coordinatePattern = Regex(
            """([A-Za-z0-9_.-]+):([A-Za-z0-9_.-]+):([A-Za-z0-9_.+-]+)(?:\s+->\s+([A-Za-z0-9_.+-]+))?"""
        )

        fun collect(content: String) {
            coordinatePattern.findAll(content).forEach { match ->
                val group = match.groupValues[1]
                val artifact = match.groupValues[2]
                val version = match.groupValues[4].ifBlank { match.groupValues[3] }
                if (version !in setOf("unspecified", "latest.integration")) {
                    coordinates += "$group:$artifact:$version"
                }
            }
        }

        if (runtimeCoordinates.isFile) {
            collect(runtimeCoordinates.readText(Charsets.UTF_8))
        }
        if (buildEnvironment.isFile) {
            collect(buildEnvironment.readText(Charsets.UTF_8))
        }
        coordinates.forEach { coordinate ->
            dependencies.add(licenseAuditPomArtifacts.name, "$coordinate@pom")
        }

        val resolved = licenseAuditPomArtifacts.resolvedConfiguration.lenientConfiguration
        val outputRoot = layout.buildDirectory.dir("reports/license-poms").get().asFile
        var copied = 0
        resolved.artifacts.forEach { artifact ->
            val id = artifact.moduleVersion.id
            if (artifact.file.isFile && artifact.file.extension.equals("pom", ignoreCase = true)) {
                val relative = id.group + "/" + id.name + "/" + id.version +
                    "/" + id.name + "-" + id.version + ".pom"
                val destination = File(outputRoot, relative)
                destination.parentFile.mkdirs()
                artifact.file.copyTo(destination, overwrite = true)
                copied += 1
            }
        }
        val unresolvedFile = File(outputRoot.parentFile, "license-poms-unresolved.txt")
        unresolvedFile.writeText(
            resolved.unresolvedModuleDependencies.joinToString("\n") {
                it.selector.toString() + ": " + it.problem.message
            } + "\n",
            Charsets.UTF_8
        )
        println("许可证审计 POM：请求 " + coordinates.size + " 个坐标，获取 " +
            copied + " 个 POM，未解析 " +
            resolved.unresolvedModuleDependencies.size + " 个。")
    }
}
