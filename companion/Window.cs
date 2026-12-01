using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyFileVersion("1.3.0.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.3.0")]

namespace FPVS.Recording {
    sealed class CompanionWindow : Form {
        Peer peer;
        readonly Label status = new Label();
        readonly Button select = new Button();
        bool paired;
        readonly Timer timer = new Timer();
        static byte[] PairingKey() {
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "FPVS Recording Companion");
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

        public CompanionWindow() {
            Text = "FPVS Recording Companion " + Application.ProductVersion;
            Icon = System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            Font = SystemFonts.MessageBoxFont;
            AutoScaleMode = AutoScaleMode.Dpi;
            ClientSize = new Size(530, 400);
            MinimumSize = new Size(460, 300);
            var panel = new TableLayoutPanel { Dock = DockStyle.Fill, Padding = new Padding(14),
                ColumnCount = 1, AutoScroll = true };
            panel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100));
            Controls.Add(panel);
            byte[] key = PairingKey();
            var adapters = NetworkInterface.GetAllNetworkInterfaces()
                .Where(n => n.OperationalStatus == OperationalStatus.Up && n.NetworkInterfaceType != NetworkInterfaceType.Loopback)
                .OrderByDescending(n => n.NetworkInterfaceType == NetworkInterfaceType.Ethernet)
                .SelectMany(n => n.GetIPProperties().UnicastAddresses
                    .Where(a => a.Address.AddressFamily == AddressFamily.InterNetwork)
                    .Select(a => new { Name = n.Name, Address = a.Address.ToString() }))
                .ToArray();
            ComboBox networks = null;
            if (adapters.Length > 1) {
                panel.Controls.Add(new Label { Text = "Network connected to Studio", AutoSize = true });
                networks = new ComboBox { DropDownStyle = ComboBoxStyle.DropDownList, Dock = DockStyle.Fill };
                foreach (var adapter in adapters) networks.Items.Add(adapter.Name + " (" + adapter.Address + ")");
                networks.SelectedIndex = 0;
                panel.Controls.Add(networks);
            }
            var address = AddField(panel, "Recording PC IPv4 address", adapters.Length == 0
                ? "Connect Ethernet and reopen the companion." : adapters[0].Address);
            if (networks != null) networks.SelectedIndexChanged += delegate {
                address.Text = adapters[networks.SelectedIndex].Address;
            };
            AddField(panel, "Pairing key for Studio Settings", Peer.Hex(key));
            select.Text = "Select recording…";
            select.AutoSize = true;
            select.Enabled = false;
            select.Click += Choose;
            panel.Controls.Add(select);
            status.AutoSize = true;
            status.MaximumSize = new Size(430, 0);
            panel.Controls.Add(status);
            var shared = new Button { Text = "Use shared folder…", AutoSize = true };
            var direct = new Button { Text = "Use Ethernet", AutoSize = true };
            panel.Controls.Add(shared);
            panel.Controls.Add(direct);
            select.Enabled = false;
            status.Text = "Choose the shared lab folder or start a direct Ethernet connection.";
            shared.Click += delegate {
                using (var dialog = new FolderBrowserDialog { Description = "Select the lab folder used by Studio" }) {
                    if (dialog.ShowDialog(this) != DialogResult.OK) return;
                    if (peer != null) peer.Dispose();
                    peer = new Peer(key, dialog.SelectedPath);
                    Text = "FPVS Recording Companion " + Application.ProductVersion + " — " + dialog.SelectedPath;
                    select.Enabled = false;
                }
            };
            direct.Click += delegate {
                try {
                    if (peer != null) peer.Dispose();
                    peer = null;
                    peer = new Peer(key, 45873);
                    Text = "FPVS Recording Companion " + Application.ProductVersion + " — Ethernet";
                } catch (SocketException) { status.Text = "Cannot open Ethernet. Check the network and try again."; }
            };
            timer.Interval = 250;
            timer.Tick += RefreshStatus;
            timer.Start();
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
        void RefreshStatus(object sender, EventArgs args) {
            if (peer == null) { select.Enabled = false; return; }
            try { peer.Tick(); }
            catch (IOException) { select.Enabled = false; status.Text = "Shared folder unavailable. Reconnect the drive and check folder access."; return; }
            catch (UnauthorizedAccessException) { select.Enabled = false; status.Text = "Check write permission on the shared folder."; return; }
            catch (SocketException) {
                select.Enabled = false;
                status.Text = "Network unavailable. Check Ethernet and reopen Recording Companion.";
                return;
            }
            select.Enabled = peer.Visit != null;
            paired |= select.Enabled;
            if (!select.Enabled && peer.RecentlyChecked)
                status.Text = "Connection checked from Studio. Open the visit on the stimulus PC when you're ready.";
            else if (!select.Enabled) status.Text = paired
                ? "Waiting for Studio's next check. Keep recording while the experiment runs."
                : "In Studio, open Tools → Recording Companion. Choose the same shared folder or Ethernet address and enter the pairing key.";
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
