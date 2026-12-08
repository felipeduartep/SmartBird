"""Worker for structural extraction. Its current directory is a disposable snapshot."""

import json
import sys
import time
from copy import deepcopy
from importlib.metadata import version
from pathlib import Path, PurePosixPath, PureWindowsPath

from update_graphify import write_json
from validate_graphify import SKETCHES, SKETCH_FUNCTION


PATH_FIELDS = {"source_file", "target_file", "definition_file", "file"}
PATH_LISTS = {"_cpp_reconcile_files"}
KNOWN_SELF_LOOPS = {
    ("apps/web/app.js", "L802", "apps_web_app_review"),
    ("apps/web/app.js", "L845", "apps_web_app_renderhistory"),
    ("apps/web/app.js", "L1005", "apps_web_app_render"),
    ("firmware/esp8266/esp8266.ino", "L763", "firmware_esp8266_esp8266_loop"),
}


def relative_source(value, snapshot):
    """Keep repository paths independent of the platform and scratch directory."""
    path_type = PureWindowsPath if PureWindowsPath(value).drive else PurePosixPath
    raw = value if path_type is PureWindowsPath else value.replace("\\", "/")
    path = path_type(raw)
    if path.anchor:
        try:
            path = path.relative_to(path_type(str(snapshot)))
        except ValueError as error:
            raise ValueError(f"Origem fora do snapshot: {value}") from error
    if ".." in path.parts:
        raise ValueError(f"Origem fora do snapshot: {value}")
    return path.as_posix() if path.parts else ""


def normalize_paths(value, snapshot):
    if isinstance(value, list):
        return [normalize_paths(item, snapshot) for item in value]
    if not isinstance(value, dict):
        return value
    normalized = {}
    for key, item in value.items():
        if key in PATH_FIELDS and isinstance(item, str):
            normalized[key] = relative_source(item, snapshot)
        elif key in PATH_LISTS and isinstance(item, list):
            normalized[key] = [relative_source(path, snapshot) for path in item]
        else:
            normalized[key] = normalize_paths(item, snapshot)
    return normalized


def verify_environment():
    lock = Path(__file__).with_name("requirements.lock")
    dependencies = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            package, expected = line.split("==")
            installed = version(package)
            if installed != expected:
                raise RuntimeError(f"{package}: versão {installed} instalada, esperada {expected}.")
            dependencies[package] = installed
    return dependencies


def sketch_inventory(nodes, snapshot):
    inventory = {}
    for sketch in SKETCHES:
        source = (snapshot / sketch).read_text(encoding="utf-8-sig")
        expected = {m["name"]: source.count("\n", 0, m.start()) + 1
                    for m in SKETCH_FUNCTION.finditer(source)}
        detected = {}
        for node in nodes:
            label = node["label"]
            if node.get("source_file") == sketch and label.endswith("()"):
                detected.setdefault(label[:-2], []).append(node.get("source_location"))
        duplicates = sorted(name for name in expected if len(detected.get(name, [])) > 1)
        missing = sorted(expected.keys() - detected.keys())
        mislocated = sorted(name for name in ("setup", "loop") if name in expected and name in detected
                            and detected[name] != [f"L{expected[name]}"])
        inventory[sketch] = {"expected": expected, "detected": detected, "missing": missing,
                             "duplicates": duplicates, "mislocated_entry_points": mislocated,
                             "ok": ({"setup", "loop"} <= expected.keys()
                                    and not (missing or duplicates or mislocated))}
    return inventory


def stable_order(items):
    return sorted(items, key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True))


def normalize_missing_file_ids(nodes, edges, snapshot):
    """Strip machine-local prefixes from Graphify's absent-file placeholders."""
    from graphify.extractors.base import _make_id

    prefix = _make_id(str(snapshot)) + "_"
    ids = {node["id"] for node in nodes}
    for edge in edges:
        value = edge["target"]
        if edge["relation"] == "references" and value not in ids and value.startswith(prefix):
            # Keep the unresolved endpoint. The compositor reports the broken link.
            edge["target"] = "missing_file:" + value.removeprefix(prefix)


