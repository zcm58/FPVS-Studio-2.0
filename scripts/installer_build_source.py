"""Bind the prebuilt Studio payload and final release artifacts to the build commit."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from build_installer_inventory import (
    Inventory,
    inventory_bundle,
    read_manifest_file,
    serialize_manifest,
    sha256_file,
    validate_sha256,
    validate_version,
)
from check_build_dll_origins import write_build_receipt


def bundle_receipt(source: str, version: str, inventory: Inventory) -> dict[str, object]:
    # The installer stage rebuilds Updater/ separately from the authorized checkout.
    studio = Inventory(
        {p: h for p, h in inventory.files.items() if not p.casefold().startswith("updater/")}
    )
    manifest = serialize_manifest(studio, kind="current", version=version)
    return {
        "schema_version": 1,
        "source_commit": source,
        "version": version,
        "studio_bundle_sha256": hashlib.sha256(manifest.encode("utf-8")).hexdigest(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_subparsers(dest="operation", required=True)
    for name in ("record-bundle", "verify-bundle", "record-installer"):
        command = operations.add_parser(name)
        command.add_argument("receipt", type=Path)
        command.add_argument("source_commit")
        command.add_argument("version", type=validate_version)
        command.add_argument("payload", type=Path, help="Studio bundle or current-owned-files.txt")
        if name == "record-installer":
            command.add_argument("dll_audit", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", args.source_commit):
        parser.error("Expected the full build commit.")
    if args.operation == "record-installer":
        assets = json.loads(args.dll_audit.read_text(encoding="utf-8"))["assets"]
        result = {
            "schema_version": 1,
            "repository": "zcm58/FPVS-Studio-2.0",
            "source_commit": args.source_commit,
            "version": args.version,
            "setup_sha256": validate_sha256(
                assets[f"FPVS-Studio-Setup-{args.version}.exe"]["sha256"]
            ),
            "update_sha256": validate_sha256(
                assets[f"FPVS-Studio-Update-{args.version}.json"]["sha256"]
            ),
            "target_inventory_sha256": sha256_file(args.payload),
        }
    elif args.operation == "verify-bundle":
        _, inventory = read_manifest_file(args.payload, expected_kind="current")
        expected = bundle_receipt(args.source_commit, args.version, inventory)
        if json.loads(args.receipt.read_text(encoding="utf-8")) != expected:
            parser.exit(
                1, "Studio bundle differs from its build receipt. Rebuild with build_exe.ps1.\n"
            )
        return
    else:
        result = bundle_receipt(args.source_commit, args.version, inventory_bundle(args.payload))
    write_build_receipt(args.receipt, (json.dumps(result, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
