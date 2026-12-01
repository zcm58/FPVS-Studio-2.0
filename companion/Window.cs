using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyFileVersion("1.3.2.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.3.2")]

namespace FPVS.Recording {
    sealed class CompanionWindow : Form {
        Peer peer;
        readonly Label status = new Label();
        readonly Label linkStatus = new Label { AutoSize = true, Visible = false };
        readonly ProgressBar linkProgress = new ProgressBar { Height = 6, Width = 220, Visible = false };
        readonly Button select = new Button();
        bool paired;
        readonly Timer timer = new Timer();
        readonly string savedFile;
        readonly byte[] key;
        readonly TextBox folderField;
        readonly Label savedStatus = new Label { AutoSize = true, MaximumSize = new Size(440, 0) };

        static byte[] PairingKey(string dir) {
            Directory.CreateDirectory(dir);
            string file = Path.Combine(dir, "pairing.key");
            if (!File.Exists(file)) {
                byte[] random = new byte[16];
                using (var generator = RandomNumberGenerator.Create()) generator.GetBytes(random);
                using (var stream = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                    stream.Write(random, 0, random.Length);
            }
            byte[] key = File.ReadAllBytes(file);
            if (key.Length != 16) throw new InvalidDataException("The saved pairing key is damaged.");
            return key;
        }

        public CompanionWindow() : this(Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "FPVS Recording Companion")) { }

