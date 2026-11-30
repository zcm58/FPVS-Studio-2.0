# Studio 3.1.8 Windows release

Status: Active

Release the Trigger Tester retry fix from main as a full Windows installer.
The release also includes the change that opens an up-to-date participant
results workbook directly. Use the existing Python 3.10 release environment.

1. Confirm package metadata, run the packaging and updater checks, and verify
   the tagged source on Windows and macOS.
2. Build the full installer and update manifest. Verify packaged Studio, the
   native libraries, and the hashes of all four draft assets.
3. Verify fresh installation, upgrade from 3.1.7 and uninstall in the hosted
   Windows acceptance workflow. Check the published asset attestations and
   the updater's selection after publication.
4. Upgrade the regular workstation installation. Launch its executable and
   verify the running path, installed version and binary hash.
