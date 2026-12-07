"""Stage and publish Windows Studio installers built from canonical main."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "zcm58/FPVS-Studio-2.0"
GH_REPOSITORY = f"github.com/{REPOSITORY}"
API = f"repos/{REPOSITORY}"
WORKFLOW = ".github/workflows/windows-installer-acceptance.yml"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


def command(*args: str) -> str:
    if args[:2] == ("gh", "api"):
        args = (*args, "--hostname", "github.com")
    return subprocess.run(
        args, cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ).stdout.strip()


def api(endpoint: str) -> dict:
    return json.loads(command("gh", "api", f"{API}/{endpoint}"))


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def guard_main() -> str:
    shell = shutil.which("pwsh") or "powershell"
    return command(shell, "-NoProfile", "-File", str(ROOT / "scripts/assert_installer_main.ps1"))


def check_refs(tag: str, sha: str) -> None:
    if re.fullmatch(r"[0-9a-f]{40}", sha) is None:
        raise ValueError("The source guard must return the full canonical main commit.")
    refs = ("refs/heads/main", f"refs/tags/{tag}^{{}}")
    remote = command(
        "git", "ls-remote", "--exit-code", f"https://github.com/{REPOSITORY}.git", *refs
    )
    if set(remote.splitlines()) != {f"{sha}\t{ref}" for ref in refs}:
        raise ValueError("Canonical main and the annotated release tag must both match the build.")


def local_build(label: str, sha: str) -> tuple[dict, Path, dict]:
    # This check also applies the build label and safe output path rules before opening files.
    shell = shutil.which("pwsh") or "powershell"
    verify = [shell, "-NoProfile", "-File", str(ROOT / "scripts/check_release_dll_origins.ps1")]
    if label:
        verify.extend(("-BuildLabel", label))
    command(*verify)
    inventory = ROOT / "build" / label / "installer-inventory"
    installers = ROOT / "dist" / label / "installer"
    source = read_json(inventory / "installer-source.json")
    assets = read_json(inventory / "dll-origin-audit.json")["assets"]
    version = source["version"]
    if (
        source["schema_version"] != 1
        or source["repository"] != REPOSITORY
        or source["source_commit"] != sha
        or not re.fullmatch(VERSION, version)
    ):
        raise ValueError("The installer source receipt must identify this canonical main build.")
    setup = f"FPVS-Studio-Setup-{version}.exe"
    manifest = f"FPVS-Studio-Update-{version}.json"
    update = read_json(installers / manifest)
    payloads = {setup, manifest}
    for patch in update["patches"]:
        expected = f"FPVS-Studio-Patch-{patch['from_version']}-to-{version}.exe"
        if not re.fullmatch(VERSION, patch["from_version"]) or patch["asset_name"] != expected:
            raise ValueError("Invalid Studio patch name in the update manifest.")
        payloads.add(expected)
    if set(assets) != payloads | {f"{name}.sha256" for name in payloads}:
        raise ValueError(
            "The release directory must contain exactly the declared assets and checksums."
        )
    inventory_digest = hashlib.sha256(
        (inventory / "current-owned-files.txt").read_bytes()
    ).hexdigest()
    if (
        update["target_version"] != version
        or assets[setup]["sha256"] != source["setup_sha256"]
        or assets[manifest]["sha256"] != source["update_sha256"]
        or inventory_digest != source["target_inventory_sha256"]
    ):
        raise ValueError("The current asset and inventory digests differ from the source receipt.")
    return source, installers, assets


def find_release(tag: str) -> dict | None:
    # The public by-tag REST endpoint omits drafts. List as the authenticated maintainer.
    pages = json.loads(
        command("gh", "api", "--paginate", "--slurp", f"{API}/releases?per_page=100")
    )
    matches = [release for page in pages for release in page if release["tag_name"] == tag]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous GitHub releases for {tag}.")
    return matches[0] if matches else None


def asset_ids(rows: list[dict], expected: dict, *, partial: bool = False) -> dict[str, int]:
    ids = {}
    for asset in rows:
        name = asset["name"]
        local = expected.get(name)
        if (
            name in ids
            or not local
            or asset["digest"] != "sha256:" + local["sha256"]
            or asset["size"] != local["size_bytes"]
        ):
            raise ValueError(f"Unexpected or mismatched remote release asset: {name}")
        ids[name] = asset["id"]
    if not partial and set(ids) != set(expected):
        raise ValueError("The draft is missing one or more release assets.")
    return ids


def release_ids(release: dict, expected: dict, *, partial: bool = False) -> dict[str, int]:
    if release["prerelease"] or any(row["state"] != "uploaded" for row in release["assets"]):
        raise ValueError("Expected a stable Studio release with completed uploads.")
    return asset_ids(release["assets"], expected, partial=partial)


def stage(tag: str, sha: str, directory: Path, assets: dict, notes: Path) -> None:
    if not notes.is_file():
        raise ValueError("Supply release notes with --notes-file.")
    release = find_release(tag)
    if release is None:
        command(
            "gh",
            "release",
            "create",
            tag,
            "--repo",
            GH_REPOSITORY,
            "--draft",
            "--verify-tag",
            "--target",
            sha,
            "--title",
            f"FPVS Studio {tag[1:]}",
            "--notes-file",
            str(notes.resolve()),
        )
        release = find_release(tag)
    if release is None or not release["draft"]:
        raise ValueError("Staging requires an unpublished draft.")
    present = release_ids(release, assets, partial=True)
    missing = [str(directory / name) for name in sorted(assets.keys() - present.keys())]
    if missing:
        command("gh", "release", "upload", tag, *missing, "--repo", GH_REPOSITORY)
    refreshed = api(f"releases/{release['id']}")
    if refreshed["tag_name"] != tag or not refreshed["draft"]:
        raise ValueError("The target release changed while staging.")
    release_ids(refreshed, assets)
    sys.stdout.write(f"Verified draft {tag} and {len(assets)} assets.\n")


def acceptance(run_id: int, sha: str) -> dict:
    run = api(f"actions/runs/{run_id}")
    if (
        run["id"] != run_id
        or run["repository"]["full_name"] != REPOSITORY
        or run["path"] != WORKFLOW
        or run["event"] != "workflow_dispatch"
        or run["head_branch"] != "main"
        or run["head_sha"] != sha
        or run["status"] != "completed"
        or run["conclusion"] != "success"
    ):
        raise ValueError(
            "Require a successful main Windows installer acceptance run at the build commit."
        )
    with tempfile.TemporaryDirectory(prefix="studio-release-") as temp:
        command(
            "gh",
            "run",
            "download",
            str(run_id),
            "--repo",
            GH_REPOSITORY,
            "--name",
            f"studio-publication-receipt-{run['run_attempt']}",
            "--dir",
            temp,
        )
        return read_json(Path(temp) / "release-assets.json")


def check_accepted(release: dict, source: dict, assets: dict, receipt: dict) -> None:
    ids = release_ids(release, assets)
    if (
        receipt["target_release_id"] != release["id"]
        or receipt["target_version"] != source["version"]
        or receipt["source_commit"] != source["source_commit"]
        or receipt["target_inventory_sha256"] != source["target_inventory_sha256"]
    ):
        raise ValueError("The hosted acceptance receipt identifies another draft or build.")
    if ids != asset_ids(receipt["target_assets"], assets):
        raise ValueError("The draft assets were replaced after acceptance.")


def publish(tag: str, source: dict, directory: Path, assets: dict, run_id: int) -> None:
    receipt = acceptance(run_id, source["source_commit"])
    release = api(f"releases/{int(receipt['target_release_id'])}")
    if release["tag_name"] != tag:
        raise ValueError("The accepted release tag has changed.")
    check_accepted(release, source, assets, receipt)
    if release["draft"]:
        check_refs(tag, source["source_commit"])
        if api("immutable-releases").get("enabled") is not True:
            raise ValueError("Enable immutable releases before publishing the installer.")
        # Address the verified draft by ID. A retry verifies a published release read-only.
        command("gh", "api", "-X", "PATCH", f"{API}/releases/{release['id']}", "-F", "draft=false")
    published = api(f"releases/{release['id']}")
    if published["draft"] or not published["immutable"] or published["tag_name"] != tag:
        raise ValueError("GitHub has not confirmed immutable publication for this tag.")
    check_accepted(published, source, assets, receipt)
    command("gh", "release", "verify", tag, "--repo", GH_REPOSITORY)
    for name in sorted(assets):
        command(
            "gh", "release", "verify-asset", tag, str(directory / name), "--repo", GH_REPOSITORY
        )
    sys.stdout.write(f"Verified immutable release {tag} and {len(assets)} asset attestations.\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    staging = actions.add_parser("stage", help="create or resume a stable draft")
    staging.add_argument("--notes-file", type=Path, required=True)
    publishing = actions.add_parser(
        "publish", help="publish a tested draft and verify its attestation"
    )
    publishing.add_argument("--acceptance-run", type=int, required=True)
    for action in (staging, publishing):
        action.add_argument(
            "--build-label", default="", help="the label passed to build_release.ps1"
        )
    args = parser.parse_args()
    sha = guard_main()
    source, directory, assets = local_build(args.build_label, sha)
    tag = f"v{source['version']}"
    check_refs(tag, sha)
    if args.action == "stage":
        stage(tag, sha, directory, assets, args.notes_file)
    else:
        publish(tag, source, directory, assets, args.acceptance_run)


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"Studio release failed: {error}")
