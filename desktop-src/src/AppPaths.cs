using System;
using System.Collections.Generic;
using System.IO;
using System.Windows.Forms;

namespace OrgChemBuddy
{
    /// <summary>定位程序目录、Python 运行时、日志与数据目录。</summary>
    internal sealed class AppPaths
    {
        internal string Root;
        internal string AgentDir;
        internal string PythonExe;
        internal string LogPath;
        internal string BaseUrl;
        internal int Port = DefaultPort;

        internal const int DefaultPort = 8000;
        internal const int MaxPortProbe = 8020;

        internal void UsePort(int port)
        {
            Port = port;
            BaseUrl = "http://127.0.0.1:" + port.ToString();
        }

        private static string _dataDir;
        internal static string DataDirNote = "";

        /// <summary>可写数据目录（窗口位置、WebView2 缓存、内部 loader）。
        /// 优先 %LOCALAPPDATA%，被策略/权限挡住时退回程序目录旁的 desktop-data，再退回临时目录。</summary>
        internal static string DataDir
        {
            get
            {
                if (_dataDir != null) return _dataDir;

                List<string> candidates = new List<string>();
                try
                {
                    string lad = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                    if (!string.IsNullOrEmpty(lad)) candidates.Add(Path.Combine(lad, "OrgChemBuddy"));
                }
                catch { }
                try
                {
                    string exeDir = Path.GetDirectoryName(Application.ExecutablePath);
                    if (!string.IsNullOrEmpty(exeDir)) candidates.Add(Path.Combine(exeDir, "desktop-data"));
                }
                catch { }
                try { candidates.Add(Path.Combine(Path.GetTempPath(), "OrgChemBuddy")); }
                catch { }

                foreach (string c in candidates)
                {
                    if (IsWritable(c)) { _dataDir = c; return c; }
                }

                _dataDir = Path.GetTempPath();
                return _dataDir;
            }
        }

        private static bool IsWritable(string dir)
        {
            try
            {
                Directory.CreateDirectory(dir);
                string probe = Path.Combine(dir, ".write-probe-" + Guid.NewGuid().ToString("N"));
                File.WriteAllText(probe, "ok");
                File.Delete(probe);
                return true;
            }
            catch (Exception ex)
            {
                DataDirNote = (DataDirNote.Length == 0 ? "" : DataDirNote + " | ") + dir + " -> " + ex.GetType().Name + ": " + ex.Message;
                return false;
            }
        }

        internal static AppPaths Locate(string overrideRoot, out string error)
        {
            error = null;

            List<string> candidates = new List<string>();
            if (!string.IsNullOrEmpty(overrideRoot)) candidates.Add(overrideRoot);

            string exeDir = null;
            try { exeDir = Path.GetDirectoryName(Application.ExecutablePath); }
            catch { }

            if (!string.IsNullOrEmpty(exeDir))
            {
                candidates.Add(exeDir);
                AddParent(candidates, exeDir);
                string up1 = SafeParent(exeDir);
                if (up1 != null) AddParent(candidates, up1);
            }

            string root = null;
            foreach (string c in candidates)
            {
                if (string.IsNullOrEmpty(c)) continue;
                try
                {
                    if (File.Exists(Path.Combine(c, "retro-agent", "agent_api.py")))
                    {
                        root = Path.GetFullPath(c);
                        break;
                    }
                }
                catch { }
            }

            if (root == null)
            {
                error = "找不到程序主目录。\n\n" +
                        "请把 OrgChemBuddy.exe 放回 OrgChemBuddy 文件夹里（与 retro-agent、runtime、SimpRetro4Learn 同级），再双击运行。\n\n" +
                        "也可以在桌面快捷键的“起始位置”里填上该文件夹。";
                return null;
            }

            AppPaths p = new AppPaths();
            p.Root = root;
            p.AgentDir = Path.Combine(root, "retro-agent");
            p.LogPath = Path.Combine(p.AgentDir, "server.log");
            p.UsePort(DefaultPort);

            string[] pythons = new string[] {
                Path.Combine(root, ".venv", "Scripts", "python.exe"),
                Path.Combine(root, "runtime", "python", "python.exe"),
                Path.Combine(root, "runtime", "python.exe")
            };
            foreach (string py in pythons)
            {
                try
                {
                    if (File.Exists(py)) { p.PythonExe = py; break; }
                }
                catch { }
            }

            if (p.PythonExe == null)
            {
                error = "找不到内置 Python 运行时（runtime\\python\\python.exe）。\n\n" +
                        "请确认压缩包已完整解压（不要只复制 exe），或重新解压安装包。";
                return null;
            }
            return p;
        }

        private static void AddParent(List<string> list, string dir)
        {
            string parent = SafeParent(dir);
            if (parent != null) list.Add(parent);
        }

        private static string SafeParent(string dir)
        {
            try
            {
                DirectoryInfo di = new DirectoryInfo(dir);
                if (di.Parent == null) return null;
                return di.Parent.FullName;
            }
            catch { return null; }
        }

        internal string ReadVersion()
        {
            try
            {
                string f = Path.Combine(Root, "VERSION.txt");
                if (!File.Exists(f)) f = Path.Combine(Root, "首次使用说明.txt");
                if (!File.Exists(f)) return "";
                string[] lines = File.ReadAllLines(f, System.Text.Encoding.UTF8);
                foreach (string raw in lines)
                {
                    string line = raw.Trim();
                    if (line.Length == 0) continue;
                    if (line.StartsWith("OrgChemBuddy")) return line;
                    if (line.StartsWith("版本")) return line;
                }
                return lines.Length > 0 ? lines[0].Trim() : "";
            }
            catch { return ""; }
        }
    }
}
