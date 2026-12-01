# FPVS Recording Companion

Studio currently enables this experimental launch check only for BioSemi ActiveTwo projects. Test Mode skips verification. Studio does not monitor or interrupt playback if the BDF stops growing.

## Pair the PCs once

### Shared folder (Companion 1.3 or later)

Use a dedicated, lab-accessible folder per pair of computers, for example
`X:\NERD\FPVS Recording Companion`. On the recording PC click **Use shared folder…**
and select it. In Studio open **Tools → Recording Companion → Stimulus PC**, click
**Choose shared folder…**, and select the same directory. Drive letters can differ.
Enter the companion’s pairing key, check the connection, enable **Verify recording
before launch**, then save. Companion 1.3.1 displays the selected path and saves
it in the current Windows user's local profile. On reopening, confirm that the
folder field shows the expected path and the status says it is monitoring the saved folder.
Open the participant visit and select the active recording on the recording PC.

Both applications run locally. Shared-folder mode opens no UDP listener. The
1.3.2 setup check shows **Connection Successful** on both PCs after Studio reads
the recorder’s authenticated reply and returns its fresh receipt. The recorder
validates the receipt and replies to Studio. Older folder companions use the
original connection check. Pairing success alone does not enable acquisition.

The folder holds two small data files containing authenticated challenges and replies.
A ready reply includes the recording basename, so restrict folder access to the lab.
Each check requires a new challenge, including the final check before launch.
A cached reply, an unavailable drive or a reply arriving after the deadline
cannot confirm a recording. Test mode and local pilot behavior are unchanged.

### Direct Ethernet

1. Open a project in Studio on the stimulus PC. In **Tools → Recording Companion → Recording PC**, choose **Save Windows installer…**. Save it to a USB drive, or save it to your Desktop and copy it later.
2. Run the installer on the Windows PC running ActiView or BrainVision Recorder. Open **FPVS Recording Companion** from Start, choose the lab network connected to Studio, and click **Use Ethernet**.
3. Back in Studio, choose the **Stimulus PC** tab. Enter the IPv4 address and pairing key displayed on the recording PC and click **Check connection**. This checks pairing before recording starts. Click **Save settings**. Recording verification is enabled by default for supported participant acquisitions across projects. You can turn it off under **Settings → Experimental**; Studio remembers an explicit choice.
4. If Windows Firewall asks, allow the companion on the private lab network. On a managed network, ask IT to allow inbound UDP 45873 from the stimulus PC to the companion. The two PCs can use Ethernet without a shared drive or an internet connection.

## Run a participant

Open the project on the stimulus PC. Start saving in the recording software, then click **Select recording** on the recording PC. Studio chooses the file filter from the project's recording hardware.

| Recording system | File to select | File checked for fresh writes |
| --- | --- | --- |
| BioSemi ActiveTwo or ActiveThree | ActiView `.bdf` | The selected BDF |
| BrainVision Recorder 1 | `.vhdr` header | The same-folder `.eeg` named in the header |
| BrainVision Recorder 2 | `.bvrh` header | The matching `.bvrd` alongside the header |

The standalone companion includes a BrainVision reader. The observer reads channel count and sample width from the header and waits for two separate increases in complete multiplexed sample frames. Marker writes alone do not qualify. A change to the signal path, channel count or numeric encoding requires a fresh selection. Check the selected filename in Studio before clicking **Launch Experiment**. [BrainVision Core Data Format](https://www.brainproducts.com/support-resources/brainvision-core-data-format-1-0/) and [BrainVision Recording Format](https://www.brainproducts.com/support-resources/brainvision-recording-format/)

The companion opens the file read-only with sharing enabled. For BioSemi it checks the BDF identification, channel count, header size and per-channel samples per record, then watches complete 24-bit data records accumulate. It requires growth at two separate observations after selection. Readiness expires after five seconds without another complete record. Slow or buffered storage can delay verification. An existing static file or a partial record cannot enable launch. A launch check confirms recent writes to the file chosen by the operator. It cannot determine which person is wearing the cap or guarantee recording continues through playback. [BioSemi BDF file format](https://www.biosemi.com/faq/file_format.htm)

Studio pauses companion polling during playback and starts a new check after playback ends. The state is per visit. Select the current file again after a completed launch or a disconnect lasting over five seconds. Test Mode, local pilot runs and other recording backends keep their existing launch workflow. Turning the setting off restores manual operation. The existing Recording Reminder is configured independently.

## Build and compatibility

Run `./companion/build.ps1` on Windows with .NET Framework 4.x and Inno Setup. Use `-InnoCompiler` for a different compiler location and `-OutputDirectory` to choose the output folder. The installer and app are independent of the Studio and Python installations.

Studio ships a copy of the companion installer for offline transfer. When updating the
bundled companion, update the assembly versions in `companion/Window.cs` and the filename in
`src/fpvs_studio/companion_installer.py`. From the repository root, package the standalone
build with `python -m zipfile -c src/fpvs_studio/assets/recording-companion.zip <path-to-setup.exe>`.
Studio-only updates can reuse this archive.

**Check connection** requires companion 1.2 or later. Its authenticated `FPLK1` challenge
returns `connected -` without creating or refreshing a visit, choosing a recorder family
or returning a recording filename. Existing companions retain their prior acquisition
compatibility. Install the bundled version to add the independent connection check.

BioSemi uses the original v1 exchange and works with companion 1.0 or later. BrainVision needs companion 1.1 or later. An upgrade retains the existing pairing key. The cross-language regression in `tests/unit/test_recording_companion.py` runs the production peer and client together. A future incompatible protocol must have its own identifier and retain v1 support for installed companions.

BrainVision uses the same authenticated exchange with the distinct identifier `FPBV1`. A recorder change starts a fresh visit and clears previous readiness. BioSemi retains `FPVS1`.

Both requests and replies are ASCII datagrams. A request is `FPVS1 <visit> <nonce> <mac>`. The visit and per-request nonce are each 16 random bytes encoded as lowercase hex. The MAC is the lowercase hex HMAC-SHA256 over the preceding space-separated fields using the 16-byte pairing key. The reply adds `<state> <name>` after the nonce and signs all preceding fields in the same way. States are `waiting`, `idle`, `invalid` and `ready`. Name is a dash or, when ready, the UTF-8 basename encoded in Base64. The status and basename are authenticated and readable on the lab network. EEG samples, header contents, full paths and the pairing key stay off the wire. A companion serves one Studio visit at a time.

Studio compares the paired recorder with its bundled installer during the normal
authenticated exchange. Companion 1.3.3 and later report their version. Earlier
releases receive an update suggestion without an invented version number. On
the stimulus PC, **Check connection** offers to save the installer for transfer.
A version advisory does not change recording readiness or interrupt playback.
