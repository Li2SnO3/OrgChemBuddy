using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace OrgChemBuddy
{
    /// <summary>主窗口：WebView2 承载本地界面，无地址栏、无标签页，行为与桌面软件一致。</summary>
    internal sealed class MainWindow : Form
    {
        private readonly AppPaths _paths;
        private readonly Process _server;
        private readonly bool _ownsServer;
        private readonly bool _debug;

        private WebView2 _web;
        private CoreWebView2Environment _env;
        private Label _loading;
        private Panel _errorPanel;
        private bool _promptedKey;

        internal MainWindow(AppPaths paths, Process server, bool ownsServer, bool debug)
        {
            _paths = paths;
            _server = server;
            _ownsServer = ownsServer;
            _debug = debug;

            Text = Program.AppTitle;
            BackColor = Color.FromArgb(11, 18, 32);
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.CenterScreen;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); }
            catch { }

            BuildLoadingUi();

            Shown += OnShownAsync;
            FormClosing += OnFormClosing;
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            Ui.InitFromWindow(this);
            MinimumSize = Ui.Sz(900, 620);
            RestoreWindowBounds();
        }

        private async void OnShownAsync(object sender, EventArgs e)
        {
            await InitAsync();
        }

        private void BuildLoadingUi()
        {
            _loading = new Label();
            _loading.Dock = DockStyle.Fill;
            _loading.BackColor = Color.FromArgb(11, 18, 32);
            _loading.ForeColor = Color.FromArgb(150, 168, 194);
            _loading.TextAlign = ContentAlignment.MiddleCenter;
            _loading.Font = SplashForm.UiFont(10f, FontStyle.Regular);
            _loading.Text = "正在加载界面…";
            Controls.Add(_loading);
        }

        private async Task InitAsync()
        {
            Exception firstError = null;
            try { await InitCore(null); }
            catch (Exception ex) { firstError = ex; }
            if (firstError == null) return;

            Program.Log("init failed (attempt 1): " + firstError.Message);
            // 受限环境（GPU/远程桌面/虚拟机）下首次创建内核可能失败：退回软件渲染再试一次
            CleanupWebView();
            try
            {
                await InitCore("--disable-gpu --disable-gpu-compositing");
            }
            catch (Exception second)
            {
                Program.Log("init failed (attempt 2): " + second);
                ShowErrorPanel("无法创建应用窗口",
                    "内置浏览器内核启动失败：" + second.Message + "\n\n可以点击“用浏览器打开”临时替代，或查看日志了解详情。", true);
            }
        }

        private void CleanupWebView()
        {
            try
            {
                if (_web != null)
                {
                    Controls.Remove(_web);
                    _web.Dispose();
                    _web = null;
                }
            }
            catch { }
        }

        private async Task InitCore(string browserArgs)
        {
            Program.Log("init: start args=" + (browserArgs ?? "<default>"));
                string userData = Path.Combine(AppPaths.DataDir, "webview2");
                Directory.CreateDirectory(userData);

                CoreWebView2EnvironmentOptions options = null;
                string extra = browserArgs;
                if (string.IsNullOrEmpty(extra)) extra = Environment.GetEnvironmentVariable("ORGCHEMBUDDY_WEBVIEW_ARGS");
                if (!string.IsNullOrEmpty(extra))
                {
                    options = new CoreWebView2EnvironmentOptions();
                    options.AdditionalBrowserArguments = extra;
                }

                _env = await CoreWebView2Environment.CreateAsync(null, userData, options);
                Program.Log("init: environment created " + _env.BrowserVersionString);

                _web = new WebView2();
                _web.Dock = DockStyle.Fill;
                try { _web.DefaultBackgroundColor = Color.White; }
                catch { }
                Controls.Add(_web);
                _web.BringToFront();
                _loading.BringToFront();

                await _web.EnsureCoreWebView2Async(_env);
                Program.Log("init: core ready");
                Configure();
                Program.Log("init: configured");
                string startPath = Program.StartPath;
                if (string.IsNullOrEmpty(startPath))
                {
                    startPath = "/mechanism-match?t=" + DateTimeOffset.Now.ToUnixTimeMilliseconds().ToString();
                }
                Navigate(startPath);
        }

        private void Configure()
        {
            CoreWebView2 core = _web.CoreWebView2;
            CoreWebView2Settings s = core.Settings;
            s.AreDevToolsEnabled = _debug;
            s.AreDefaultContextMenusEnabled = true;
            s.IsStatusBarEnabled = false;
            s.IsZoomControlEnabled = true;
            s.IsPinchZoomEnabled = true;
            s.IsPasswordAutosaveEnabled = false;
            s.IsGeneralAutofillEnabled = false;
            s.AreBrowserAcceleratorKeysEnabled = true;
            s.IsSwipeNavigationEnabled = false;

            core.NavigationCompleted += OnNavigationCompleted;
            core.NewWindowRequested += OnNewWindowRequested;
            core.ContextMenuRequested += OnContextMenuRequested;
            core.ProcessFailed += OnProcessFailed;
        }

        private void Navigate(string pathOrUrl)
        {
            if (_web == null || _web.CoreWebView2 == null) return;
            try
            {
                string url = pathOrUrl.StartsWith("http", StringComparison.OrdinalIgnoreCase) ? pathOrUrl : _paths.BaseUrl + pathOrUrl;
                Program.Log("navigate: " + url);
                _web.CoreWebView2.Navigate(url);
            }
            catch (Exception ex)
            {
                ShowErrorPanel("无法打开页面", ex.Message, true);
            }
        }

        private void OnNavigationCompleted(object sender, CoreWebView2NavigationCompletedEventArgs e)
        {
            Program.Log("nav completed: success=" + e.IsSuccess + " status=" + e.WebErrorStatus);
            if (e.IsSuccess)
            {
                if (_loading != null && _loading.Visible)
                {
                    _loading.Visible = false;
                    if (_web != null) _web.Focus();
                }
                if (!_promptedKey)
                {
                    _promptedKey = true;
                    // 首次加载完成：自检模式下做一次页面校验；正常模式不再弹窗打扰
                    // （API Key 未配置时，界面顶部本来就有「点 ⚙ 设置 填写 API Key」提示）
                    if (Program.VerifyMode) VerifyPage();
                }
            }
            else
            {
                ShowNavError(e.WebErrorStatus.ToString());
            }
        }

        /// <summary>--verify：自检模式，确认页面真的渲染出来了，并把结果写到 verify.txt 后退出。</summary>
        private async void VerifyPage()
        {
            string path = Path.Combine(AppPaths.DataDir, "verify.txt");
            string result;
            Program.Log("verify: start");
            try
            {
                string script = "document.title + '|' + (document.body ? document.body.innerText.length : -1) + '|' + location.pathname + '|' + (typeof window.fetch)"
                    + " + '|vp=' + window.innerWidth + 'x' + window.innerHeight + ' dpr=' + window.devicePixelRatio + ' outer=' + window.outerWidth + 'x' + window.outerHeight";
                string raw = await _web.CoreWebView2.ExecuteScriptAsync(script);
                result = "OK " + raw;
            }
            catch (Exception ex)
            {
                result = "ERROR " + ex.GetType().Name + ": " + ex.Message;
            }
            Program.Log("verify: " + result);
            try { File.WriteAllText(path, result, System.Text.Encoding.UTF8); }
            catch (Exception ex) { Program.Log("verify: write failed " + ex.Message); }
            BeginInvoke((Action)delegate { Close(); });
        }

        private void ShowNavError(string status)
        {
            ShowErrorPanel("界面加载失败",
                "无法连接到本地服务（" + status + "）。\n\n服务可能还在启动，或对应端口被其他程序占用。", true);
        }

        private void OnNewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            string uri = e.Uri;
            if (string.IsNullOrEmpty(uri)) return;
            try
            {
                if (uri.StartsWith(_paths.BaseUrl, StringComparison.OrdinalIgnoreCase))
                {
                    // 目标页面的 target=_blank 链接交给系统浏览器，不能替换主窗口，
                    // 否则当前路线、对话和历史会随页面导航一起丢失。
                    Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true });
                }
                else if (uri.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                         uri.StartsWith("https://", StringComparison.OrdinalIgnoreCase) ||
                         uri.StartsWith("mailto:", StringComparison.OrdinalIgnoreCase))
                {
                    Process.Start(new ProcessStartInfo(uri) { UseShellExecute = true });
                }
            }
            catch { }
        }

        private void OnProcessFailed(object sender, CoreWebView2ProcessFailedEventArgs e)
        {
            ShowErrorPanel("界面内核异常",
                "渲染进程出现问题（" + e.ProcessFailedKind.ToString() + "）。\n\n点击“重新加载”通常可以恢复。", true);
        }

        private void OnContextMenuRequested(object sender, CoreWebView2ContextMenuRequestedEventArgs e)
        {
            try
            {
                System.Collections.Generic.IList<CoreWebView2ContextMenuItem> items = e.MenuItems;
                items.Add(NewItem("", null, CoreWebView2ContextMenuItemKind.Separator));
                items.Add(NewItem("刷新页面", delegate { Navigate("/static/index_CN.html?t=" + DateTimeOffset.Now.ToUnixTimeMilliseconds().ToString()); }, CoreWebView2ContextMenuItemKind.Command));
                items.Add(NewItem("打开设置页", delegate { Navigate("/settings"); }, CoreWebView2ContextMenuItemKind.Command));
                items.Add(NewItem("查看服务日志", delegate { ServerManager.OpenLogFile(_paths); }, CoreWebView2ContextMenuItemKind.Command));
                items.Add(NewItem("打开数据目录", delegate { OpenFolder(AppPaths.DataDir); }, CoreWebView2ContextMenuItemKind.Command));
                items.Add(NewItem("关于", ShowAbout, CoreWebView2ContextMenuItemKind.Command));
                items.Add(NewItem("退出应用", delegate { Close(); }, CoreWebView2ContextMenuItemKind.Command));
            }
            catch { }
        }

        private CoreWebView2ContextMenuItem NewItem(string label, Action action, CoreWebView2ContextMenuItemKind kind)
        {
            CoreWebView2ContextMenuItem item = _env.CreateContextMenuItem(
                kind == CoreWebView2ContextMenuItemKind.Separator ? "" : label, null, kind);
            if (action != null)
            {
                item.CustomItemSelected += delegate(object s, object e) { try { action(); } catch { } };
            }
            return item;
        }

        private static void OpenFolder(string folder)
        {
            try { Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true }); }
            catch { }
        }

        private void ShowAbout()
        {
            string version = _paths.ReadVersion();
            string text = Program.AppTitle + "\n" +
                          (string.IsNullOrEmpty(version) ? "" : version + "\n") +
                          "\n桌面版启动器（基于 WebView2 内核，独立窗口，不经过浏览器）\n" +
                          "程序目录：" + _paths.Root + "\n" +
                          "本地服务：" + _paths.BaseUrl + "\n" +
                          "数据目录：" + AppPaths.DataDir;
            MessageBox.Show(this, text, "关于 " + Program.AppTitle, MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private void ShowErrorPanel(string title, string detail, bool allowReload)
        {
            if (_errorPanel != null)
            {
                Controls.Remove(_errorPanel);
                _errorPanel.Dispose();
            }

            Panel panel = new Panel();
            panel.Dock = DockStyle.Fill;
            panel.BackColor = Color.FromArgb(11, 18, 32);

            TableLayoutPanel layout = new TableLayoutPanel();
            layout.Dock = DockStyle.Fill;
            layout.ColumnCount = 1;
            layout.RowCount = 3;
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, Ui.Px(72)));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent, 100f));
            layout.RowStyles.Add(new RowStyle(SizeType.Absolute, Ui.Px(64)));

            Label titleLabel = new Label();
            titleLabel.Dock = DockStyle.Fill;
            titleLabel.TextAlign = ContentAlignment.MiddleCenter;
            titleLabel.ForeColor = Color.FromArgb(244, 162, 162);
            titleLabel.Font = SplashForm.UiFont(13f, FontStyle.Bold);
            titleLabel.Text = title;

            Label detailLabel = new Label();
            detailLabel.Dock = DockStyle.Fill;
            detailLabel.TextAlign = ContentAlignment.MiddleCenter;
            detailLabel.ForeColor = Color.FromArgb(176, 192, 214);
            detailLabel.Font = SplashForm.UiFont(9.5f, FontStyle.Regular);
            detailLabel.Text = detail;

            FlowLayoutPanel buttons = new FlowLayoutPanel();
            buttons.Dock = DockStyle.Fill;
            buttons.FlowDirection = FlowDirection.LeftToRight;
            buttons.WrapContents = false;
            buttons.Anchor = AnchorStyles.None;
            buttons.AutoSize = true;
            buttons.Padding = new Padding(0);

            Button reload = MakeButton("重新加载");
            reload.Click += delegate
            {
                panel.Visible = false;
                if (_web != null && _web.CoreWebView2 != null)
                {
                    Navigate("/static/index_CN.html?t=" + DateTimeOffset.Now.ToUnixTimeMilliseconds().ToString());
                }
                else
                {
                    Task ignored = InitAsync();
                }
            };

            Button browser = MakeButton("用浏览器打开");
            browser.Click += delegate { BrowserFallback.Open(_paths); };

            Button log = MakeButton("查看日志");
            log.Click += delegate { ServerManager.OpenLogFile(_paths); };

            Button quit = MakeButton("退出");
            quit.Click += delegate { Close(); };

            if (allowReload) buttons.Controls.Add(reload);
            buttons.Controls.Add(browser);
            buttons.Controls.Add(log);
            buttons.Controls.Add(quit);

            layout.Controls.Add(titleLabel, 0, 0);
            layout.Controls.Add(detailLabel, 0, 1);
            layout.Controls.Add(buttons, 0, 2);

            panel.Controls.Add(layout);

            Controls.Add(panel);
            panel.BringToFront();
            _errorPanel = panel;
            if (_loading != null) _loading.Visible = false;
        }

        private Button MakeButton(string text)
        {
            Button b = new Button();
            b.Text = text;
            b.Size = Ui.Sz(108, 32);
            b.Margin = new Padding(Ui.Px(4));
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderColor = Color.FromArgb(48, 74, 112);
            b.FlatAppearance.BorderSize = 1;
            b.BackColor = Color.FromArgb(21, 33, 55);
            b.ForeColor = Color.FromArgb(214, 226, 242);
            b.Font = SplashForm.UiFont(9f, FontStyle.Regular);
            b.Cursor = Cursors.Hand;
            return b;
        }

        // ---------- 窗口位置记忆 ----------

        private string StateFile
        {
            get { return Path.Combine(AppPaths.DataDir, "window.txt"); }
        }

        private void RestoreWindowBounds()
        {
            Rectangle working = Screen.PrimaryScreen.WorkingArea;

            if (!File.Exists(StateFile))
            {
                // 首次启动：直接最大化，让网页界面拿到尽可能大的可视区域（高 DPI 屏上尤其重要）
                Bounds = working;
                WindowState = FormWindowState.Maximized;
                return;
            }

            try
            {
                string[] parts = File.ReadAllText(StateFile).Split('|');
                if (parts.Length < 5) return;
                int left = int.Parse(parts[0]);
                int top = int.Parse(parts[1]);
                int width = int.Parse(parts[2]);
                int height = int.Parse(parts[3]);
                bool maximized = parts[4].Trim() == "1";
                if (width < Ui.Px(900) || height < Ui.Px(620)) return;

                Rectangle target = new Rectangle(left, top, width, height);
                bool visible = false;
                foreach (Screen screen in Screen.AllScreens)
                {
                    if (Rectangle.Intersect(screen.WorkingArea, target).Width > 120) { visible = true; break; }
                }
                if (!visible) return;

                StartPosition = FormStartPosition.Manual;
                Bounds = target;
                if (maximized) WindowState = FormWindowState.Maximized;
            }
            catch { }
        }

        private void SaveBounds()
        {
            try
            {
                Rectangle b = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                string max = WindowState == FormWindowState.Maximized ? "1" : "0";
                File.WriteAllText(StateFile, b.Left + "|" + b.Top + "|" + b.Width + "|" + b.Height + "|" + max);
            }
            catch { }
        }

        private void OnFormClosing(object sender, FormClosingEventArgs e)
        {
            Program.Log("closing: reason=" + e.CloseReason);
            SaveBounds();
            if (_ownsServer && _server != null)
            {
                // 关闭窗口即停止本地服务，避免残留后台进程占端口
                ServerManager.Stop(_server);
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                try { if (_web != null) _web.Dispose(); }
                catch { }
            }
            base.Dispose(disposing);
        }
    }
}