        internal CompanionWindow(string preferencesDirectory) {
            savedFile = Path.Combine(preferencesDirectory, "shared-folder.txt");
            Text = "FPVS Recording Companion " + Application.ProductVersion;
            Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Font = SystemFonts.MessageBoxFont;
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(550, 330);
            MinimumSize = new Size(460, 300);
            var panel = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(14),
                ColumnCount = 1, AutoScroll = true };
            panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            key = PairingKey(preferencesDirectory);
            var tabs = new TabControl { Dock = DockStyle.Fill };
            var page = new TabPage("Recording PC") { BackColor = SystemColors.Window };
            page.Controls.Add(panel);
            tabs.TabPages.Add(page);
            Controls.Add(tabs);
            folderField = AddField(panel, "Shared folder", "");
            var shared = ActionButton("Browse…");
            var direct = ActionButton("Use Ethernet");
            panel.Controls.Remove(folderField);
            var actions = new TableLayoutPanel { AutoSize = true, ColumnCount = 3, Dock = DockStyle.Fill };
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            actions.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            folderField.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            actions.Controls.Add(folderField);
            actions.Controls.Add(shared);
            actions.Controls.Add(direct);
            panel.Controls.Add(actions);
            panel.Controls.Add(savedStatus);
            panel.Controls.Add(linkStatus);
            panel.Controls.Add(linkProgress);
            try {
                if (File.Exists(savedFile)) {
                    string folder = File.ReadAllText(savedFile);
                    if (Path.IsPathRooted(folder)) {
                        MonitorFolder(folder);
                        savedStatus.Text = "Monitoring your saved shared folder.";
                    }
                }
            } catch (IOException) { savedStatus.Text = "Could not load the saved folder. Choose it again."; }
              catch (UnauthorizedAccessException) { savedStatus.Text = "Cannot read the saved folder preference."; }
            shared.Click += delegate {
                using (var dialog = new FolderBrowserDialog { Description = "Select the lab folder used by Studio", SelectedPath = folderField.Text }) {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    SaveFolder(dialog.SelectedPath);
                }
            };
            var addresses = NetworkInterface.GetAllNetworkInterfaces()
                .Where(n => n.OperationalStatus == OperationalStatus.Up && n.NetworkInterfaceType != NetworkInterfaceType.Loopback)
                .OrderByDescending(n => n.NetworkInterfaceType == NetworkInterfaceType.Ethernet)
                .SelectMany(n => n.GetIPProperties().UnicastAddresses)
                .Where(a => a.Address.AddressFamily == AddressFamily.InterNetwork)
                .Select(a => a.Address.ToString()).ToArray();
            direct.Click += delegate {
                try {
                    if (peer != null) peer.Dispose();
                    peer = null;
                    select.Enabled = false;
                    peer = new Peer(key, 45873);
                    folderField.Clear();
                    savedStatus.Text = "Ethernet active. Recording PC addresses: " + String.Join(", ", addresses);
                    Text = "FPVS Recording Companion " + Application.ProductVersion + " — Ethernet";
                    File.Delete(savedFile);
                } catch (SocketException) { status.Text = "Cannot open Ethernet. Check the network and try again."; }
                  catch (IOException) { savedStatus.Text += " Could not clear the saved folder."; }
                  catch (UnauthorizedAccessException) { savedStatus.Text += " Cannot clear the saved folder."; }
            };
            AddField(panel, "Pairing key for Studio", Peer.Hex(key));
            select.Text = "Select recording…";
            StyleButton(select);
            select.Enabled = false;
            select.Click += Choose;
            panel.Controls.Add(select);
            status.AutoSize = true;
            status.MaximumSize = new Size(440, 0);
            panel.Controls.Add(status);
            status.Text = peer == null ? "Choose the shared lab folder or start a direct Ethernet connection."
                : "Waiting for Studio to check the connection.";
            timer.Interval = 250;
            timer.Tick += RefreshStatus;
            timer.Start();
        }
        void MonitorFolder(string folder) {
            if (peer != null) peer.Dispose();
            peer = new Peer(key, folder);
            paired = false;
            select.Enabled = false;
            folderField.Text = folder;
            folderField.SelectionStart = folder.Length;
            folderField.ScrollToCaret();
            Text = "FPVS Recording Companion " + Application.ProductVersion + " — " + folder;
        }
        internal void SaveFolder(string folder) {
            MonitorFolder(folder);
            try {
                File.WriteAllText(savedFile, folder);
                savedStatus.Text = "Folder saved. Companion will monitor it again when reopened.";
            } catch (IOException) { savedStatus.Text = "Monitoring for this session. Could not save the folder preference."; }
              catch (UnauthorizedAccessException) { savedStatus.Text = "Monitoring for this session. Cannot save the folder preference."; }
        }
        static Button ActionButton(string text) {
            var button = new Button { Text = text };
            StyleButton(button);
            return button;
        }
        static void StyleButton(Button button) {
            button.AutoSize = true;
            button.MinimumSize = new Size(86, 32);
            button.Padding = new Padding(8, 0, 8, 0);
            button.FlatStyle = FlatStyle.System;
        }
        static TextBox AddField(TableLayoutPanel panel, string label, string value) {
            panel.Controls.Add(new Label { Text = label, AutoSize = true });
            var field = new TextBox { Text = value, ReadOnly = true, Dock = DockStyle.Fill };
            panel.Controls.Add(field);
            return field;
        }
        void Choose(object sender, EventArgs args) {
            string visit = peer.Visit;
            bool bv = peer.FileMonitor.BrainVision;
            using (var dialog = new OpenFileDialog { Title = bv ? "Select this visit's BrainVision header" : "Select this visit's ActiView recording",
                Filter = bv ? "BrainVision recording header (*.vhdr;*.bvrh)|*.vhdr;*.bvrh" : "BioSemi recording (*.bdf)|*.bdf", CheckFileExists = true }) {
                if (dialog.ShowDialog(this) == DialogResult.OK && visit != null && visit == peer.Visit)
                    peer.FileMonitor.Select(dialog.FileName);
            }
        }
        void HideLink() {
            linkStatus.Visible = false;
            linkProgress.Visible = false;
        }
        void RefreshStatus(object sender, EventArgs args) {
            if (peer == null) { HideLink(); select.Enabled = false; return; }
            try { peer.Tick(); }
            catch (IOException) { HideLink(); select.Enabled = false; status.Text = "Shared folder unavailable. Reconnect the drive and check folder access."; return; }
            catch (UnauthorizedAccessException) { HideLink(); select.Enabled = false; status.Text = "Check write permission on the shared folder."; return; }
            catch (SocketException) {
                HideLink();
                select.Enabled = false;
                status.Text = "Network unavailable. Check Ethernet and reopen Recording Companion.";
                return;
            }
            select.Enabled = peer.Visit != null;
            bool checking = peer.ConfirmingLink;
            long age = peer.ConfirmationAge;
            if (!peer.FolderKeyMismatch && (checking || (age >= 0 && age < 5000))) {
                bool motion = SystemInformation.IsMenuAnimationEnabled;
                linkStatus.Text = checking ? "Confirming the shared-folder link…" : "Connection Successful";
                linkStatus.Visible = true;
                linkProgress.Style = checking && motion ? ProgressBarStyle.Marquee : ProgressBarStyle.Continuous;
                if (linkProgress.MarqueeAnimationSpeed != (checking && motion ? 35 : 0))
                    linkProgress.MarqueeAnimationSpeed = checking && motion ? 35 : 0;
                linkProgress.Value = checking ? 0 : motion ? (int)Math.Min(100, 25 + age / 6) : 100;
                linkProgress.Visible = !checking || motion;
            } else HideLink();
            paired |= select.Enabled;
            if (peer.FolderKeyMismatch) status.Text = "Studio reached this folder, but the pairing key differs. Copy the key above into Studio and check again.";
            else if (!select.Enabled && linkStatus.Visible) status.Text = "";
            else if (!select.Enabled && peer.RecentlyChecked)
                status.Text = "Connection checked from Studio. Open the visit on the stimulus PC when you're ready.";
            else if (!select.Enabled) status.Text = paired
                ? "Waiting for Studio's next check. Keep recording while the experiment runs."
                : "Waiting for Studio. On the stimulus PC, click Check connection.";
            else if (peer.State == "waiting" && peer.FileMonitor.BrainVision)
                status.Text = "Start saving in BrainVision Recorder, then select this visit's .vhdr or .bvrh header.";
            else if (peer.State == "waiting") status.Text = "Studio is connected. Start saving in ActiView and select this visit's BDF.";
            else if (peer.State == "idle" && peer.FileMonitor.BrainVision)
                status.Text = peer.FileMonitor.Name + " — No new EEG samples yet. Check that Recorder is saving.";
            else if (peer.State == "idle") status.Text = peer.FileMonitor.Name + " — Waiting for new records. Check Start File and Pause Save in ActiView.";
            else if (peer.State == "ready") status.Text = peer.FileMonitor.Name + " — Recording verified. You can launch from Studio.";
            else if (peer.FileMonitor.BrainVision) status.Text = "Cannot read this recording. Check that the header and signal file are in the same folder.";
            else status.Text = "Cannot read the BDF. Check the file and select it again.";
        }
        protected override void Dispose(bool disposing) {
            if (disposing) { timer.Dispose(); if (peer != null) peer.Dispose(); }
            base.Dispose(disposing);
        }
        [STAThread] static void Main() {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try { using (var window = new CompanionWindow()) Application.Run(window); }
            catch (Exception ex) { MessageBox.Show("Recording Companion could not open. " + ex.Message,
                "FPVS Recording Companion", MessageBoxButtons.OK, MessageBoxIcon.Error); }
        }
    }
}
