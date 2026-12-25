import org.gradle.api.artifacts.component.ModuleComponentIdentifier

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

// Keep normal prototype builds unchanged. A distinct, explicitly supplied pair
// enables same-signing-identity upgrade fixtures without editing source or tags.
val requestedVersionCode = providers.gradleProperty("mobibotVersionCode").orNull
val requestedVersionName = providers.gradleProperty("mobibotVersionName").orNull
require((requestedVersionCode == null) == (requestedVersionName == null)) {
    "mobibotVersionCode 与 mobibotVersionName 必须成对提供"
}
val distributionVersionCode = requestedVersionCode?.let { raw ->
    val value = raw.toLongOrNull()
    require(raw.matches(Regex("[1-9][0-9]{0,9}")) && value != null && value in 1L..2_100_000_000L) {
        "mobibotVersionCode 必须是 1 到 2100000000 的正整数"
    }
    value.toInt()
} ?: 1
val distributionVersionName = requestedVersionName?.also { raw ->
    require(raw.matches(Regex("[A-Za-z0-9][A-Za-z0-9._+-]{0,63}"))) {
        "mobibotVersionName 必须是 1 到 64 个安全版本字符"
    }
} ?: "0.1.0"

android {
    namespace = "com.mobibot.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.mobibot.android"
        minSdk = 24
        targetSdk = 35
        versionCode = distributionVersionCode
        versionName = distributionVersionName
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


tasks.register("printMobibotDistributionVersion") {
    doLast {
        println("MOBIBOT_ANDROID_DISTRIBUTION=${distributionVersionCode}:${distributionVersionName}")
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
        val unresolvedCoordinates = mutableListOf<String>()
        unresolvedCoordinates += resolved.unresolvedModuleDependencies.map {
            it.selector.toString() + ": " + it.problem.message
        }
        val parentPattern = Regex(
            """<parent[^>]*>.*?<groupId>\s*([^<]+)\s*</groupId>.*?<artifactId>\s*([^<]+)\s*</artifactId>.*?<version>\s*([^<]+)\s*</version>""",
            RegexOption.DOT_MATCHES_ALL
        )
        val resolvedCoordinates = coordinates.toMutableSet()

        fun copyPomAndFindParent(file: File, group: String, artifact: String, version: String): String? {
            if (!file.isFile || !file.extension.equals("pom", ignoreCase = true)) return null
            val relative = group + "/" + artifact + "/" + version +
                "/" + artifact + "-" + version + ".pom"
            val destination = File(outputRoot, relative)
            destination.parentFile.mkdirs()
            file.copyTo(destination, overwrite = true)
            val match = parentPattern.find(file.readText(Charsets.UTF_8)) ?: return null
            val parentGroup = match.groupValues[1].trim()
            val parentArtifact = match.groupValues[2].trim()
            val parentVersion = match.groupValues[3].trim()
            if (
                parentGroup.isBlank() || parentArtifact.isBlank() || parentVersion.isBlank() ||
                "$" in parentGroup || "$" in parentArtifact || "$" in parentVersion
            ) return null
            return "$parentGroup:$parentArtifact:$parentVersion"
        }

        var copied = 0
        var pendingParents = sortedSetOf<String>()
        resolved.artifacts.forEach { artifact ->
            val id = artifact.moduleVersion.id
            val parent = copyPomAndFindParent(
                artifact.file, id.group, id.name, id.version
            )
            copied += if (artifact.file.extension.equals("pom", ignoreCase = true)) 1 else 0
            if (parent != null && parent !in resolvedCoordinates) pendingParents += parent
        }

        for (depth in 0 until 3) {
            if (pendingParents.isEmpty()) break
            val parentConfiguration = configurations.create("licenseAuditParentPomArtifacts$depth") {
                isCanBeConsumed = false
                isCanBeResolved = true
            }
            val currentParents = pendingParents.toSet()
            currentParents.forEach { coordinate ->
                dependencies.add(parentConfiguration.name, "$coordinate@pom")
            }
            val parentResolved = parentConfiguration.resolvedConfiguration.lenientConfiguration
            unresolvedCoordinates += parentResolved.unresolvedModuleDependencies.map {
                it.selector.toString() + ": " + it.problem.message
            }
            val nextParents = sortedSetOf<String>()
            parentResolved.artifacts.forEach { artifact ->
                val id = artifact.moduleVersion.id
                val parent = copyPomAndFindParent(
                    artifact.file, id.group, id.name, id.version
                )
                if (artifact.file.extension.equals("pom", ignoreCase = true)) copied += 1
                if (parent != null && parent !in resolvedCoordinates) {
                    nextParents += parent
                }
            }
            resolvedCoordinates += currentParents
            pendingParents = nextParents.filterTo(sortedSetOf()) {
                it !in resolvedCoordinates
            }
        }

        val unresolvedFile = File(outputRoot.parentFile, "license-poms-unresolved.txt")
        unresolvedFile.writeText(unresolvedCoordinates.distinct().joinToString("\n") + "\n", Charsets.UTF_8)
        println("许可证审计 POM：请求 " + coordinates.size +
            " 个直接坐标，获取 " + copied + " 个依赖/父 POM，未解析 " +
            unresolvedCoordinates.size + " 项。")
    }
}
