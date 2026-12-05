using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Windows.Forms;

namespace OrgChemBuddy
{
    /// <summary>启动画面：起本地服务并等待 /health 就绪，再交棒给主窗口。</summary>
    internal sealed class SplashForm : Form
    {
        private readonly AppPaths _paths;
        private readonly bool _debug;

        private readonly Timer _anim;
        private float _shownPct;
        private float _targetPct = 2f;

        private string _status = "正在检查本地服务…";
        private string _hint = "首次启动需要 10–30 秒（要加载 1000+ 条反应模板），请稍候。";
        private bool _isError;

        private readonly Button _btnExit;
        private readonly Button _btnRetry;
        private readonly Button _btnLog;

        private System.Threading.Thread _worker;
        private volatile bool _closing;
        private Icon _icon;

        internal bool ServerReady { get; private set; }
        internal Process ServerProcess { get; private set; }
        internal bool OwnsServer { get; private set; }

        internal SplashForm(AppPaths paths, bool debug)
        {
            _paths = paths;
            _debug = debug;

            Text = Program.AppTitle + " · 正在启动";
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            AutoScaleMode = AutoScaleMode.None;
            ClientSize = Ui.Sz(560, 320);
            BackColor = Color.FromArgb(11, 18, 32);
            DoubleBuffered = true;
            ShowInTaskbar = true;
            TopMost = true;
            KeyPreview = true;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); }
            catch { }
            try { _icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); }
            catch { }

            _btnExit = MakeButton("退出");
            _btnExit.Click += delegate { CancelBoot(); };

            _btnRetry = MakeButton("重试");
            _btnRetry.Visible = false;
            _btnRetry.Click += delegate { RetryBoot(); };

            _btnLog = MakeButton("查看日志");
            _btnLog.Visible = false;
            _btnLog.Click += delegate { ServerManager.OpenLogFile(_paths); };

            Controls.Add(_btnExit);
            Controls.Add(_btnRetry);
            Controls.Add(_btnLog);

            _anim = new Timer();
            _anim.Interval = 30;
            _anim.Tick += delegate
            {
                float diff = _targetPct - _shownPct;
                if (Math.Abs(diff) < 0.2f) _shownPct = _targetPct;
                else _shownPct += diff * 0.12f;
                Invalidate(new Rectangle(0, Ui.Px(160), ClientSize.Width, Ui.Px(70)));
            };
            _anim.Start();

            Shown += delegate { StartBoot(); };
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            Ui.InitFromWindow(this);
            ClientSize = Ui.Sz(560, 320);
            LayoutButtons();
        }

        private void LayoutButtons()
        {
            _btnExit.SetBounds(Ui.Px(452), Ui.Px(272), Ui.Px(72), Ui.Px(28));
            _btnRetry.SetBounds(Ui.Px(368), Ui.Px(272), Ui.Px(72), Ui.Px(28));
            _btnLog.SetBounds(Ui.Px(276), Ui.Px(272), Ui.Px(72), Ui.Px(28));
        }

        private Button MakeButton(string text)
        {
            Button b = new Button();
            b.Text = text;
            b.FlatStyle = FlatStyle.Flat;
            b.FlatAppearance.BorderColor = Color.FromArgb(48, 74, 112);
            b.FlatAppearance.BorderSize = 1;
            b.BackColor = Color.FromArgb(21, 33, 55);
            b.ForeColor = Color.FromArgb(214, 226, 242);
            b.Font = UiFont(9f, FontStyle.Regular);
            b.Cursor = Cursors.Hand;
            b.TabStop = false;
            return b;
        }

        internal static Font UiFont(float size, FontStyle style)
        {
            try
            {
                Font f = new Font("Microsoft YaHei UI", size, style);
                if (f.Name == "Microsoft YaHei UI") return f;
                f.Dispose();
            }
            catch { }
            return new Font("Segoe UI", size, style);
        }

        private void StartBoot()
        {
            _closing = false;
            _isError = false;
            _status = "正在启动本地服务…";
            _hint = "首次启动需要 10–30 秒（要加载 1000+ 条反应模板），请稍候。";
            _targetPct = 4f;
            Invalidate();

            _worker = new System.Threading.Thread(BootWorker);
            _worker.IsBackground = true;
            _worker.Start();
        }

        private void RetryBoot()
        {
            _btnRetry.Visible = false;
            _btnLog.Visible = false;
            if (ServerProcess != null)
            {
                ServerManager.Stop(ServerProcess);
                ServerProcess = null;
                OwnsServer = false;
            }
            StartBoot();
        }

        private void BootWorker()
        {
            Stopwatch watch = Stopwatch.StartNew();
            try
            {
                Post(delegate { _status = "正在检查本地服务…"; _targetPct = 6f; });

                // 1) 选端口：已有本程序服务 → 直接接管；被别的程序占用 → 跳过；空闲 → 用它
                int reusePort = 0;
                int freePort = 0;
                for (int port = AppPaths.DefaultPort; port <= AppPaths.MaxPortProbe; port++)
                {
                    string url = "http://127.0.0.1:" + port;
                    if (ServerManager.PortInUse(port))
                    {
                        if (ServerManager.IsOurApp(url)) { reusePort = port; break; }
                        Program.Log("splash: port " + port + " occupied by another program, skip");
                        continue;
                    }
                    freePort = port;
                    break;
                }

                if (reusePort > 0)
                {
                    _paths.UsePort(reusePort);
                    Program.Log("splash: reuse running service on " + reusePort);
                    ServerReady = true;
                    Post(delegate
                    {
                        _status = "服务已在运行，正在打开界面…";
                        _targetPct = 100f;
                    });
                    Post(FinishReady);
                    return;
                }
                if (freePort == 0)
                {
                    Post(delegate { Fail("端口 8000–" + AppPaths.MaxPortProbe + " 都被其他程序占用了，无法启动本地服务。", ""); });
                    return;
                }
                if (_closing) return;

                _paths.UsePort(freePort);
                Program.Log("splash: starting service on " + freePort);
                Post(delegate { _status = "正在启动本地服务…"; _targetPct = 10f; });
                Process proc = ServerManager.StartServer(_paths);
                ServerProcess = proc;
                OwnsServer = true;

                while (watch.Elapsed.TotalSeconds < 120)
                {
                    if (_closing) return;
                    System.Threading.Thread.Sleep(350);

                    try
                    {
                        if (proc.HasExited)
                        {
                            string tail = ServerManager.Tail(_paths.LogPath, 12);
                            Post(delegate { Fail("本地服务启动失败（进程已退出，代码 " + proc.ExitCode + "）。", tail); });
                            return;
                        }
                    }
                    catch { }

                    if (ServerManager.HealthOk(_paths.BaseUrl, 1800))
                    {
                        ServerReady = true;
                        Post(delegate { _status = "服务已就绪，正在加载界面…"; _targetPct = 100f; });
                        Post(FinishReady);
                        return;
                    }

                    int seconds = (int)watch.Elapsed.TotalSeconds;
                    float pct = 10f + Math.Min(85f, seconds * 85f / 60f);
                    Post(delegate
                    {
                        _status = "正在启动本地服务… " + seconds + " 秒";
                        _targetPct = pct;
                    });
                }

                string tail2 = ServerManager.Tail(_paths.LogPath, 12);
                Post(delegate { Fail("本地服务启动超时（120 秒）。", tail2); });
            }
            catch (Exception ex)
            {
                string tail3 = ServerManager.Tail(_paths.LogPath, 12);
                Post(delegate { Fail("启动本地服务时出错：" + ex.Message, tail3); });
            }
        }

        private void Post(Action action)
        {
            if (_closing || IsDisposed) return;
            try
            {
                if (!IsHandleCreated) return;
                BeginInvoke(action);
            }
            catch { }
        }

        private void FinishReady()
        {
            _status = "准备就绪";
            _targetPct = 100f;
            _anim.Stop();
            _closing = true;
            Timer t = new Timer();
            t.Interval = 260;
            t.Tick += delegate
            {
                t.Stop();
                try { Close(); } catch { }
            };
            t.Start();
        }

        private void Fail(string message, string logTail)
        {
            _isError = true;
            _status = message;
            _hint = string.IsNullOrEmpty(logTail)
                ? "日志：" + _paths.LogPath
                : "最近的日志：\n" + TrimTail(logTail);
            _btnRetry.Visible = true;
            _btnLog.Visible = true;
            _targetPct = 0f;
            _shownPct = 0f;
            _btnExit.Text = "关闭";
            Invalidate();
        }

        private static string TrimTail(string tail)
        {
            string[] lines = tail.Replace("\r\n", "\n").Split('\n');
            int start = Math.Max(0, lines.Length - 5);
            System.Text.StringBuilder sb = new System.Text.StringBuilder();
            for (int i = start; i < lines.Length; i++)
            {
                if (lines[i].Length == 0) continue;
                string line = lines[i];
                if (line.Length > 120) line = line.Substring(0, 120) + "…";
                sb.AppendLine(line);
            }
            return sb.ToString();
        }

        private void CancelBoot()
        {
            _closing = true;
            ServerReady = false;
            if (OwnsServer && ServerProcess != null) ServerManager.Stop(ServerProcess);
            try { Close(); } catch { }
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            _closing = true;
            try { _anim.Stop(); } catch { }
            base.OnFormClosing(e);
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            base.OnPaint(e);
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;

            Rectangle full = new Rectangle(0, 0, ClientSize.Width, ClientSize.Height);
            using (GraphicsPath path = RoundedRect(full, P(14)))
            {
                using (LinearGradientBrush bg = new LinearGradientBrush(full,
                    Color.FromArgb(12, 19, 33), Color.FromArgb(19, 31, 54), 35f))
                {
                    g.FillPath(bg, path);
                }
                using (Pen border = new Pen(Color.FromArgb(38, 60, 92), 1f))
                {
                    g.DrawPath(border, path);
                }
            }

            // 顶部一条强调色
            using (LinearGradientBrush accent = new LinearGradientBrush(new Rectangle(0, 0, ClientSize.Width, Math.Max(2, P(3))),
                Color.FromArgb(34, 211, 238), Color.FromArgb(52, 211, 153), 0f))
            {
                g.FillRectangle(accent, new Rectangle(0, 0, ClientSize.Width, P(3)));
            }

            // 图标
            if (_icon != null)
            {
                try { g.DrawIcon(_icon, new Rectangle(P(36), P(38), P(54), P(54))); }
                catch { }
            }

            using (Font titleFont = UiFont(17f, FontStyle.Bold))
            using (Font subFont = UiFont(9f, FontStyle.Regular))
            using (Font statusFont = UiFont(9.5f, FontStyle.Regular))
            using (Font hintFont = UiFont(8f, FontStyle.Regular))
            {
                TextRenderer.DrawText(g, Program.AppTitle, titleFont, new Point(P(104), P(40)), Color.FromArgb(233, 240, 250), TextFormatFlags.NoPadding);
                TextRenderer.DrawText(g, "AI 逆合成 · 课程对齐实验设计", subFont, new Point(P(106), P(70)), Color.FromArgb(138, 158, 186), TextFormatFlags.NoPadding);
                TextRenderer.DrawText(g, _status, statusFont, new Point(P(37), P(140)),
                    _isError ? Color.FromArgb(248, 149, 149) : Color.FromArgb(203, 217, 236), TextFormatFlags.NoPadding);

                Rectangle hintRect = new Rectangle(P(36), P(222), P(488), P(40));
                TextRenderer.DrawText(g, _hint, hintFont, hintRect, Color.FromArgb(122, 142, 170),
                    TextFormatFlags.WordBreak | TextFormatFlags.Top | TextFormatFlags.Left);
            }

            // 进度条
            Rectangle track = new Rectangle(P(36), P(176), P(488), P(6));
            using (GraphicsPath tp = RoundedRect(track, P(3)))
            using (SolidBrush tb = new SolidBrush(Color.FromArgb(28, 43, 68)))
            {
                g.FillPath(tb, tp);
            }

            float pct = _shownPct;
            if (pct > 0.5f)
            {
                int w = (int)(P(488) * Math.Min(1f, pct / 100f));
                if (w > P(6))
                {
                    Rectangle fill = new Rectangle(P(36), P(176), w, P(6));
                    using (GraphicsPath fp = RoundedRect(fill, P(3)))
                    using (LinearGradientBrush fb = new LinearGradientBrush(new Rectangle(P(36), P(176), Math.Max(P(12), w), P(6)),
                        Color.FromArgb(34, 211, 238), Color.FromArgb(52, 211, 153), 0f))
                    {
                        g.FillPath(fb, fp);
                    }
                }
            }
            else if (!_isError)
            {
                // 不确定态：跑马灯
                int offset = (Environment.TickCount / 12) % 760 - 240;
                Rectangle seg = new Rectangle(P(36 + offset), P(176), P(180), P(6));
                Rectangle clip = Rectangle.Intersect(seg, new Rectangle(P(36), P(176), P(488), P(6)));
                if (clip.Width > 2)
                {
                    using (GraphicsPath sp = RoundedRect(clip, P(3)))
                    using (LinearGradientBrush sb = new LinearGradientBrush(new Rectangle(clip.X, clip.Y, Math.Max(P(12), clip.Width), P(6)),
                        Color.FromArgb(34, 211, 238), Color.FromArgb(52, 211, 153), 0f))
                    {
                        g.FillPath(sb, sp);
                    }
                }
            }
        }

        private static int P(int value)
        {
            return Ui.Px(value);
        }

        private static GraphicsPath RoundedRect(Rectangle bounds, int radius)
        {
            GraphicsPath path = new GraphicsPath();
            int d = radius * 2;
            if (d <= 0 || bounds.Width <= d || bounds.Height <= d)
            {
                path.AddRectangle(bounds);
                return path;
            }
            path.AddArc(bounds.X, bounds.Y, d, d, 180, 90);
            path.AddArc(bounds.Right - d, bounds.Y, d, d, 270, 90);
            path.AddArc(bounds.Right - d, bounds.Bottom - d, d, d, 0, 90);
            path.AddArc(bounds.X, bounds.Bottom - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        protected override void OnShown(EventArgs e)
        {
            base.OnShown(e);
            using (GraphicsPath path = RoundedRect(new Rectangle(0, 0, ClientSize.Width, ClientSize.Height), P(14)))
            {
                Region = new Region(path);
            }
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            if (e.KeyCode == Keys.Escape) CancelBoot();
        }
    }
}
