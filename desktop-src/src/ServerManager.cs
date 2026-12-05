using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Text;
using System.Threading;

namespace OrgChemBuddy
{
    /// <summary>本地 FastAPI/uvicorn 服务的健康检查、启动、停止与日志读取。</summary>
    internal static class ServerManager
    {
        private static StreamWriter _logWriter;
        private static readonly object LogLock = new object();

        internal static bool HealthOk(string baseUrl, int timeoutMs)
        {
            HttpWebResponse response = null;
            try
            {
                HttpWebRequest request = (HttpWebRequest)WebRequest.Create(baseUrl + "/health");
                request.Proxy = null;
                request.Timeout = timeoutMs;
                request.ReadWriteTimeout = timeoutMs;
                request.KeepAlive = false;
                response = (HttpWebResponse)request.GetResponse();
                return (int)response.StatusCode == 200;
            }
            catch { return false; }
            finally { if (response != null) { try { response.Close(); } catch { } } }
        }

        /// <summary>端口是否已被任何程序占用。</summary>
        internal static bool PortInUse(int port)
        {
            try
            {
                using (System.Net.Sockets.TcpClient client = new System.Net.Sockets.TcpClient())
                {
                    IAsyncResult ar = client.BeginConnect("127.0.0.1", port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(600)) return false;
                    client.EndConnect(ar);
                    return true;
                }
            }
            catch { return false; }
        }

        /// <summary>该端口上跑的到底是不是本程序的（避免误连到别的占用 8000 的服务）。</summary>
        internal static bool IsOurApp(string baseUrl)
        {
            string json = HttpGet(baseUrl + "/api/settings", 3000);
            if (json == null) return false;
            return json.IndexOf("\"knowledge_base\"", StringComparison.Ordinal) >= 0
                && json.IndexOf("\"llm\"", StringComparison.Ordinal) >= 0;
        }

        internal static string HttpGet(string url, int timeoutMs)
        {
            HttpWebResponse response = null;
            try
            {
                HttpWebRequest request = (HttpWebRequest)WebRequest.Create(url);
                request.Proxy = null;
                request.Timeout = timeoutMs;
                request.ReadWriteTimeout = timeoutMs;
                request.KeepAlive = false;
                request.Headers.Add("Accept", "application/json");
                response = (HttpWebResponse)request.GetResponse();
                using (Stream stream = response.GetResponseStream())
                using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
                {
                    return reader.ReadToEnd();
                }
            }
            catch { return null; }
            finally { if (response != null) { try { response.Close(); } catch { } } }
        }

        /// <summary>启动 python -m uvicorn（无控制台窗口），输出写入 retro-agent\server.log。</summary>
        internal static Process StartServer(AppPaths paths)
        {
            OpenLog(paths.LogPath);
            WriteLog("===== desktop app 启动服务 " + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + " =====");
            WriteLog("python: " + paths.PythonExe);
            WriteLog("workdir: " + paths.AgentDir);
            WriteLog("port: " + paths.Port.ToString());

            ProcessStartInfo psi = new ProcessStartInfo();
            psi.FileName = paths.PythonExe;
            psi.Arguments = "-m uvicorn agent_api:app --host 127.0.0.1 --port " + paths.Port.ToString();
            psi.WorkingDirectory = paths.AgentDir;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
            psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";

            Process process = new Process();
            process.StartInfo = psi;
            process.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) WriteLog(e.Data); };
            process.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { if (e.Data != null) WriteLog(e.Data); };
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            return process;
        }

        internal static void Stop(Process process)
        {
            if (process == null) return;
            try
            {
                if (!process.HasExited)
                {
                    WriteLog("===== desktop app 停止服务 =====");
                    try
                    {
                        ProcessStartInfo psi = new ProcessStartInfo("taskkill", "/PID " + process.Id.ToString() + " /T /F");
                        psi.UseShellExecute = false;
                        psi.CreateNoWindow = true;
                        psi.RedirectStandardOutput = true;
                        psi.RedirectStandardError = true;
                        Process killer = Process.Start(psi);
                        if (killer != null)
                        {
                            killer.StandardOutput.ReadToEnd();
                            killer.WaitForExit(5000);
                        }
                    }
                    catch
                    {
                        try { process.Kill(); } catch { }
                    }
                    try { process.WaitForExit(5000); } catch { }
                }
            }
            catch { }
            finally
            {
                try { process.Dispose(); } catch { }
                CloseLog();
            }
        }

        private static void OpenLog(string path)
        {
            lock (LogLock)
            {
                try
                {
                    FileStream stream = new FileStream(path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite);
                    _logWriter = new StreamWriter(stream, new UTF8Encoding(false));
                    _logWriter.AutoFlush = true;
                }
                catch { _logWriter = null; }
            }
        }

        private static void WriteLog(string line)
        {
            lock (LogLock)
            {
                if (_logWriter == null) return;
                try { _logWriter.WriteLine(line); }
                catch { }
            }
        }

        private static void CloseLog()
        {
            lock (LogLock)
            {
                if (_logWriter == null) return;
                try { _logWriter.Flush(); _logWriter.Dispose(); } catch { }
                _logWriter = null;
            }
        }

        internal static string Tail(string path, int maxLines)
        {
            try
            {
                if (!File.Exists(path)) return "";
                FileStream stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
                using (stream)
                using (StreamReader reader = new StreamReader(stream, Encoding.UTF8))
                {
                    string all = reader.ReadToEnd();
                    string[] lines = all.Replace("\r\n", "\n").Split('\n');
                    int start = Math.Max(0, lines.Length - maxLines);
                    StringBuilder sb = new StringBuilder();
                    for (int i = start; i < lines.Length; i++)
                    {
                        if (lines[i].Length == 0) continue;
                        sb.AppendLine(lines[i]);
                    }
                    return sb.ToString();
                }
            }
            catch { return ""; }
        }

        internal static void OpenLogFile(AppPaths paths)
        {
            try
            {
                if (File.Exists(paths.LogPath)) Process.Start("notepad.exe", "\"" + paths.LogPath + "\"");
                else System.Windows.Forms.MessageBox.Show("还没有日志文件（服务尚未启动过）。", Program.AppTitle,
                    System.Windows.Forms.MessageBoxButtons.OK, System.Windows.Forms.MessageBoxIcon.Information);
            }
            catch { }
        }

        internal static bool ApiKeyConfigured(AppPaths paths)
        {
            string json = HttpGet(paths.BaseUrl + "/api/settings", 4000);
            if (json == null) return true; // 读不到就别打扰用户
            string compact = json.Replace(" ", "").Replace("\r", "").Replace("\n", "").Replace("\t", "");
            return compact.IndexOf("\"api_key_set\":true", StringComparison.Ordinal) >= 0;
        }
    }
}
