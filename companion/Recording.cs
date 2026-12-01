// FPVS Recording Companion protocol v1. Built with the Windows .NET Framework compiler.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;
using System.Text;

namespace FPVS.Recording {
    public sealed class RecordingMonitor {
        string path;
        public bool BrainVision { get; set; }
        BrainVisionHeader layout;
        FileInformation headerId;
        long recordBytes, records, length;
        // Windows can preserve a path's creation time across replacement (NTFS tunneling).
        // Compare the file object itself before crediting another record to this selection.
        [StructLayout(LayoutKind.Sequential)]
        struct FileInformation {
            public uint Attributes;
            public System.Runtime.InteropServices.ComTypes.FILETIME Created, Accessed, Written;
            public uint Volume, SizeHigh, SizeLow, Links, IndexHigh, IndexLow;
        }
        [DllImport("kernel32.dll", SetLastError = true)]
        static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileInformation info);
        uint volume, indexHigh, indexLow;
        bool identityKnown;
        long lastGrowth;
        int observations;
        readonly Stopwatch clock = Stopwatch.StartNew();

        public string Name { get { return Path.GetFileName(path); } }

        public void Select(string file) {
            path = file;
            layout = null;
            identityKnown = false;
            recordBytes = 0;
            observations = 0;
        }

        static int Field(byte[] header, int offset, int width) {
            int n;
            return int.TryParse(Encoding.ASCII.GetString(header, offset, width).Trim(),
                NumberStyles.None, CultureInfo.InvariantCulture, out n) ? n : -1;
        }

        static byte[] Read(FileStream file, int count) {
            byte[] data = new byte[count];
            int offset = 0;
            while (offset < count) {
                int n = file.Read(data, offset, count - offset);
                if (n == 0) throw new InvalidDataException();
                offset += n;
            }
            return data;
        }

        long headerBytes;
        void ReadFormat(FileStream file) {
            byte[] fixedHeader = Read(file, 256);
            int channels = Field(fixedHeader, 252, 4);
            if (fixedHeader[0] != 255 || Encoding.ASCII.GetString(fixedHeader, 1, 7) != "BIOSEMI"
                || channels < 1 || channels > 4096
                || Field(fixedHeader, 184, 8) != 256 + channels * 256)
                throw new InvalidDataException();
            headerBytes = 256 + channels * 256;
            if (file.Length < headerBytes) throw new InvalidDataException();
            file.Position = 256 + channels * 216;
            byte[] samples = Read(file, 8 * channels);
            long size = 0;
            for (int i = 0; i < channels; i++) {
                int count = Field(samples, i * 8, 8);
                if (count < 1) throw new InvalidDataException();
                size += 3L * count;
            }
            recordBytes = size;
        }

