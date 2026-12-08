"""Extract the native Graphify layer from an immutable SmartBird revision."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path, PurePosixPath


SOURCE_DIRS = ("apps/", "docs/", "firmware/", ".github/workflows/", "tools/graphify/")
ROOT_FILES = {".graphifyrc", ".graphifyignore", ".gitignore", "AGENTS.md", "README.md"}
GENERATED_DIRS = {".git", "graphify-out", "__pycache__", ".venv", "build", "dist"}


def write_json(path, data):
    path.write_bytes((json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True,
                                 allow_nan=False) + "\n").encode("utf-8"))


def git(directory, *args):
    return subprocess.check_output(["git", "-C", str(directory), *args])


def select_sources(tree):
    """Return regular Git blobs within the authored SmartBird corpus."""
    selected = {}
    for entry in tree.split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.decode("ascii").split()
        path = name.decode("utf-8")
        parts = PurePosixPath(path).parts
        if path.startswith("tools/graphify/data/"):
            continue
        if not (path in ROOT_FILES or path.startswith(SOURCE_DIRS)):
            continue
        if mode not in {"100644", "100755"} or kind != "blob":
            continue
        if GENERATED_DIRS.intersection(part.casefold() for part in parts):
            continue
        if any(part in {"..", "."} or ":" in part or "\\" in part for part in path.split("/")):
            raise ValueError(f"Caminho Git incompatível com a extração portátil: {path}")
        selected[path] = object_id
    return selected


def materialize(repository, revision, snapshot):
    sources = select_sources(git(repository, "ls-tree", "-r", "-z", revision))
    if ".graphifyrc" not in sources:
        raise ValueError("A revisão precisa conter a configuração .graphifyrc.")
    for path, object_id in sources.items():
        dest = snapshot / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as stream:
            stream.write(git(repository, "cat-file", "blob", object_id))
    return sources


def extract_revision(repository, revision, output):
    started = time.monotonic()
    report = {"status": "error", "revision": revision, "warnings": [], "errors": []}
    exit_code = 1
    try:
        with tempfile.TemporaryDirectory(prefix=".work-", dir=output) as directory:
            work = Path(directory).resolve()
            snapshot = work / "source"
            snapshot.mkdir()
            sources = materialize(repository, revision, snapshot)
            write_json(work / "input.json", {"revision": revision, "blobs": sources})
            home = work / "home"
            home.mkdir()
            env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "WINDIR")
                   if name in os.environ}
            env.update(USERPROFILE=str(home), HOME=str(home), TEMP=str(work), TMP=str(work),
                       TMPDIR=str(work), PYTHONUTF8="1", PYTHONHASHSEED="0")
            child = subprocess.run(
                [sys.executable, "-B", "-s", str(Path(__file__).with_name("native_extract.py"))],
                cwd=snapshot, env=env, capture_output=True, timeout=300, encoding="utf-8",
                errors="replace",
            )
            report.update(worker_exit_code=child.returncode, stdout=child.stdout, stderr=child.stderr)
            report["warnings"] = [line.strip() for line in (child.stdout + "\n" + child.stderr).splitlines()
                                  if "warning:" in line.lower()]
            details = work / "diagnostics.json"
            if details.is_file():
                report.update(json.loads(details.read_text(encoding="utf-8")))
            if child.returncode:
                raise RuntimeError("A extração estrutural falhou. Consulte stderr e errors neste relatório.")
            shutil.copyfile(work / "native.json", output / "native.json")
            report["status"] = "ok"
            exit_code = 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        if isinstance(error, subprocess.TimeoutExpired):
            report.update(stdout=(error.stdout or b"").decode("utf-8", errors="replace"),
                          stderr=(error.stderr or b"").decode("utf-8", errors="replace"))
        report["errors"].append(str(error))
    report["seconds"] = round(time.monotonic() - started, 3)
    write_json(output / "run.json", report)
    return exit_code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--output", type=Path, required=True,
                        help="Novo diretório para resultados, fora da árvore de trabalho.")
    args = parser.parse_args(argv)
    try:
        repository = Path(os.fsdecode(git(args.repo, "rev-parse", "--show-toplevel").rstrip(b"\r\n"))).resolve()
        revision = git(repository, "rev-parse", "--verify", "--end-of-options",
                       f"{args.revision}^{{commit}}").decode("ascii").strip()
        output = args.output.resolve()
        if output.is_relative_to(repository):
            parser.error("--output precisa ficar fora da árvore de trabalho.")
        output.mkdir()
    except (OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    try:
        result = extract_revision(repository, revision, output)
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    print(output / "run.json", file=sys.stderr if result else sys.stdout)
    return result


if __name__ == "__main__":
    sys.exit(main())
