using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;

namespace FPVS.Recording {
    // Metadata only. The growth monitor never reads EEG sample values.
    sealed class BrainVisionHeader {
        public readonly string SignalPath;
        public readonly int FrameBytes;
        readonly int channels;
        readonly string encoding;

        BrainVisionHeader(string path, int channels, int width, string encoding) {
            if (channels < 1 || channels > 65536 || width == 0) throw new InvalidDataException();
            SignalPath = path;
            FrameBytes = channels * width;
            this.channels = channels;
            this.encoding = encoding;
        }

        public bool SameSignalLayout(BrainVisionHeader other) {
            return channels == other.channels && encoding == other.encoding &&
                String.Equals(SignalPath, other.SignalPath, StringComparison.OrdinalIgnoreCase);
        }

        public static BrainVisionHeader Read(string path, FileStream file) {
            const int maxBytes = 4 * 1024 * 1024;
            long length = file.Length;
            if (length < 1 || length > maxBytes) throw new InvalidDataException();
            byte[] bytes = new BinaryReader(file).ReadBytes((int)length);
            if (bytes.Length != length) throw new InvalidDataException();
            bool modern = Path.GetExtension(path).Equals(".bvrh", StringComparison.OrdinalIgnoreCase);
            string text;
            try { text = new UTF8Encoding(false, true).GetString(bytes); }
            catch (DecoderFallbackException) {
                if (modern) throw new InvalidDataException();
                text = Encoding.Default.GetString(bytes);
            }
            text = text.TrimStart('\uFEFF');
            return modern ? ReadRecorder2(path, text) : ReadRecorder1(path, text);
        }

        static BrainVisionHeader ReadRecorder1(string path, string text) {
            var fields = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            using (var reader = new StringReader(text)) {
                string first = reader.ReadLine();
                if (first == null || !String.Equals(first.Trim().Replace("Brain Vision", "BrainVision"),
                    "BrainVision Data Exchange Header File Version 1.0", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException();
                string section = "", line;
                while ((line = reader.ReadLine()) != null) {
                    line = line.Trim();
                    if (line.StartsWith("[") && line.EndsWith("]")) section = line;
                    else if (!line.StartsWith(";") && (section.Equals("[Common Infos]", StringComparison.OrdinalIgnoreCase)
                        || section.Equals("[Binary Infos]", StringComparison.OrdinalIgnoreCase))) {
                        int equal = line.IndexOf('=');
                        if (equal > 0) fields.Add(section + line.Substring(0, equal).Trim(),
                            line.Substring(equal + 1).Trim());
                    }
                }
            }
            const string common = "[Common Infos]";
            int channels;
            if (!String.Equals(fields[common + "DataFormat"], "BINARY", StringComparison.OrdinalIgnoreCase)
                || !String.Equals(fields[common + "DataOrientation"], "MULTIPLEXED", StringComparison.OrdinalIgnoreCase)
                || !int.TryParse(fields[common + "NumberOfChannels"], NumberStyles.None,
                    CultureInfo.InvariantCulture, out channels)) throw new InvalidDataException();
            string name = fields[common + "DataFile"].Replace("$b", Path.GetFileNameWithoutExtension(path));
            // Windows treats e.g. COM3.eeg as a serial device, even with an extension.
            if (Regex.IsMatch(name, @"^(CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]) *\.",
                RegexOptions.IgnoreCase | RegexOptions.CultureInvariant) ||
                name.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                !Path.GetExtension(name).Equals(".eeg", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException();
            string format = fields["[Binary Infos]BinaryFormat"].ToUpperInvariant();
            int width = format == "INT_16" || format == "UINT_16" ? 2 :
                format == "IEEE_FLOAT_32" || format == "INT_32" ? 4 : 0;
            return new BrainVisionHeader(Path.Combine(Path.GetDirectoryName(path), name), channels, width, format);
        }

        static IDictionary<string, object> Object(object value) {
            var result = value as IDictionary<string, object>;
            if (result == null) throw new InvalidDataException();
            return result;
        }

        static BrainVisionHeader ReadRecorder2(string path, string text) {
            object header;
            try {
                header = new JavaScriptSerializer { MaxJsonLength = 4 * 1024 * 1024, RecursionLimit = 64 }
                    .DeserializeObject(text);
            } catch (InvalidOperationException) { throw new InvalidDataException(); }
            var eeg = Object(Object(header)["EEGModality"]);
            var data = Object(Object(eeg["BVRFFiles"])["DataFile"]);
            var channels = eeg["Channels"] as object[];
            object declaredCount;
            if (channels == null || (data.TryGetValue("ChannelCount", out declaredCount) &&
                !channels.Length.Equals(declaredCount))) throw new InvalidDataException();
            string type = data["NumericDataType"] as string;
            int width = type == "Int16" ? 2 : type == "Int32" || type == "Single" ? 4 : type == "Double" ? 8 : 0;
            return new BrainVisionHeader(Path.ChangeExtension(path, ".bvrd"), channels.Length, width, type);
        }
    }
}
