using System;
using System.Drawing;
using System.Windows.Forms;

namespace OrgChemBuddy
{
    /// <summary>按当前显示缩放（96dpi 为基准）换算像素，保证 125%/150% 缩放下界面比例正确。</summary>
    internal static class Ui
    {
        private static float _scale = -1f;

        /// <summary>在窗口句柄创建后调用：用该窗口所在显示器的真实 DPI 计算缩放。</summary>
        internal static void InitFromWindow(Control control)
        {
            try
            {
                int dpi = control.DeviceDpi;
                if (dpi > 0) _scale = dpi / 96f;
            }
            catch { }
            if (_scale <= 0) _scale = 1f;
            if (_scale < 1f) _scale = 1f;
            if (_scale > 3f) _scale = 3f;
        }

        internal static float Scale
        {
            get
            {
                if (_scale > 0) return _scale;
                float s = 1f;
                try
                {
                    using (Graphics g = Graphics.FromHwnd(IntPtr.Zero)) s = g.DpiX / 96f;
                }
                catch { s = 1f; }
                if (s < 1f) s = 1f;
                if (s > 3f) s = 3f;
                _scale = s;
                return s;
            }
        }

        internal static int Px(int value)
        {
            return (int)Math.Round(value * Scale);
        }

        internal static Size Sz(int width, int height)
        {
            return new Size(Px(width), Px(height));
        }
    }
}
