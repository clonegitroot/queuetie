using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading.Tasks;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

internal sealed class Workstation : Form
{
    static readonly Color Ink = Color.FromArgb(21, 28, 23);
    static readonly Color Panel = Color.FromArgb(30, 40, 33);
    static readonly Color TextColor = Color.FromArgb(237, 243, 234);
    static readonly Color Muted = Color.FromArgb(174, 193, 179);
    static readonly Color Accent = Color.FromArgb(197, 237, 163);
    readonly string suite = AppDomain.CurrentDomain.BaseDirectory;
    readonly string support = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "queuetie");
    readonly string dashboard = "http://127.0.0.1:" + (Environment.GetEnvironmentVariable("QUEUETIE_PORT") ?? "8765");
    readonly string stopKey = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
    readonly Label status = new Label(), blenderPath = new Label();
    readonly Button open, toggle, choose, log, chooseQueue, queueBackup;
    readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval = 1200 };
    readonly EventWaitHandle reopen;
    readonly object logLock = new object();
    const string StartupKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    const string StartupName = "queuetie";
    readonly NotifyIcon tray;
    readonly ContextMenuStrip trayMenu;
    readonly ToolStripMenuItem trayDashboard, trayStartup;
    string StartupCommand { get { return "\"" + Application.ExecutablePath + "\" --background"; } }
    readonly bool background;
    Process manager;
    string blender;
    bool online, busy, copying, refreshing, closeAfterStop, ownedReady;
    DateTime starting;
    string issue;
    string LogPath { get { return Path.Combine(support, "manager.log"); } }
    string QueuePreference { get { return Path.Combine(support, "queue-folder.txt"); } }
    string QueueFolder
    {
        get
        {
            var configured = Environment.GetEnvironmentVariable("QUEUETIE_DATA");
            if (!String.IsNullOrEmpty(configured)) return configured;
            if (File.Exists(QueuePreference))
            {
                var saved = File.ReadAllText(QueuePreference).Trim();
                if (Path.IsPathRooted(saved)) return saved;
            }
            return Path.Combine(support, "Queue");
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 0 || (args.Length == 1 && (args[0] == "--background" || args[0] == "--startup-check")))
        {
            var port = Environment.GetEnvironmentVariable("QUEUETIE_PORT") ?? "8765";
            int parsed;
            if (!Int32.TryParse(port, out parsed) || parsed < 1 || parsed > 65535) return 2;
            var name = @"Local\queuetie.Workstation." + parsed;
            bool first;
            using (var mutex = new Mutex(true, name, out first))
            using (var reopen = new EventWaitHandle(false, EventResetMode.AutoReset, name + ".reopen"))
            {
                bool acquired = first;
                if (!acquired) {
                    try { acquired = mutex.WaitOne(0); }
                    catch (AbandonedMutexException) { acquired = true; }
                }
                if (!acquired) {
                    if (args.Length == 0) reopen.Set();
                    return 0;
                }
                try { return Run(args, reopen); }
                finally { mutex.ReleaseMutex(); }
            }
        }
        return Run(args, null);
    }

    static int Run(string[] args, EventWaitHandle reopen)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new Workstation(args.Length == 1 && args[0] == "--background", reopen))
        {
            if (args.Length == 2 && args[0] == "--preview")
            {
                app.Show();
                Application.DoEvents();
                using (var image = new Bitmap(app.Width, app.Height))
                {
                    app.DrawToBitmap(image, new Rectangle(0, 0, app.Width, app.Height));
                    image.Save(args[1], System.Drawing.Imaging.ImageFormat.Png);
                }
                return 0;
            }
            if (args.Length == 3 && args[0] == "--queue-copy-check")
            {
                var source = Environment.GetEnvironmentVariable("QUEUETIE_DATA");
                if (String.IsNullOrEmpty(source) || !Path.IsPathRooted(source)) return 2;
                try {
                    app.CopyQueue(source, args[1]);
                    app.CopyQueue(args[1], args[2]);
                    return 0;
                } catch (Exception ex) {
                    Directory.CreateDirectory(app.support);
                    File.AppendAllText(app.LogPath, ex + Environment.NewLine);
                    return 1;
                }
            }
            if (args.Length == 1 && args[0] == "--startup-check")
            {
                int result = 1;
                app.Shown += async delegate {
                    try {
                        app.Start();
                        var timer = Stopwatch.StartNew();
                        while (!app.online && app.manager != null && timer.Elapsed < TimeSpan.FromSeconds(60))
                            await Task.Delay(250);
                        if (app.manager != null && app.online && app.ownedReady) {
                            app.Close();
                            var keptRunning = !app.Visible && !app.manager.HasExited && app.tray.Visible;
                            var original = app.manager.Id;
                            foreach (var duplicateArgs in new [] { "--background", "" }) {
                                using (var duplicate = Process.Start(new ProcessStartInfo(Application.ExecutablePath, duplicateArgs) {
                                    UseShellExecute = false
                                })) {
                                    var exited = await Task.Run(delegate { return duplicate.WaitForExit(5000); });
                                    if (!exited || duplicate.ExitCode != 0) throw new IOException("Repeated launch failed.");
                                }
                            }
                            await Task.Delay(1800);
                            var reopened = app.Visible && app.manager != null && app.manager.Id == original;
                            if (await app.Stop() && keptRunning && reopened) result = 0;
                        } else if (app.manager != null) {
                            await app.Stop();
                        }
                    } catch (Exception ex) {
                        File.AppendAllText(app.LogPath, ex + Environment.NewLine);
                    }
                    app.closeAfterStop = true;
                    app.Close();
                };
                Application.Run(app);
                return result;
            }
            Application.Run(app);
            return 0;
        }
    }

    Workstation(bool startInBackground, EventWaitHandle reopenSignal)
    {
        background = startInBackground;
        reopen = reopenSignal;
        Text = "queuetie";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        Font = new Font("Segoe UI", 10);
        BackColor = Ink;
        ForeColor = TextColor;
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(680, 410);
        MinimumSize = new Size(625, 450);

        var root = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(30, 22, 30, 17), ColumnCount = 1, RowCount = 6 };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 55));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 37));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 56));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 46));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 27));
        Controls.Add(root);

        var title = new Label { Text = "queuetie", Font = new Font("Segoe UI Semibold", 27), Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft };
        root.Controls.Add(title);
        status.AutoEllipsis = true;
        status.Dock = DockStyle.Fill;
        status.TextAlign = ContentAlignment.MiddleLeft;
        root.Controls.Add(status);

        var actions = Row();
        open = Action("Open dashboard", true, delegate { OpenTarget(dashboard); });
        toggle = Action("Start queuetie", false, async delegate { if (manager != null) await Stop(); else Start(); });
        actions.Controls.Add(open);
        actions.Controls.Add(toggle);
        root.Controls.Add(actions);

        var card = new TableLayoutPanel { Dock = DockStyle.Fill, BackColor = Panel, Padding = new Padding(16, 10, 12, 9), ColumnCount = 2, RowCount = 2, Margin = new Padding(0, 7, 0, 8) };
        card.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
        card.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
        card.RowStyles.Add(new RowStyle(SizeType.Absolute, 31));
        card.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        card.Controls.Add(new Label { Text = "Blender installation", Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleLeft }, 0, 0);
        blenderPath.Dock = DockStyle.Fill;
        blenderPath.AutoEllipsis = true;
        blenderPath.ForeColor = Muted;
        card.Controls.Add(blenderPath, 0, 1);
        choose = Action("Choose Blender…", false, delegate { PickBlender(); });
        card.Controls.Add(choose, 1, 0);
        card.SetRowSpan(choose, 2);
        root.Controls.Add(card);

        var links = Row();
        links.Controls.Add(Action("Blender extension", false, delegate { OpenTarget("explorer.exe", "/select,\"" + Path.Combine(suite, "Install in Blender.zip") + "\""); }));
        chooseQueue = Action("Choose Queue Folder…", false, delegate {
            try {
                using (var dialog = new FolderBrowserDialog { SelectedPath = QueueFolder, ShowNewFolderButton = true,
                           Description = "Choose a queue folder. Your existing queue stays where it is." })
                {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    Directory.CreateDirectory(support);
                    File.WriteAllText(QueuePreference, dialog.SelectedPath);
                    issue = null;
                }
            }
            catch (Exception ex) { issue = ex.Message; }
            UpdateControls();
        });
        links.Controls.Add(chooseQueue);
        queueBackup = Action("Queue Backup…", false, async delegate { await ShowQueueCopy(); });
        links.Controls.Add(queueBackup);
        log = Action("Open log", false, delegate { OpenTarget(LogPath); });
        links.Controls.Add(log);
        root.Controls.Add(links);
        root.Controls.Add(new Label { Text = "Manage jobs, workers, and shared folders from the dashboard.", ForeColor = Muted, Dock = DockStyle.Fill });
        blender = FindBlender();
        timer.Tick += async delegate {
            if (reopen != null && reopen.WaitOne(0)) ShowLauncher();
            await RefreshStatus();
        };
        trayMenu = new ContextMenuStrip();
        trayMenu.Items.Add("Show Queuetie", null, delegate { ShowLauncher(); });
        trayDashboard = (ToolStripMenuItem)trayMenu.Items.Add("Open Dashboard", null, delegate { OpenTarget(dashboard); });
        trayStartup = (ToolStripMenuItem)trayMenu.Items.Add("Start at login", null, delegate { ChangeStartup(); });
        trayMenu.Items.Add(new ToolStripSeparator());
        trayMenu.Items.Add("Quit Queuetie", null, async delegate {
            if (busy || copying) { ShowLauncher(); return; }
            if (await Stop()) { closeAfterStop = true; Close(); }
            else ShowLauncher();
        });
        trayMenu.Opening += delegate { RefreshStartup(); };
        tray = new NotifyIcon { Icon = Icon ?? SystemIcons.Application, Text = "queuetie", ContextMenuStrip = trayMenu };
        tray.DoubleClick += delegate { ShowLauncher(); };
        if (background) { ShowInTaskbar = false; Opacity = 0; }
        Shown += async delegate {
            tray.Visible = true;
            if (background) Hide();
            timer.Start();
            await RefreshStatus();
            if (background && !IsDisposed && !closeAfterStop && !online && manager == null) Start(false);
        };
        FormClosing += delegate(object sender, FormClosingEventArgs e) {
            if (closeAfterStop || e.CloseReason != CloseReason.UserClosing) return;
            e.Cancel = true;
            Hide();
        };
        UpdateControls();
    }

    void ShowLauncher()
    {
        ShowInTaskbar = true;
        Opacity = 1;
        Show();
        if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
        Activate();
    }

    void RefreshStartup()
    {
        try {
            using (var key = Registry.CurrentUser.OpenSubKey(StartupKey)) {
                trayStartup.Checked = key != null && String.Equals(key.GetValue(StartupName) as string, StartupCommand,
                                                                    StringComparison.OrdinalIgnoreCase);
            }
            trayStartup.Enabled = true;
        }
        catch (Exception ex) { issue = ex.Message; trayStartup.Enabled = false; UpdateControls(); }
    }

    void ChangeStartup()
    {
        try {
            using (var key = Registry.CurrentUser.CreateSubKey(StartupKey)) {
                if (trayStartup.Checked) key.DeleteValue(StartupName, false);
                else key.SetValue(StartupName, StartupCommand);
            }
            RefreshStartup();
        }
        catch (Exception ex) { issue = ex.Message; ShowLauncher(); UpdateControls(); }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) {
            if (tray != null) { tray.Visible = false; tray.Dispose(); }
            if (trayMenu != null) trayMenu.Dispose();
            timer.Dispose();
        }
        base.Dispose(disposing);
    }

    static FlowLayoutPanel Row()
    {
        return new FlowLayoutPanel { Dock = DockStyle.Fill, WrapContents = false, Margin = Padding.Empty, Padding = Padding.Empty };
    }

    static Button Action(string label, bool primary, EventHandler click)
    {
        var button = new Button { Text = label, AutoSize = true, Height = 36, Padding = new Padding(11, 0, 11, 0), Margin = new Padding(0, 4, 9, 4), FlatStyle = FlatStyle.Flat, BackColor = primary ? Accent : Panel, ForeColor = primary ? Ink : TextColor, UseVisualStyleBackColor = false };
        button.FlatAppearance.BorderColor = primary ? Accent : Color.FromArgb(66, 87, 72);
        button.Click += click;
        return button;
    }

    string FindBlender()
    {
        var configured = Environment.GetEnvironmentVariable("QUEUETIE_BLENDER");
        if (File.Exists(configured)) return configured;
        var preference = Path.Combine(support, "blender-path.txt");
        if (File.Exists(preference))
        {
            configured = File.ReadAllText(preference).Trim();
            if (File.Exists(configured)) return configured;
        }
        var folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Blender Foundation");
        return Directory.Exists(folder) ? Directory.GetDirectories(folder, "Blender*").OrderByDescending(x => Directory.GetLastWriteTimeUtc(x)).Select(x => Path.Combine(x, "blender.exe")).FirstOrDefault(File.Exists) : null;
    }

    void PickBlender()
    {
        using (var picker = new OpenFileDialog { Title = "Choose Blender", Filter = "Blender executable|blender.exe", CheckFileExists = true })
        {
            if (picker.ShowDialog(this) != DialogResult.OK) return;
            try
            {
                Directory.CreateDirectory(support);
                File.WriteAllText(Path.Combine(support, "blender-path.txt"), picker.FileName);
                blender = picker.FileName;
                issue = null;
            }
            catch (IOException ex) { issue = ex.Message; }
        }
        UpdateControls();
    }

    void Start(bool allowPicker = true)
    {
        if (copying || busy || online || manager != null) return;
        if (blender == null) {
            if (allowPicker) PickBlender();
            if (blender == null) {
                if (!allowPicker) { issue = "Open Queuetie to choose Blender."; UpdateControls(); }
                return;
            }
        }
        try
        {
            Directory.CreateDirectory(support);
            var script = Path.Combine(suite, "Runtime", "manager_start.py");
            if (!File.Exists(script)) throw new FileNotFoundException("The queuetie runtime is missing. Run setup again.", script);
            File.WriteAllText(LogPath, "Starting Blender: " + blender + Environment.NewLine);
            ownedReady = false;
            var options = new ProcessStartInfo(blender, "--background --factory-startup --disable-autoexec --python-exit-code 1 --python \"" + script + "\"") {
                CreateNoWindow = true, UseShellExecute = false, RedirectStandardOutput = true, RedirectStandardError = true, WorkingDirectory = suite
            };
            options.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
            options.EnvironmentVariables["QUEUETIE_NO_BROWSER"] = "1";
            options.EnvironmentVariables["QUEUETIE_DESKTOP_STOP_KEY"] = stopKey;
            options.EnvironmentVariables["QUEUETIE_DATA"] = QueueFolder;
            manager = new Process { StartInfo = options };
            manager.OutputDataReceived += Record;
            manager.ErrorDataReceived += Record;
            manager.Start();
            manager.BeginOutputReadLine();
            manager.BeginErrorReadLine();
            starting = DateTime.UtcNow;
            issue = null;
        }
        catch (Exception ex) { issue = ex.Message; if (manager != null) manager.Dispose(); manager = null; }
        UpdateControls();
    }

    async Task ShowQueueCopy()
    {
        if (copying || busy || online || manager != null) return;
        using (var menu = new ContextMenuStrip())
        {
            var selected = new TaskCompletionSource<bool?>(TaskCreationOptions.RunContinuationsAsynchronously);
            menu.Items.Add("Back up queue…", null, delegate { selected.TrySetResult(false); });
            menu.Items.Add("Restore from backup…", null, delegate { selected.TrySetResult(true); });
            menu.Closed += delegate {
                BeginInvoke(new Action(delegate { selected.TrySetResult(null); }));
            };
            menu.Show(queueBackup, new Point(0, queueBackup.Height));
            var restore = await selected.Task;
            if (!restore.HasValue || online || manager != null || busy) return;
            await ChooseQueueCopy(restore.Value);
        }
    }

    async Task ChooseQueueCopy(bool restoring)
    {
        if (blender == null) { PickBlender(); if (blender == null) return; }
        var source = QueueFolder;
        if (restoring)
        {
            using (var backup = new FolderBrowserDialog {
                Description = "Choose a stopped queuetie backup.", ShowNewFolderButton = false
            })
            {
                if (backup.ShowDialog(this) != DialogResult.OK) return;
                source = backup.SelectedPath;
            }
        }

        string destination;
        using (var target = new SaveFileDialog {
            Title = restoring ? "Restore queue to a new folder" : "Back up queue to a new folder",
            InitialDirectory = Path.GetDirectoryName(source),
            FileName = Path.GetFileName(source) + (restoring ? " Restored" : " Backup"),
            AddExtension = false, OverwritePrompt = false
        })
        {
            if (target.ShowDialog(this) != DialogResult.OK) return;
            destination = target.FileName;
        }

        copying = true;
        UpdateControls();
        try
        {
            await Task.Run(delegate { CopyQueue(source, destination); });
            if (restoring && String.IsNullOrEmpty(Environment.GetEnvironmentVariable("QUEUETIE_DATA")))
            {
                Directory.CreateDirectory(support);
                var pending = Path.Combine(support, "queue-folder-" + Guid.NewGuid().ToString("N") + ".tmp");
                try
                {
                    File.WriteAllText(pending, destination);
                    if (File.Exists(QueuePreference)) File.Replace(pending, QueuePreference, null);
                    else File.Move(pending, QueuePreference);
                }
                finally { File.Delete(pending); }
                issue = "Restored queue selected. Start queuetie to open it.";
            }
            else issue = (restoring ? "Restored copy: " : "Backup saved: ") + destination;
        }
        catch (Exception ex) { issue = ex.Message; }
        finally { copying = false; UpdateControls(); }
    }

    void CopyQueue(string source, string destination)
    {
        if (blender == null) throw new InvalidOperationException("Choose Blender before copying a queue.");
        var script = Path.Combine(suite, "Runtime", "queue_copy.py");
        if (!File.Exists(script)) throw new FileNotFoundException("The queue backup tool is missing. Run setup again.", script);
        var options = new ProcessStartInfo(blender,
            "--background --factory-startup --disable-autoexec --python-exit-code 1 --python \"" + script + "\"") {
            CreateNoWindow = true, UseShellExecute = false, RedirectStandardError = true, WorkingDirectory = suite
        };
        options.EnvironmentVariables["QUEUETIE_COPY_SOURCE"] = source;
        options.EnvironmentVariables["QUEUETIE_COPY_DESTINATION"] = destination;
        options.EnvironmentVariables["PYTHONDONTWRITEBYTECODE"] = "1";
        using (var child = Process.Start(options))
        {
            var errors = child.StandardError.ReadToEnd();
            child.WaitForExit();
            if (child.ExitCode != 0)
            {
                const string prefix = "Queue copy: ";
                var detail = errors.Split('\n').FirstOrDefault(line => line.StartsWith(prefix));
                throw new IOException(detail == null ? "The queue copy failed." : detail.Substring(prefix.Length).Trim());
            }
        }
    }

    void Record(object sender, DataReceivedEventArgs entry)
    {
        if (entry.Data == null) return;
        try { lock (logLock) File.AppendAllText(LogPath, entry.Data + Environment.NewLine, Encoding.UTF8); }
        catch (IOException) { }
    }

    async Task RefreshStatus()
    {
        if (refreshing || busy) return;
        refreshing = true;
        if (manager != null && manager.HasExited)
        {
            issue = manager.ExitCode == 0 ? null : "queuetie stopped. Open the log for details.";
            manager.Dispose();
            manager = null;
        }
        try
        {
            var current = manager;
            var ready = await Task.Run(delegate {
                try {
                    var health = Send("/health", false, true);
                    return health.Contains("\"ready\": true") || health.Contains("\"ready\": false");
                }
                catch (WebException) { return false; }
            });
            if (manager == current && !busy)
            {
                online = ready;
                if (ready) { if (manager != null) ownedReady = true; issue = null; }
                if (manager != null && !ready && !ownedReady && DateTime.UtcNow - starting > TimeSpan.FromSeconds(30))
                    issue = "Startup has not responded. Open the log or cancel and try again.";
            }
        }
        catch (IOException ex) { issue = ex.Message; }
        finally
        {
            refreshing = false;
            if (!IsDisposed) UpdateControls();
        }
    }

    void StopLaunchingTree(Process current)
    {
        if (current.HasExited) return;
        var options = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "taskkill.exe"),
                                           "/F /T /PID " + current.Id) {
            UseShellExecute = false, CreateNoWindow = true
        };
        using (var kill = Process.Start(options)) { kill.WaitForExit(3000); }
    }

    async Task<bool> Stop()
    {
        var current = manager;
        if (current == null) return true;
        busy = true;
        UpdateControls();
        bool cancelStartup = !ownedReady;
        bool stopped = false;
        try
        {
            stopped = await Task.Run(delegate {
                for (int attempt = 0; attempt < 3; attempt++)
                {
                    if (current.HasExited) return true;
                    try
                    {
                        Send("/desktop-stop", true);
                        return current.WaitForExit(20000);
                    }
                    catch (WebException) { }
                    catch (IOException) { }
                    if (current.WaitForExit(500)) return true;
                }
                if (cancelStartup) StopLaunchingTree(current);
                return current.WaitForExit(20000);
            });
        }
        catch (System.ComponentModel.Win32Exception ex) { issue = ex.Message; }
        if (stopped) { manager = null; current.Dispose(); online = false; issue = null; }
        else issue = "Still waiting for the manager to exit. Check the log and retry Quit.";
        busy = false;
        UpdateControls();
        return stopped;
    }

    string Send(string endpoint, bool post, bool allowBusy = false)
    {
        var request = (HttpWebRequest)WebRequest.Create(dashboard + endpoint);
        request.Proxy = null;
        request.Timeout = 1400;
        request.ReadWriteTimeout = 1400;
        if (post) { request.Method = "POST"; request.ContentLength = 0; request.Headers["X-Queuetie-Desktop-Key"] = stopKey; }
        WebResponse response;
        try { response = request.GetResponse(); }
        catch (WebException ex) {
            var http = ex.Response as HttpWebResponse;
            if (!allowBusy || http == null || http.StatusCode != HttpStatusCode.ServiceUnavailable) {
                if (ex.Response != null) ex.Response.Close();
                throw;
            }
            response = http;
        }
        using (response)
        using (var reader = new StreamReader(response.GetResponseStream())) return reader.ReadToEnd();
    }

    void OpenTarget(string target, string args = "")
    {
        try { Process.Start(new ProcessStartInfo(target, args) { UseShellExecute = true }); }
        catch (Exception ex) { issue = ex.Message; UpdateControls(); }
    }

    void UpdateControls()
    {
        status.Text = copying ? "Copying queue…" : busy ? "Stopping queuetie…" : issue ?? (online ? "●  Dashboard online" : manager != null ? "Starting queuetie…" : "○  queuetie is stopped");
        status.ForeColor = online && issue == null ? Accent : Muted;
        blenderPath.Text = blender ?? "Choose blender.exe to get started.";
        open.Enabled = online;
        trayDashboard.Enabled = online;
        toggle.Text = manager == null ? "Start queuetie" : ownedReady ? "Stop queuetie" : "Cancel startup";
        toggle.Enabled = !busy && !copying && (manager != null || !online);
        choose.Enabled = manager == null && !copying;
        queueBackup.Enabled = manager == null && !online && !busy && !copying;
        chooseQueue.Enabled = queueBackup.Enabled
            && String.IsNullOrEmpty(Environment.GetEnvironmentVariable("QUEUETIE_DATA"));
        log.Enabled = File.Exists(LogPath);
    }
}
