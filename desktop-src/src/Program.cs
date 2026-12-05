using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace OrgChemBuddy
{
    internal static class Program
    {
        internal const string AppTitle = "OrgChemBuddy";
        internal const string MutexName = "Local\\OrgChemBuddy.DesktopSingleInstance";

        internal static bool DebugMode;
        internal static bool VerifyMode;
        internal static string RootOverride;

        /// <summary>启动后直接打开的页面路径（--settings 时为 /settings，默认首页）。</summary>
        internal static string StartPath;

        [STAThread]
        internal static void Main(string[] args)
        {
            // 必须在任何 WebView2 类型被 JIT 之前挂好程序集解析（SDK 程序集已内嵌进 exe）
            AppDomain.CurrentDomain.AssemblyResolve += EmbeddedAssembly.Resolve;

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
            Application.ThreadException += delegate(object s, ThreadExceptionEventArgs e) { Fatal(e.Exception); };
            AppDomain.CurrentDomain.UnhandledException += delegate(object s, UnhandledExceptionEventArgs e) { Fatal(e.ExceptionObject as Exception); };

            ParseArguments(args);

            bool createdNew;
            using (Mutex mutex = new Mutex(true, MutexName, out createdNew))
            {
                if (!createdNew)
                {
                    SingleInstance.ActivateExisting();
                    return;
                }
                try { Run(); }
                catch (Exception ex) { Fatal(ex); }
                finally { GC.KeepAlive(mutex); }
            }
        }

        private static void ParseArguments(string[] args)
        {
            if (args == null) return;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if ((a == "--root" || a == "-r") && i + 1 < args.Length) RootOverride = args[++i];
                else if (a == "--debug") DebugMode = true;
                else if (a == "--verify") VerifyMode = true;
                else if (a == "--settings") StartPath = "/settings";
            }
        }

        private static void Run()
        {
            Log("Run() start, verify=" + VerifyMode + ", debug=" + DebugMode);
            string error;
            AppPaths paths = AppPaths.Locate(RootOverride, out error);
            if (paths == null)
            {
                Log("root locate failed: " + error);
                MessageBox.Show(error, AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            Log("root=" + paths.Root + " python=" + paths.PythonExe + " data=" + AppPaths.DataDir + " note=" + AppPaths.DataDirNote);

            // 1) 让 SDK 找到我们内嵌的 WebView2Loader.dll
            string prepareError = null;
            try { WebViewSupport.PrepareLoader(); }
            catch (Exception ex) { prepareError = ex.Message; }

            // 2) 检查 WebView2 运行时；缺失时退回到「浏览器应用窗口」模式，绝不静默失败
            string webviewVersion = prepareError == null ? WebViewSupport.GetVersion() : null;
            if (webviewVersion == null)
            {
                string msg = "本机没有检测到 Microsoft Edge WebView2 运行时，无法创建独立应用窗口。\n\n" +
                             "Windows 10/11 一般自带；若确实缺失，可安装微软官方的“WebView2 Runtime”（Evergreen Standalone Installer）后重试。\n\n" +
                             "现在是否改用浏览器窗口打开？";
                if (prepareError != null) msg = msg + "\n\n详细信息：" + prepareError;
                DialogResult r = MessageBox.Show(msg, AppTitle, MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
                if (r == DialogResult.Yes) BrowserFallback.Open(paths);
                return;
            }

            // 3) 启动画面：起本地服务 → 等 /health 就绪
            bool ready;
            Process server = null;
            bool ownsServer = false;
            using (SplashForm splash = new SplashForm(paths, DebugMode))
            {
                Application.Run(splash);
                ready = splash.ServerReady;
                server = splash.ServerProcess;
                ownsServer = splash.OwnsServer;
            }
            if (!ready) return;
            Log("server ready, opening main window (ownsServer=" + ownsServer + ")");

            // 4) 原生窗口 + WebView2 渲染界面
            using (MainWindow window = new MainWindow(paths, server, ownsServer, DebugMode))
            {
                Application.Run(window);
            }
        }

        internal static void Log(string message)
        {
            try
            {
                File.AppendAllText(Path.Combine(AppPaths.DataDir, "desktop.log"),
                    "[" + DateTime.Now.ToString("HH:mm:ss.fff") + "] " + message + Environment.NewLine, Encoding.UTF8);
            }
            catch { }
        }

        internal static void Fatal(Exception ex)
        {
            if (ex == null) return;
            StringBuilder sb = new StringBuilder();
            sb.AppendLine("程序遇到意外错误：");
            sb.AppendLine(ex.Message);
            sb.AppendLine();
            sb.AppendLine(ex.StackTrace);
            try { File.AppendAllText(Path.Combine(AppPaths.DataDir, "desktop-error.log"), "[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] " + sb, Encoding.UTF8); } catch { }
            try { MessageBox.Show(sb.ToString(), AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error); } catch { }
        }
    }

    /// <summary>内嵌的 WebView2 托管 SDK 程序集按需加载。</summary>
    internal static class EmbeddedAssembly
    {
        private static Assembly _core;
        private static Assembly _winforms;
        private static readonly object _lock = new object();

        internal static Assembly Resolve(object sender, ResolveEventArgs args)
        {
            string simple;
            try { simple = new AssemblyName(args.Name).Name; }
            catch { return null; }

            lock (_lock)
            {
                try
                {
                    if (simple == "Microsoft.Web.WebView2.Core")
                    {
                        if (_core == null) _core = Assembly.Load(ReadResource("WV2.Core.dll"));
                        return _core;
                    }
                    if (simple == "Microsoft.Web.WebView2.WinForms")
                    {
                        if (_winforms == null) _winforms = Assembly.Load(ReadResource("WV2.WinForms.dll"));
                        return _winforms;
                    }
                }
                catch { }
            }
            return null;
        }

        internal static byte[] ReadResource(string name)
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream(name))
            {
                if (s == null) throw new InvalidOperationException("缺少内置资源：" + name);
                byte[] buffer = new byte[s.Length];
                int read = 0;
                while (read < buffer.Length)
                {
                    int n = s.Read(buffer, read, buffer.Length - read);
                    if (n <= 0) break;
                    read += n;
                }
                return buffer;
            }
        }
    }

    /// <summary>WebView2 运行时准备与检测。</summary>
    internal static class WebViewSupport
    {
        private static bool _prepared;
        private static string _loaderDir;

        internal static void PrepareLoader()
        {
            if (_prepared) return;
            byte[] data = EmbeddedAssembly.ReadResource("WV2.Loader.dll");

            string dir = Path.Combine(AppPaths.DataDir, "runtime");
            try
            {
                Directory.CreateDirectory(dir);
                string target = Path.Combine(dir, "WebView2Loader.dll");
                bool needWrite = true;
                try
                {
                    if (File.Exists(target) && new FileInfo(target).Length == data.Length) needWrite = false;
                }
                catch { }

                if (needWrite)
                {
                    string tmp = target + "." + Guid.NewGuid().ToString("N") + ".tmp";
                    File.WriteAllBytes(tmp, data);
                    if (File.Exists(target))
                    {
                        try { File.Delete(target); }
                        catch { target = Path.Combine(dir, "WebView2Loader." + Guid.NewGuid().ToString("N").Substring(0, 8) + ".dll"); }
                    }
                    File.Move(tmp, target);
                }
                _loaderDir = dir;
            }
            catch
            {
                // 退路：放在 exe 旁边（便携目录一般可写）
                string alt = Path.GetDirectoryName(Application.ExecutablePath);
                string target = Path.Combine(alt, "WebView2Loader.dll");
                if (!File.Exists(target) || new FileInfo(target).Length != data.Length) File.WriteAllBytes(target, data);
                _loaderDir = alt;
            }

            Microsoft.Web.WebView2.Core.CoreWebView2Environment.SetLoaderDllFolderPath(_loaderDir);
            _prepared = true;
        }

        internal static string GetVersion()
        {
            try
            {
                string v = Microsoft.Web.WebView2.Core.CoreWebView2Environment.GetAvailableBrowserVersionString(null);
                return string.IsNullOrEmpty(v) ? null : v;
            }
            catch { return null; }
        }
    }

    /// <summary>WebView2 不可用时的退路：Edge/Chrome 的 --app 窗口，再不行用默认浏览器。</summary>
    internal static class BrowserFallback
    {
        internal static void Open(AppPaths paths)
        {
            string url = paths.BaseUrl + "/static/index_CN.html?t=" + DateTimeOffset.Now.ToUnixTimeMilliseconds().ToString();
            string[] candidates = new string[] {
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86) + "\\Microsoft\\Edge\\Application\\msedge.exe",
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) + "\\Microsoft\\Edge\\Application\\msedge.exe",
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles) + "\\Google\\Chrome\\Application\\chrome.exe",
                Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86) + "\\Google\\Chrome\\Application\\chrome.exe",
                Environment.GetEnvironmentVariable("LOCALAPPDATA") + "\\Google\\Chrome\\Application\\chrome.exe"
            };
            string browser = null;
            foreach (string c in candidates)
            {
                try { if (c != null && File.Exists(c)) { browser = c; break; } }
                catch { }
            }
            try
            {
                if (browser != null)
                {
                    ProcessStartInfo psi = new ProcessStartInfo(browser);
                    psi.Arguments = "--app=\"" + url + "\" --window-size=1440,960";
                    Process.Start(psi);
                }
                else
                {
                    Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("无法打开界面：" + ex.Message + "\n\n请手动在浏览器访问：" + paths.BaseUrl, Program.AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
    }

    /// <summary>保证只有一个实例；重复点击时把已有窗口提到前台。</summary>
    internal static class SingleInstance
    {
        internal static void ActivateExisting()
        {
            IntPtr hwnd = NativeMethods.FindWindow(null, Program.AppTitle);
            if (hwnd == IntPtr.Zero)
            {
                // 启动画面阶段窗口标题不同，放宽再找一次
                hwnd = NativeMethods.FindWindow(null, Program.AppTitle + " · 正在启动");
            }
            if (hwnd != IntPtr.Zero)
            {
                if (NativeMethods.IsIconic(hwnd)) NativeMethods.ShowWindow(hwnd, NativeMethods.SW_RESTORE);
                NativeMethods.SetForegroundWindow(hwnd);
            }
        }
    }

    internal static class NativeMethods
    {
        internal const int SW_RESTORE = 9;

        [System.Runtime.InteropServices.DllImport("user32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
        internal static extern IntPtr FindWindow(string lpClassName, string lpWindowName);

        [System.Runtime.InteropServices.DllImport("user32.dll")]
        internal static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [System.Runtime.InteropServices.DllImport("user32.dll")]
        internal static extern bool SetForegroundWindow(IntPtr hWnd);

        [System.Runtime.InteropServices.DllImport("user32.dll")]
        internal static extern bool IsIconic(IntPtr hWnd);
    }
}
