plugins {
    id("com.android.application") version "8.5.2" apply false
    id("org.jetbrains.kotlin.android") version "1.9.24" apply false
}

// 说明：本工程只用于把 H5 打包成 APK，不含业务代码。
// 依赖下载需要网络（首次构建），由 GitHub Actions 完成编译，本机无需装 Android SDK。
