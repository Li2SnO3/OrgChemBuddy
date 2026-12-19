# OrgChemBuddy Android 客户端

这是一个 **WebView 客户端**，不是离线单机版。

OrgChemBuddy 的路线生成、逐步机理匹配、结构绘制和实验条件表依赖 Python FastAPI 后端（以及 RDKit、LLM API），无法像纯 H5 那样直接塞进 APK；所以 Android 端只负责：

1. 首次打开显示「服务地址」配置页；
2. 连接后加载后端的 `/mechanism-match` 页面；
3. 提供 Android WebView、文件选择与返回键。

## 手机怎么用

### 方式 A：同一 Wi-Fi + 电脑上的服务（当前可用）

1. 在电脑上启动 `启动手机服务.cmd`（或运行 `server-lan.ps1`），后端会监听 `0.0.0.0:8000`；
2. 手机和电脑连接同一个 Wi-Fi；
3. 电脑命令行执行 `ipconfig`，找到 IPv4 地址，例如 `192.168.1.23`；
4. 手机打开 OrgChemBuddy，填写 `http://192.168.1.23:8000`，点击「连接并进入」；
5. 若打不开，检查电脑 Windows 防火墙是否允许 Python / 8000 端口。

> 局域网模式没有登录鉴权，只建议在可信的家庭 / 实验室 Wi-Fi 使用，不要把 8000 端口暴露到公网。

### 方式 B：公网后端

把 `retro-agent` 的 FastAPI 服务部署到有 HTTPS 的服务器后，在手机端填写该地址即可。当前仓库不包含托管服务器，需要另行部署。

## 构建 APK

与 `shuise-reader` 相同的极小 Android 壳 + GitHub Actions：

- 包名：`io.github.li2sno3.orgchembuddy`
- 应用名：`OrgChemBuddy`
- `android/sync_assets.py` 将 `mobile/www/` 同步到 `android/app/src/main/assets/www/`
- `.github/workflows/build-apk.yml`：push `main` 构建 artifact；手动 Run workflow 才创建 Release
- 四个 Secrets：`KEYSTORE_BASE64`、`KEYSTORE_PASSWORD`、`KEY_ALIAS`、`KEY_PASSWORD`（固定 keystore，后续可覆盖升级）

安装包需要后端在线，不能脱离后端独立完成路线/机理分析；这与 `shuise-reader` 的离线 H5 不同。
