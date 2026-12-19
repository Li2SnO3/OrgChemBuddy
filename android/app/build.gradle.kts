import java.io.File
import java.util.Base64

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// 签名：从环境变量读取（GitHub Actions 里由 Secrets 注入）
// KEYSTORE_BASE64  = jks 文件的 base64
// KEYSTORE_PASSWORD / KEY_ALIAS / KEY_PASSWORD
// 注意：脚本里不能写 java.util.Base64 —— Kotlin DSL 中 `java` 会被解析成 Project 的
// JavaPluginExtension 扩展，把 java 包名遮住，报 "Unresolved reference: util"。必须在顶部 import。
fun envOr(name: String): String? = System.getenv(name)

fun decodeKeystore(): File? {
    val b64 = envOr("KEYSTORE_BASE64") ?: return null
    val bytes = Base64.getDecoder().decode(b64.trim())
    val dir = project.layout.buildDirectory.get().asFile
    val f = File(dir, "orgchembuddy-release.jks")
    f.parentFile?.mkdirs()
    f.writeBytes(bytes)
    return f
}

android {
    namespace = "io.github.li2sno3.orgchembuddy"
    compileSdk = 34

    defaultConfig {
        applicationId = "io.github.li2sno3.orgchembuddy"
        minSdk = 24
        targetSdk = 34
        versionCode = (envOr("VERSION_CODE") ?: "1").toInt()
        versionName = envOr("VERSION_NAME") ?: "3.1.0"
    }

    signingConfigs {
        create("release") {
            val ks = decodeKeystore()
            if (ks != null) {
                storeFile = ks
                storePassword = envOr("KEYSTORE_PASSWORD") ?: ""
                keyAlias = envOr("KEY_ALIAS") ?: "orgchembuddy"
                keyPassword = envOr("KEY_PASSWORD") ?: (envOr("KEYSTORE_PASSWORD") ?: "")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // 有签名配置时用 release 签名；否则回退 debug 签名（本地无密钥也能构建）
            val sc = signingConfigs.findByName("release")
            if (sc != null && sc.storeFile != null) {
                signingConfig = sc
            } else {
                signingConfig = signingConfigs.getByName("debug")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }

    kotlinOptions {
        jvmTarget = "1.8"
    }

    sourceSets["main"].assets.srcDirs("src/main/assets")
}

dependencies {
    // MainActivity 继承的是裸 android.app.Activity，只用到 ActivityCompat / ContextCompat，
    // 这两个在 androidx.core 里。不引 appcompat，可以少掉 emoji2 / profileinstaller
    // 那一串 provider 和 receiver，APK 体积也小一半。
    implementation("androidx.core:core-ktx:1.13.1")
}