        static FileStream Open(string name) {
            return new FileStream(name, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        }

        static FileInformation Identify(FileStream file) {
            FileInformation id;
            if (!GetFileInformationByHandle(file.SafeFileHandle, out id))
                throw new IOException("Cannot identify the recording file.");
            return id;
        }

        // Header files can be rewritten while recording. Reparse changed metadata,
        // and require reselection if the header, signal path or sample layout changes.
        string ResolveSignal() {
            string extension = Path.GetExtension(path).ToLowerInvariant();
            if (!BrainVision) {
                if (extension != ".bdf") throw new InvalidDataException();
                return path;
            }
            if (extension != ".vhdr" && extension != ".bvrh") throw new InvalidDataException();
            using (var header = Open(path)) {
                var id = Identify(header);
                if (layout != null && (id.Volume != headerId.Volume || id.IndexHigh != headerId.IndexHigh
                    || id.IndexLow != headerId.IndexLow)) return null;
                if (layout == null || id.SizeLow != headerId.SizeLow || id.SizeHigh != headerId.SizeHigh
                    || !id.Written.Equals(headerId.Written) || recordBytes == 0) {
                    var next = BrainVisionHeader.Read(path, header);
                    if (layout != null && !layout.SameSignalLayout(next)) return null;
                    layout = next;
                    headerId = id;
                }
                return layout.SignalPath;
            }
        }

        public string Sample() {
            if (path == null) return "waiting";
            try {
                string signal = ResolveSignal();
                if (signal == null) {
                    Select(null);
                    return "waiting";
                }
                using (var f = Open(signal)) {
                    long bytes = f.Length;
                    FileInformation id = Identify(f);
                    if (identityKnown && (id.Volume != volume || id.IndexHigh != indexHigh
                        || id.IndexLow != indexLow || bytes < length)) {
                        Select(null);
                        return "waiting";
                    }
                    if (recordBytes == 0) {
                        if (BrainVision) {
                            headerBytes = 0;
                            recordBytes = layout.FrameBytes;
                        } else ReadFormat(f);
                        identityKnown = true;
                        volume = id.Volume;
                        indexHigh = id.IndexHigh;
                        indexLow = id.IndexLow;
                        length = bytes;
                        records = (bytes - headerBytes) / recordBytes;
                        observations = 0;
                    }
                    if (clock.ElapsedMilliseconds - lastGrowth > 5000) observations = 0;
                    long complete = (bytes - headerBytes) / recordBytes;
                    if (complete > records) {
                        observations = Math.Min(2, observations + 1);
                        lastGrowth = clock.ElapsedMilliseconds;
                    }
                    length = bytes;
                    records = complete;
                    return observations == 2 ? "ready" : "idle";
                }
            } catch (IOException) { }
              catch (UnauthorizedAccessException) { }
              catch (InvalidDataException) { }
              catch (ArgumentException) { }
              catch (KeyNotFoundException) { }
              catch (FormatException) { }
              catch (OverflowException) { }
            recordBytes = 0;
            observations = 0;
            return "invalid";
        }
    }

    public sealed class Peer : IDisposable {
        readonly UdpClient socket;
        readonly string folder;
        System.Threading.Tasks.Task<byte[]> folderIO;
        string lastFolderRequest;
        public bool FolderKeyMismatch { get; private set; }
        public Peer(byte[] secret, string directory) {
            key = secret;
            folder = directory;
        }
        readonly byte[] key;
        readonly Stopwatch clock = Stopwatch.StartNew();
        long lastRequest;
        long? lastConnectionCheck;
        string receipt;
        long receiptTime;
        long? confirmedTime;
        public bool ConfirmingLink { get { return receipt != null && clock.ElapsedMilliseconds - receiptTime < 6000; } }
        public long ConfirmationAge { get { return confirmedTime.HasValue ? clock.ElapsedMilliseconds - confirmedTime.Value : -1; } }
        public bool RecentlyChecked {
            get { return lastConnectionCheck.HasValue && clock.ElapsedMilliseconds - lastConnectionCheck.Value < 10000; }
        }
        public string Visit { get; private set; }
        public readonly RecordingMonitor FileMonitor = new RecordingMonitor();
        public string State { get; private set; }

        public Peer(byte[] secret, int port) {
            key = secret;
            socket = new UdpClient(AddressFamily.InterNetwork);
            try {
                socket.ExclusiveAddressUse = true;
                socket.Client.Bind(new IPEndPoint(IPAddress.Any, port));
            } catch { socket.Close(); throw; }
        }