def run(snapshot, workspace):
    started = time.monotonic()
    dependencies = verify_environment()
    from graphify.build import build_from_json
    from graphify.detect import detect
    from graphify.extract import _get_extractor, extract

    manifest = json.loads((workspace / "input.json").read_text(encoding="utf-8"))
    detection = detect(snapshot, follow_symlinks=False, google_workspace=False, cache_root=snapshot)
    if detection.get("walk_errors"):
        raise RuntimeError(f"Falhas de leitura no snapshot: {detection['walk_errors']}")
    buckets = detection["files"]
    files = sorted(
        (Path(f) for kind in ("code", "document", "paper") for f in buckets[kind]
         if kind == "code" or _get_extractor(Path(f)) is not None),
        key=lambda path: relative_source(str(path), snapshot),
    )
    if not files:
        raise RuntimeError("Nenhuma fonte estrutural foi detectada.")
    raw = extract(files, root=snapshot, cache_root=snapshot, parallel=False)
    nodes, edges = (normalize_paths(raw[kind], snapshot) for kind in ("nodes", "edges"))
    normalize_missing_file_ids(nodes, edges, snapshot)
    hyperedges = normalize_paths(raw.get("hyperedges", []), snapshot)
    failed = sorted(relative_source(str(path), snapshot) for path in raw["failed_sources"])
    skipped = sorted(relative_source(str(path), snapshot) for path in raw["skipped_sources"])
    extraction = {"nodes": nodes, "edges": edges, "hyperedges": hyperedges}
    # This projection is for comparison with previous investigations. The raw
    # extraction is the handoff because the Graphify DiGraph folds parallel edges.
    projection = build_from_json(deepcopy(extraction), directed=True, root=snapshot)
    inventory = sketch_inventory(nodes, snapshot)
    loops = [dict(source=e["source"], source_file=e.get("source_file"),
                  source_location=e.get("source_location"), relation=e.get("relation"),
                  known=(e.get("source_file"), e.get("source_location"), e["source"]) in KNOWN_SELF_LOOPS)
             for e in edges if e["source"] == e["target"]]
    errors = [f"Falha estrutural em {path}" for path in failed]
    errors.extend(f"Inventário estrutural incompleto: {path}" for path, result in inventory.items()
                  if not result["ok"])
    if not nodes:
        errors.append("A extração retornou zero nós.")
    diagnostics = {
        "errors": errors,
        "metrics": {"snapshot_files": len(manifest["blobs"]), "extract_targets": len(files),
                    "native_nodes": len(nodes), "native_edges": len(edges),
                    "native_hyperedges": len(hyperedges), "projected_nodes": len(projection),
                    "projected_edges": projection.number_of_edges()},
        "sketches": inventory,
        "self_loops": stable_order(loops),
        "failed_sources": failed,
        "skipped_sources": skipped,
        "extraction_seconds": round(time.monotonic() - started, 3),
    }
    write_json(workspace / "diagnostics.json", diagnostics)
    if errors:
        return 1
    ids = {node["id"] for node in nodes}
    referenced = {edge[key] for edge in edges for key in ("source", "target")}
    write_json(workspace / "native.json", {
        "schema_version": 1,
        "layer": "native",
        "revision": manifest["revision"],
        "generator": {"name": "graphify", "version": dependencies["graphifyy"],
                      "dependencies": dependencies},
        "directed": True,
        "input_blobs": manifest["blobs"],
        "extract_targets": [relative_source(str(path), snapshot) for path in files],
        "unresolved_endpoints": sorted(referenced - ids),
        **{kind: stable_order(items) for kind, items in extraction.items()},
    })
    return 0


if __name__ == "__main__":
    snapshot = Path.cwd()
    sys.exit(run(snapshot, snapshot.parent))
