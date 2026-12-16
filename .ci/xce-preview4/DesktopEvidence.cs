using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security.Principal;

namespace BcmBrowserQa
{
    public sealed class BrowserState
    {
        public int Processes;
        public int VisibleWindows;
        public int ExpectedVisibleTitles;
    }

    public static class Native
    {
        private const uint AssocIsProtocol = 0x1000;
        private const uint AssocStrExecutable = 2;
        private const uint QueryLimitedInformation = 0x1000;
        private const uint TokenQuery = 0x0008;
        private const uint DesktopReadObjects = 0x0001;
        private const int WtsConnectState = 8;
        private const int UoiName = 2;
        private delegate bool EnumWindow(IntPtr wnd, IntPtr param);

        [DllImport("wtsapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool WTSQuerySessionInformationW(IntPtr server, int sessionId, int infoClass, out IntPtr buffer, out uint bytes);
        [DllImport("wtsapi32.dll")] static extern void WTSFreeMemory(IntPtr buffer);
        [DllImport("user32.dll", SetLastError=true)]
        static extern IntPtr OpenInputDesktop(uint flags, bool inherit, uint access);
        [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr desktop);
        [DllImport("user32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool GetUserObjectInformationW(IntPtr obj, int index, StringBuilder value, uint bytes, out uint needed);
        [DllImport("user32.dll")] static extern IntPtr GetShellWindow();
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr wnd, out uint pid);
        [DllImport("user32.dll")] static extern bool EnumWindows(EnumWindow callback, IntPtr param);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr wnd);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr wnd);
        [DllImport("user32.dll", CharSet=CharSet.Unicode)]
        static extern int GetWindowTextW(IntPtr wnd, StringBuilder text, int maxLength);
        [DllImport("shlwapi.dll", CharSet=CharSet.Unicode)]
        static extern int AssocQueryStringW(uint flags, uint str, string assoc, string extra, StringBuilder result, ref uint size);
        [DllImport("kernel32.dll", SetLastError=true)]
        static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
        [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
        [DllImport("advapi32.dll", SetLastError=true)]
        static extern bool OpenProcessToken(IntPtr handle, uint access, out IntPtr token);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern bool QueryFullProcessImageNameW(IntPtr handle, uint flags, StringBuilder text, ref uint count);
        [DllImport("shell32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
        static extern IntPtr CommandLineToArgvW(string commandLine, out int argc);
        [DllImport("kernel32.dll")] static extern IntPtr LocalFree(IntPtr buffer);

        public static string ProtocolHandler()
        {
            var chars = new StringBuilder(32768);
            uint count = (uint)chars.Capacity;
            int status = AssocQueryStringW(AssocIsProtocol, AssocStrExecutable, "http", null, chars, ref count);
            return status == 0 && count > 1 ? chars.ToString() : null;
        }

        public static bool OwnedImage(int pid, int session, string expectedFile, string sid)
        {
            try {
                using (var proc = Process.GetProcessById(pid)) {
                    if (proc.SessionId != session) return false;
                }
                IntPtr h = OpenProcess(QueryLimitedInformation, false, pid);
                if (h == IntPtr.Zero) return false;
                try {
                    var path = new StringBuilder(32768);
                    uint n = (uint)path.Capacity;
                    if (!QueryFullProcessImageNameW(h, 0, path, ref n)
                        || !String.Equals(path.ToString(), expectedFile, StringComparison.OrdinalIgnoreCase))
                        return false;
                    IntPtr token;
                    if (!OpenProcessToken(h, TokenQuery, out token)) return false;
                    try {
                        using (WindowsIdentity owner = new WindowsIdentity(token)) {
                            return owner.User != null && String.Equals(owner.User.Value, sid, StringComparison.Ordinal);
                        }
                    } finally { CloseHandle(token); }
                } finally { CloseHandle(h); }
            } catch (Exception) { return false; }
        }

        public static string Interactive(int session, string sid, string explorer)
        {
            if (!Environment.UserInteractive || session < 1) return "NotInteractiveProcess";
            IntPtr data;
            uint bytes;
            if (!WTSQuerySessionInformationW(IntPtr.Zero, session, WtsConnectState, out data, out bytes))
                return "SessionStateUnavailable";
            try {
                if (data == IntPtr.Zero || bytes < 4 || Marshal.ReadInt32(data) != 0)
                    return "SessionNotActive";
            } finally { if (data != IntPtr.Zero) WTSFreeMemory(data); }
            IntPtr desk = OpenInputDesktop(0, false, DesktopReadObjects);
            if (desk == IntPtr.Zero) return "InputDesktopUnavailable";
            try {
                var name = new StringBuilder(128);
                uint unused;
                if (!GetUserObjectInformationW(desk, UoiName, name, 256, out unused)
                    || !String.Equals(name.ToString(), "Default", StringComparison.OrdinalIgnoreCase))
                    return "DesktopNotUnlocked";
            } finally { CloseDesktop(desk); }
            IntPtr shell = GetShellWindow();
            uint p;
            if (shell == IntPtr.Zero || GetWindowThreadProcessId(shell, out p) == 0 || p == 0
                || !OwnedImage((int)p, session, explorer, sid))
                return "NoOwnedExplorerDesktop";
            return "ActiveOwnedExplorerDesktop";
        }

        public static BrowserState Probe(string browser, string sid, int session, string title)
        {
            var result = new BrowserState();
            var ids = new HashSet<int>();
            foreach (var proc in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(browser))) {
                using (proc) {
                    if (OwnedImage(proc.Id, session, browser, sid)) ids.Add(proc.Id);
                }
            }
            result.Processes = ids.Count;
            EnumWindows((hwnd, _) => {
                uint id;
                if (GetWindowThreadProcessId(hwnd, out id) == 0 || !ids.Contains((int)id)
                    || !IsWindowVisible(hwnd) || IsIconic(hwnd)) return true;
                result.VisibleWindows++;
                var caption = new StringBuilder(1024);
                if (GetWindowTextW(hwnd, caption, caption.Capacity) > 0) {
                    string s = caption.ToString().Trim();
                    if (s.Equals(title, StringComparison.Ordinal)
                        || s.StartsWith(title+" - ", StringComparison.Ordinal)
                        || s.StartsWith(title+" \u2014 ", StringComparison.Ordinal)
                        || s.StartsWith(title+" \u2013 ", StringComparison.Ordinal))
                        result.ExpectedVisibleTitles++;
                }
                // Do not return actual window title, URI, command line or PID.
                return true;
            }, IntPtr.Zero);
            return result;
        }

        public static string[] Args(string args)
        {
            int count;
            IntPtr p = CommandLineToArgvW("app.exe " + args, out count);
            if (p == IntPtr.Zero || count < 1) throw new InvalidOperationException("Shortcut arguments unavailable");
            try {
                var result = new string[count-1];
                for (int i=1; i<count; ++i)
                    result[i-1] = Marshal.PtrToStringUni(Marshal.ReadIntPtr(p, i*IntPtr.Size));
                return result;
            } finally { LocalFree(p); }
        }
    }
}