        public static string Hex(byte[] bytes) {
            return BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
        }
        string Sign(string text) {
            using (var mac = new HMACSHA256(key))
                return Hex(mac.ComputeHash(Encoding.ASCII.GetBytes(text)));
        }
        static bool IsToken(string value) {
            return value.Length == 32 && System.Text.RegularExpressions.Regex.IsMatch(value, "^[a-f0-9]+$");
        }
        static bool Matches(string left, string right) {
            if (left.Length != right.Length) return false;
            int diff = 0;
            for (int i = 0; i < left.Length; i++) diff |= left[i] ^ right[i];
            return diff == 0;
        }
        public void Tick() {
            if (Visit != null && clock.ElapsedMilliseconds - lastRequest > 5000) {
                Visit = null;
                FileMonitor.Select(null);
            }
            State = FileMonitor.Sample();
            if (folder != null) { TickFolder(); return; }
            for (int i = 0; i < 16 && socket.Client.Poll(0, SelectMode.SelectRead); i++) {
                IPEndPoint sender = null;
                byte[] bytes = socket.Receive(ref sender);
                string response = Respond(bytes);
                if (response == null) continue;
                byte[] reply = Signed(response);
                socket.Send(reply, reply.Length, sender);
            }
        }
        byte[] Signed(string body) {
            return Encoding.ASCII.GetBytes(body + " " + Sign(body));
        }
        static readonly string CompanionVersion = FileVersionInfo.GetVersionInfo(typeof(Peer).Assembly.Location).ProductVersion;
        string Respond(byte[] bytes) {
            if (bytes.Length != 136) return null;
            string[] fields = Encoding.ASCII.GetString(bytes).Split(' ');
            bool linkV2 = fields.Length == 4 && folder != null && (fields[0] == "FPLK2" || fields[0] == "FPAK2");
            if (fields.Length != 4 || (!linkV2 && fields[0] != "FPVS1" && fields[0] != "FPBV1" && fields[0] != "FPLK1") || !IsToken(fields[1])
                || !IsToken(fields[2])) return null;
            string challenge = String.Join(" ", fields, 0, 3);
            if (!Matches(fields[3], Sign(challenge))) {
                if (folder != null) FolderKeyMismatch = true;
                return null;
            }
            FolderKeyMismatch = false;
            // Only Studio clients requesting version metadata receive the extended reply.
            string version = fields[2].StartsWith("f00dcafe", StringComparison.Ordinal)
                ? " v" + CompanionVersion : "";
            if (linkV2) {
                if (fields[0] == "FPLK2") {
                    byte[] random = new byte[16];
                    using (var generator = RandomNumberGenerator.Create()) generator.GetBytes(random);
                    receipt = Hex(random);
                    confirmedTime = null;
                    receiptTime = clock.ElapsedMilliseconds;
                    return challenge + " receipt " + receipt + version;
                }
                if (!ConfirmingLink || !Matches(fields[1], receipt)) return null;
                receipt = null;
                confirmedTime = clock.ElapsedMilliseconds;
                return challenge + " confirmed -";
            }
            if (fields[0] == "FPLK1") {
                lastConnectionCheck = clock.ElapsedMilliseconds;
                return challenge + " connected -" + version;
            }
            bool brainVision = fields[0] == "FPBV1";
            if (Visit != null && (Visit != fields[1] || FileMonitor.BrainVision != brainVision)) return null;
            FileMonitor.BrainVision = brainVision;
            Visit = fields[1];
            lastRequest = clock.ElapsedMilliseconds;
            string name = State == "ready" ?
                Convert.ToBase64String(Encoding.UTF8.GetBytes(FileMonitor.Name)) : "-";
            return challenge + " " + State + " " + name + version;
        }
        void TickFolder() {
            byte[] reply = null;
            if (folderIO != null) {
                if (!folderIO.IsCompleted) return;
                var completed = folderIO;
                folderIO = null;
                byte[] request = completed.GetAwaiter().GetResult();
                if (request != null) {
                    string raw = Encoding.ASCII.GetString(request);
                    if (raw != lastFolderRequest) {
                        string response = Respond(request);
                        if (response != null) { lastFolderRequest = raw; reply = Signed(response); }
                    }
                }
            }
            folderIO = System.Threading.Tasks.Task.Run(() => {
                if (reply != null) File.WriteAllBytes(Path.Combine(folder, "fpvs-reply.dat"), reply);
                try {
                    using (var file = new FileStream(Path.Combine(folder, "fpvs-request.dat"),
                            FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) {
                        if (file.Length != 136) return null;
                        using (var reader = new BinaryReader(file)) return reader.ReadBytes(136);
                    }
                } catch (FileNotFoundException) { return null; }
            });
        }
        public int Port { get { return ((IPEndPoint)socket.Client.LocalEndPoint).Port; } }
        public void Dispose() { if (socket != null) socket.Close(); }
    }
}
