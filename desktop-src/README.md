# 桌面版启动器（OrgChemBuddy.exe）源码与重新编译说明

这个目录是 `OrgChemBuddy.exe` 的完整源码。exe 的作用：把原来的「本地网页 + 浏览器窗口」
换成 **Windows 原生窗口 + 内置 WebView2 内核**，双击就开，不经过浏览器。

![桌面版效果](./screenshot.png)

## 编译（不需要装 Visual Studio / .NET SDK，不需要联网）

本机自带 .NET Framework 4.x 的 C# 编译器即可。在任意 PowerShell 里：

```powershell
cd D:\OrgChemBuddy\desktop-src
powershell -ExecutionPolicy Bypass -File .\build.ps1
```

生成 `..\OrgChemBuddy.exe`（约 1 MB，单文件）。改完 `src\*.cs` 重新跑一次即可。

- `lib\` 里的三个 dll 是微软 WebView2 托管 SDK（1.0.2535.41，.NET Framework 版），
  编译时被打包进 exe（`/resource`），所以 exe 是独立的单文件。
- `lib\WebView2Loader.dll` 会在首次运行时释放到 `%LOCALAPPDATA%\OrgChemBuddy\runtime\`。

## 运行时行为

| 场景 | 行为 |
|---|---|
| 双击 exe | 先查 8000–8020 端口：已有本程序服务 → 直接接管；被别人占用 → 跳到下一个空闲端口启动服务 |
| 启动服务 | `runtime\python\python.exe -m uvicorn agent_api:app`（隐藏窗口，日志写 `retro-agent\server.log`） |
| 界面 | WebView2 窗口加载 `/static/index_CN.html`，无地址栏/标签页，窗口位置大小自动记忆 |
| 关闭窗口 | 如果服务是本程序启动的，会一并停掉；若接管的是已有服务，则不动它 |
| 重复双击 | 单实例：把已有窗口提到前台 |
| 没有 WebView2 运行时 | 弹窗提示，可选择退回「Edge/Chrome 应用窗口」模式 |

## 数据与日志位置

| 内容 | 路径 |
|---|---|
| 窗口位置、WebView2 缓存、内部 loader | `%LOCALAPPDATA%\OrgChemBuddy\` |
| 启动器日志 | `%LOCALAPPDATA%\OrgChemBuddy\desktop.log` |
| 服务日志 | `retro-agent\server.log` |
| 配置（API Key 等） | `retro-agent\config\settings.json`（桌面版不改动它） |

## 自检模式

```powershell
.\OrgChemBuddy.exe --verify
```

启动后执行一次页面自检（标题、正文长度、视口尺寸），结果写到
`%LOCALAPPDATA%\OrgChemBuddy\verify.txt` 并自动退出，用于排查「窗口打开了但页面是空的」。

其他参数：`--root <程序主目录>`（exe 不在程序目录里时手动指定）、`--debug`（打开 F12 开发者工具）。

## 代码结构

| 文件 | 职责 |
|---|---|
| `Program.cs` | 入口、单实例、内嵌程序集解析、WebView2 运行时检测、浏览器兜底 |
| `AppPaths.cs` | 定位程序目录 / Python 运行时 / 可写数据目录（`%LOCALAPPDATA%` → `desktop-data` → 临时目录） |
| `ServerManager.cs` | 端口探测、`/health` 检查、启动/停止 uvicorn、日志、API Key 是否已配置 |
| `SplashForm.cs` | 启动画面（自绘进度条、失败可重试/看日志） |
| `MainWindow.cs` | 主窗口、WebView2 初始化、右键菜单、错误面板、窗口位置记忆 |
| `Ui.cs` | DPI 换算（125% / 150% / 187.5% 缩放下的像素尺寸） |
