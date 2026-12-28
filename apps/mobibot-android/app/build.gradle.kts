import java.io.InputStream
import javax.xml.XMLConstants
import javax.xml.parsers.DocumentBuilderFactory
import org.gradle.api.artifacts.ResolvedArtifact
import org.gradle.api.artifacts.component.ModuleComponentIdentifier
import org.w3c.dom.Element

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

// Release signing is opt-in for ordinary CI builds, but a release build can
// require it explicitly. Partial credentials always fail closed.
val releaseSigningPath = providers.environmentVariable("MOBIBOT_ANDROID_KEYSTORE_PATH").orNull
val releaseStorePassword = providers.environmentVariable("MOBIBOT_ANDROID_KEYSTORE_PASSWORD").orNull
val releaseKeyAlias = providers.environmentVariable("MOBIBOT_ANDROID_KEY_ALIAS").orNull
val releaseKeyPassword = providers.environmentVariable("MOBIBOT_ANDROID_KEY_PASSWORD").orNull
val releaseSigningValues = listOf(
    releaseSigningPath, releaseStorePassword, releaseKeyAlias, releaseKeyPassword,
)
val releaseSigningProvided = releaseSigningValues.any { !it.isNullOrBlank() }
val releaseSigningComplete = releaseSigningValues.all { !it.isNullOrBlank() }
val requireReleaseSigningRaw = providers.gradleProperty("mobibotRequireReleaseSigning").orNull ?: "false"
require(requireReleaseSigningRaw == "true" || requireReleaseSigningRaw == "false") {
    "mobibotRequireReleaseSigning 只能是 true 或 false"
}
val requireReleaseSigning = requireReleaseSigningRaw == "true"
require(!releaseSigningProvided || releaseSigningComplete) {
    "Android 正式版签名配置不完整，必须同时提供 keystore 路径、store password、key alias 和 key password"
}
require(!requireReleaseSigning || releaseSigningComplete) {
    "已要求 Android 正式版签名，但缺少完整签名凭据"
}
val releaseKeystore = releaseSigningPath?.let(::file)
if (releaseSigningComplete) {
    require(releaseKeystore != null && releaseKeystore.isFile && !releaseKeystore.isDirectory) {
        "Android 正式版 keystore 必须是存在的普通文件"
    }
}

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

    signingConfigs {
        if (releaseSigningComplete) {
            create("mobibotRelease") {
                storeFile = requireNotNull(releaseKeystore)
                storePassword = requireNotNull(releaseStorePassword)
                keyAlias = requireNotNull(releaseKeyAlias)
                keyPassword = requireNotNull(releaseKeyPassword)
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            if (releaseSigningComplete) {
                signingConfig = signingConfigs.getByName("mobibotRelease")
            }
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

tasks.register("verifyMobibotReleaseSigningConfiguration") {
    doLast {
        check(!requireReleaseSigning || releaseSigningComplete) {
            "Android 正式版签名配置未满足要求"
        }
        println("MOBIBOT_ANDROID_RELEASE_SIGNING=${if (releaseSigningComplete) "configured" else "not-configured"}")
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


// A single Gradle configuration resolves one version per module. Preserve all
// exact requested versions by separating each conflicting module across batches.
fun exactPomBatches(requests: Collection<String>): List<List<String>> {
    val grouped = requests.toSortedSet().groupBy { it.substringBeforeLast(":") }
    val width = grouped.values.maxOfOrNull { it.size } ?: 0
    return (0 until width).map { index ->
        grouped.values.mapNotNull { versions -> versions.getOrNull(index) }
    }
}

fun readPomParentCoordinates(stream: InputStream): List<String>? {
    val factory = DocumentBuilderFactory.newInstance().apply {
        isNamespaceAware = true
        isXIncludeAware = false
        setExpandEntityReferences(false)
        setFeature("http://apache.org/xml/features/disallow-doctype-decl", true)
        setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "")
        setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "")
    }
    val root = factory.newDocumentBuilder().parse(stream).documentElement
    fun directChild(element: Element, name: String): Element? {
        val nodes = element.childNodes
        for (index in 0 until nodes.length) {
            val node = nodes.item(index)
            if (node is Element && (node.localName ?: node.nodeName) == name) return node
        }
        return null
    }
    val parent = directChild(root, "parent") ?: return null
    return listOf("groupId", "artifactId", "version").map { name ->
        directChild(parent, name)?.textContent?.trim() ?: return null
    }
}

tasks.register("verifyLicenseAuditResolutionPlanning") {
    doLast {
        val requests = listOf("g:a:1", "g:a:2", "g:b:1", "h:a:2", "h:a:3")
        val batches = exactPomBatches(requests)
        check(batches.flatten().sorted() == requests.sorted())
        check(batches.all { batch -> batch.map { it.substringBeforeLast(":") }.distinct().size == batch.size })
        check(batches.size == 2)
        val fixture = """
            <project xmlns="http://maven.apache.org/POM/4.0.0">
              <properties><parent><groupId>wrong</groupId><artifactId>x</artifactId><version>1</version></parent></properties>
              <parent><version>2</version><artifactId>parent-artifact</artifactId><groupId>actual.group</groupId></parent>
            </project>
        """.trimIndent()
        check(readPomParentCoordinates(fixture.byteInputStream()) == listOf("actual.group", "parent-artifact", "2"))
        val nestedOnly = "<project><properties><parent><groupId>wrong</groupId></parent></properties></project>"
        check(readPomParentCoordinates(nestedOnly.byteInputStream()) == null)
        val doctype = "<!DOCTYPE project [<!ENTITY local 'fixture'>]><project>&local;</project>"
        check(runCatching { readPomParentCoordinates(doctype.byteInputStream()) }.isFailure)
    }
}

tasks.register("resolveLicenseAuditPoms") {
    doLast {
        // The Python report parser exports its resolved coordinates first.
        // Do not independently reinterpret Gradle substitutions or failed rows.
        val coordinateFile = rootProject.file("../../artifacts/android-license-coordinates.txt")
        require(coordinateFile.isFile) {
            "缺少许可证预取坐标；请先通过 android_license_report.py 导出"
        }
        val coordinatePart = Regex("[A-Za-z0-9_.+-]+")
        val coordinates = coordinateFile.readLines(Charsets.UTF_8)
            .map { it.trim() }
            .filter { it.isNotEmpty() }
            .toSortedSet()
        require(coordinates.isNotEmpty() && coordinates.all { coordinate ->
            val parts = coordinate.split(":")
            parts.size == 3 && parts.all { part ->
                part != "." && part != ".." && coordinatePart.matches(part)
            }
        }) { "许可证预取坐标为空或格式无效" }
        val outputRoot = layout.buildDirectory.dir("reports/license-poms").get().asFile
        val unresolvedCoordinates = mutableListOf<String>()

        fun resolveExactPoms(requests: Set<String>): List<ResolvedArtifact> {
            val accepted = linkedMapOf<String, ResolvedArtifact>()
            exactPomBatches(requests).forEach { batch ->
                val configuration = configurations.detachedConfiguration(
                    *batch.map { coordinate -> dependencies.create("$coordinate@pom") }.toTypedArray()
                )
                configuration.isTransitive = false
                val resolved = configuration.resolvedConfiguration.lenientConfiguration
                unresolvedCoordinates += resolved.unresolvedModuleDependencies.map {
                    it.selector.toString() + ": " + it.problem.message
                }
                resolved.artifacts.forEach { artifact ->
                    val id = artifact.moduleVersion.id
                    val coordinate = "${id.group}:${id.name}:${id.version}"
                    if (coordinate in batch && artifact.file.extension.equals("pom", ignoreCase = true)) {
                        accepted[coordinate] = artifact
                    } else {
                        unresolvedCoordinates += "$coordinate: 返回了非请求坐标或非 POM 文件"
                    }
                }
            }
            (requests - accepted.keys).forEach { coordinate ->
                unresolvedCoordinates += "$coordinate: 未返回该精确版本的 POM"
            }
            return accepted.values.toList()
        }

        val resolvedCoordinates = coordinates.toMutableSet()

        fun copyPomAndFindParent(file: File, group: String, artifact: String, version: String): String? {
            if (!file.isFile || !file.extension.equals("pom", ignoreCase = true)) return null
            val relative = group + "/" + artifact + "/" + version +
                "/" + artifact + "-" + version + ".pom"
            val destination = File(outputRoot, relative)
            destination.parentFile.mkdirs()
            file.copyTo(destination, overwrite = true)
            val parent = try {
                file.inputStream().use { stream -> readPomParentCoordinates(stream) }
            } catch (error: Exception) {
                unresolvedCoordinates += "$group:$artifact:$version: 无法安全解析父 POM XML (" +
                    error.javaClass.simpleName + ")"
                null
            } ?: return null
            if (parent.any { part -> part == "." || part == ".." || !coordinatePart.matches(part) }) {
                unresolvedCoordinates += "$group:$artifact:$version: 父 POM 坐标不是精确版本"
                return null
            }
            return parent.joinToString(":")
        }

        var copied = 0
        var pendingParents = sortedSetOf<String>()
        resolveExactPoms(coordinates).forEach { artifact ->
            val id = artifact.moduleVersion.id
            val parent = copyPomAndFindParent(
                artifact.file, id.group, id.name, id.version
            )
            copied += if (artifact.file.extension.equals("pom", ignoreCase = true)) 1 else 0
            if (parent != null && parent !in resolvedCoordinates) pendingParents += parent
        }

        for (depth in 0 until 3) {
            if (pendingParents.isEmpty()) break
            val currentParents = pendingParents.toSet()
            val nextParents = sortedSetOf<String>()
            resolveExactPoms(currentParents).forEach { artifact ->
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

        pendingParents.forEach { coordinate ->
            unresolvedCoordinates += "$coordinate: 父 POM 深度预算耗尽，需人工核对"
        }
        val unresolvedFile = File(outputRoot.parentFile, "license-poms-unresolved.txt")
        unresolvedFile.writeText(unresolvedCoordinates.distinct().joinToString("\n") + "\n", Charsets.UTF_8)
        println("许可证审计 POM：请求 " + coordinates.size +
            " 个直接坐标，获取 " + copied + " 个依赖/父 POM，未解析 " +
            unresolvedCoordinates.size + " 项。")
    }
}
