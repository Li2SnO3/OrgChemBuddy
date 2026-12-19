package io.github.li2sno3.orgchembuddy

import android.annotation.SuppressLint
import android.app.Activity
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout

/**
 * OrgChemBuddy 手机端 WebView 壳。
 *
 * 后端是 FastAPI + Python/RDKit，无法塞进纯 H5 APK，因此本应用是：
 * 1. 本地 assets/www/index.html：服务器地址配置页；
 * 2. 连接后加载远端的 /mechanism-match，路线、机理和条件由后端服务提供；
 * 3. 原生只负责 WebView、文件选择与返回键，不保存 API Key。
 */
class MainActivity : Activity() {

    private lateinit var webView: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private val FILE_REQ = 1001

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this)
        root.setBackgroundColor(Color.parseColor("#0b1b3a"))
        webView = WebView(this)
        root.addView(
            webView,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        )
        setContentView(root)
        webView.setBackgroundColor(Color.parseColor("#0b1b3a"))

        webView.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            allowFileAccess = true
            allowContentAccess = true
            @Suppress("DEPRECATION")
            allowFileAccessFromFileURLs = true
            @Suppress("DEPRECATION")
            allowUniversalAccessFromFileURLs = true
            mediaPlaybackRequiresUserGesture = false
            useWideViewPort = true
            loadWithOverviewMode = true
            builtInZoomControls = false
            displayZoomControls = false
            cacheMode = WebSettings.LOAD_DEFAULT
            // 让后端日志能识别 Android 客户端；不改变页面行为。
            userAgentString = userAgentString + " OrgChemBuddyAndroid/3.1.0"
        }

        webView.webViewClient = WebViewClient()
        webView.webChromeClient = object : WebChromeClient() {
            // <input type="file"> / 上传图片或 PDF -> 系统文件选择器
            override fun onShowFileChooser(
                v: WebView?,
                cb: ValueCallback<Array<Uri>>?,
                params: FileChooserParams?
            ): Boolean {
                filePathCallback?.onReceiveValue(null)
                filePathCallback = cb
                return try {
                    val intent = params?.createIntent() ?: android.content.Intent(
                        android.content.Intent.ACTION_GET_CONTENT
                    ).apply { type = "image/*" }
                    startActivityForResult(intent, FILE_REQ)
                    true
                } catch (e: Exception) {
                    filePathCallback = null
                    false
                }
            }
        }

        webView.loadUrl("file:///android_asset/www/index.html")
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: android.content.Intent?) {
        if (requestCode == FILE_REQ) {
            val cb = filePathCallback ?: return
            filePathCallback = null
            var results: Array<Uri>? = null
            if (resultCode == RESULT_OK && data != null) {
                data.data?.let { results = arrayOf(it) }
                if (results == null) {
                    data.clipData?.let { clip ->
                        val list = ArrayList<Uri>()
                        for (i in 0 until clip.itemCount) list.add(clip.getItemAt(i).uri)
                        if (list.isNotEmpty()) results = list.toTypedArray()
                    }
                }
            }
            cb.onReceiveValue(results)
            return
        }
        super.onActivityResult(requestCode, resultCode, data)
    }

    override fun onDestroy() {
        runCatching { filePathCallback?.onReceiveValue(null) }
        filePathCallback = null
        super.onDestroy()
    }

    // 返回键：先回到上一页（含“服务器地址”页）；没有上一页时退出。
    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (::webView.isInitialized && webView.canGoBack()) webView.goBack()
        else super.onBackPressed()
    }
}
