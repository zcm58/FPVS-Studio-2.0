# FPVS Recording Companion

## Pair the PCs once

1. Install FPVS Recording Companion on the Windows PC running ActiView or BrainVision Recorder. Open it from Start.
2. On the stimulus PC, open a Studio build with companion support. In **Settings → Recording**, turn on **Verify recording before launch**. Enter the IPv4 address for the lab Ethernet adapter and the pairing key shown by the companion.
3. If Windows Firewall asks, allow the companion on the private lab network. On a managed network, ask IT to allow inbound UDP 45873 from the stimulus PC to the companion. The two PCs can use Ethernet without a shared drive or an internet connection.

## Run a participant

Open the project on the stimulus PC. Start saving in the recording software, then click **Select recording** on the recording PC. Studio chooses the file filter from the project's recording hardware.

| Recording system | File to select | File checked for fresh writes |
| --- | --- | --- |
| BioSemi ActiveTwo or ActiveThree | ActiView `.bdf` | The selected BDF |
| BrainVision Recorder 1 | `.vhdr` header | The same-folder `.eeg` named in the header |
| BrainVision Recorder 2 | `.bvrh` header | The matching `.bvrd` alongside the header |

Both Studio Brain Products outputs (TriggerBox/Plus and parallel) use the BrainVision check. The observer reads channel count and sample width from the header and waits for two separate increases in complete multiplexed sample frames. Marker writes alone do not qualify. A change to the signal path, channel count or numeric encoding requires a fresh selection. Check the selected filename in Studio before clicking **Launch Experiment**. [BrainVision Core Data Format](https://www.brainproducts.com/support-resources/brainvision-core-data-format-1-0/) and [BrainVision Recording Format](https://www.brainproducts.com/support-resources/brainvision-recording-format/)

The companion opens the file read-only with sharing enabled. For BioSemi it checks the BDF identification, channel count, header size and per-channel samples per record, then watches complete 24-bit data records accumulate. It requires growth at two separate observations after selection. Readiness expires after five seconds without another complete record. Slow or buffered storage can delay verification. An existing static file or a partial record cannot enable launch. A launch check confirms recent writes to the file chosen by the operator. It cannot determine which person is wearing the cap or guarantee recording continues through playback. [BioSemi BDF file format](https://www.biosemi.com/faq/file_format.htm)

Studio pauses companion polling during playback and starts a new check after playback ends. The state is per visit. Select the current file again after a completed launch or a disconnect lasting over five seconds. Test Mode, local pilot runs and other recording backends keep their existing launch workflow. Turning the setting off restores manual operation. The existing Recording Reminder is configured independently.

## Build and compatibility

Run `./companion/build.ps1` on Windows with .NET Framework 4.x and Inno Setup. Use `-InnoCompiler` for a different compiler location and `-OutputDirectory` to choose the output folder. The installer and app are independent of the Studio and Python installations.

BioSemi uses the original v1 exchange and works with companion 1.0 or later. BrainVision needs companion 1.1 or later. An upgrade retains the existing pairing key. The cross-language regression in `tests/unit/test_recording_companion.py` runs the production peer and client together. A future incompatible protocol must have its own identifier and retain v1 support for installed companions.

BrainVision uses the same authenticated exchange with the distinct identifier `FPBV1`. A recorder change starts a fresh visit and clears previous readiness. BioSemi retains `FPVS1`.

Both requests and replies are ASCII datagrams. A request is `FPVS1 <visit> <nonce> <mac>`. The visit and per-request nonce are each 16 random bytes encoded as lowercase hex. The MAC is the lowercase hex HMAC-SHA256 over the preceding space-separated fields using the 16-byte pairing key. The reply adds `<state> <name>` after the nonce and signs all preceding fields in the same way. States are `waiting`, `idle`, `invalid` and `ready`. Name is a dash or, when ready, the UTF-8 basename encoded in Base64. The status and basename are authenticated and readable on the lab network. EEG samples, header contents, full paths and the pairing key stay off the wire. A companion serves one Studio visit at a time.
