"""Fingerprint Studio's compiled sessions and runs without launching or saving a session.

Run both checkouts against the same project directories using one script and Python environment.

    python scripts/fingerprint_compiler.py --checkout ../studio-main study1 study2 > main.json
    python scripts/fingerprint_compiler.py --checkout . study1 study2 > trial.json
    git diff --no-index main.json trial.json

Each result hashes the exact UTF-8 bytes of model_dump_json() or records a rejection.
A project supplies its own seeds. A legacy file without a session seed uses zero in
memory so both checkouts receive the same input. The project files are read-only.
A matching rejection is evidence of matching error behavior. The command exits
successfully when it has produced the comparison report, including any rejections.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pydantic import BaseModel

    from fpvs_studio.core.models import Condition, ProjectFile


def error_result(exc: Exception, root: Path, checkout: Path) -> dict[str, str]:
    message = str(exc)
    for path, label in ((root, "<project>"), (checkout, "<checkout>")):
        for prefix in (str(path).replace("\\", "\\\\"), str(path), path.as_posix()):
            message = message.replace(prefix, label)
    return {"error": type(exc).__name__, "message": message}


def fingerprint(
    project: ProjectFile, root: Path, checkout: Path, hz: float,
    *, condition: Condition | None = None, standalone: bool = False,
) -> dict[str, object]:
    from fpvs_studio.core.compiler import compile_run_spec, compile_session_plan
    from fpvs_studio.core.randomization import (
        configured_randomization_seeds,
        supports_independent_randomization,
    )

    selected = [condition] if condition is not None else project.conditions
    record: dict[str, object] = {"kind": "full_session"}
    if condition is not None:
        record.update(kind="run" if standalone else "selected_session",
                      condition_id=condition.condition_id)
    try:
        seeds = (configured_randomization_seeds(project)
                 if supports_independent_randomization(project, selected) else None)
        seed = project.settings.session.session_seed
        model: BaseModel
        if standalone and condition is not None:
            model = compile_run_spec(
                project, project_root=root, refresh_hz=hz, random_seed=seed, resolved_seeds=seeds,
                condition_id=condition.condition_id, run_id="fingerprint-run",
            )
        else:
            model = compile_session_plan(
                project, project_root=root, refresh_hz=hz, random_seed=seed, resolved_seeds=seeds,
                condition_ids=[condition.condition_id] if condition is not None else None,
                session_id="fingerprint-session",
            )
        data = model.model_dump_json().encode("utf-8")
        record.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    except Exception as exc:
        record.update(error_result(exc, root, checkout))
    return record


def project_report(root: Path, checkout: Path, refresh_hz: float | None) -> dict[str, object]:
    from fpvs_studio.core.paths import project_json_path
    from fpvs_studio.core.serialization import load_project_file

    try:
        project = load_project_file(project_json_path(root))
    except Exception as exc:
        return {"directory": root.name, "load": error_result(exc, root, checkout)}
    session = project.settings.session
    # Old files can omit the seed. Studio would generate one at load time.
    if "session_seed" not in session.model_fields_set:
        session.session_seed = 0
    hz = refresh_hz or project.settings.display.preferred_refresh_hz or 60.0
    records = [fingerprint(project, root, checkout, hz)]
    for condition in project.conditions:
        records.append(fingerprint(
            project, root, checkout, hz, condition=condition, standalone=True,
        ))
        records.append(fingerprint(project, root, checkout, hz, condition=condition))
    return {"project_id": project.meta.project_id, "refresh_hz": hz, "results": records}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--checkout", type=Path, required=True, help="Studio source checkout")
    parser.add_argument("--refresh-hz", type=float,
                        help="override project refresh rate (default 60 Hz if unset)")
    parser.add_argument("projects", type=Path, nargs="+", help="roots containing project.json")
    args = parser.parse_args()
    checkout = args.checkout.resolve()
    source = checkout / "src"
    if not (source / "fpvs_studio" / "core" / "compiler.py").is_file():
        parser.error("--checkout must point to an FPVS Studio source checkout")
    if args.refresh_hz is not None and (not math.isfinite(args.refresh_hz) or args.refresh_hz <= 0):
        parser.error("--refresh-hz must be finite and positive")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source))
    reports = [project_report(root.resolve(), checkout, args.refresh_hz) for root in args.projects]
    json.dump(reports, sys.stdout, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
