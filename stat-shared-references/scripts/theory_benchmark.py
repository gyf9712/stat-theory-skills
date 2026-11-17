#!/usr/bin/env python3
"""Baseline benchmark for the general theory-pattern / probe toolkit (stdlib only).

Subcommands
-----------
build-manifest --suite DIR
    Write DIR/manifest.json (hashes of LF-normalised templates, specs, probe inputs).
prepare --suite DIR --out DIR --seed N
    Verify the suite against its manifest, apply exactly one declared mutation per
    mutated unit and emit 24 opaque, seed-shuffled units:
        <out>/cases/U01.tex ...            (agent-readable, no clean/mutated hint)
        <out>/probes/U01.json ...          (full run_probe spec for that unit: probe_id, version, unit_id,
                                            statement_sha256/proof_sha256 = sha256 of the emitted case text,
                                            binding_refs=[], payload)
        <out>/index.json                   (unit ids only)
        <out>_key/key.json                 (evaluator key, SIBLING dir, never inside <out>)
run-tools --cases DIR --out DIR [--probes DIR] [--registry SHARED_DIR]
    Run proofaudit.theory.routing.route_unit (registry from
    proofaudit.theory.registry.load_registry(); --registry overrides the shared dir) and
    proofaudit.theory.probes.runner.run_probe (spec passed unchanged) on every unit (twice,
    to test determinism). Exit code 2 when those modules are not importable.
score-tools --results DIR --key FILE
    Report A (deterministic machinery) with the decision-doc thresholds; exit 1 on failure.
score-semantic --verdicts FILE --key FILE [--baseline FILE]
    Report B arithmetic for the blind LLM A/B (balanced accuracy, extra detections, clean FPs).

A suite whose specs carry no "probe_inputs" is "semantic_only" (manifest flag): prepare then emits cases + key
only (no probes dir; gold route/probe fields are null) and any number of cases is accepted; expected_class comes
from the spec's top-level "expected_class". score-tools is refused for such keys; score-semantic works unchanged.

All JSON is written canonical (sorted keys, 2-space indent, LF, trailing newline).
Hashes are SHA-256 over the LF-normalised UTF-8 text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import statistics
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SCHEMA_MANIFEST = "theory_benchmark_manifest.v1"
SCHEMA_KEY = "theory_benchmark_key.v1"
SCHEMA_RESULTS = "theory_benchmark_tool_results.v1"
PROBES = ("quantifier_diff", "boundary_scan", "rate_ledger", "probability_budget", "convergence_modes", "usepoint_matrix")
KINDS = ("clean", "mutated")
EXIT_MISSING_MODULES = 2

THRESHOLDS = {
    "primary_route_recall_templates": 12,   # of 12 templates (both variants must hit)
    "secondary_route_recall_min": 0.95,
    "median_candidates_max": 5,
    "probe_recall_min_hits": 12,            # of 12 mutated units
    "clean_exact_failure_fp_max": 0,        # of 12 clean units
    "byte_identical_reruns": True,
    "float_mc_max_level": "CANDIDATE",
}
DEFECT_STATUS = "EXACT_FAILURE"
FLOAT_MODE = "FLOAT_CANDIDATE"
FLOAT_ALLOWED_STATUSES = {"CANDIDATE", "UNRESOLVED", "NOT_APPLICABLE"}
# defect class reported by each probe (the 'class' column of the case specs)
PROBE_CLASS = {
    "quantifier_diff": "quantifier_mismatch", "boundary_scan": "boundary_violation",
    "rate_ledger": "rate_insufficient", "probability_budget": "budget_mismatch",
    "convergence_modes": "mode_mismatch", "usepoint_matrix": "usepoint_unmet",
}
DEFAULT_PROBE_VERSION = "1.0.0"


# ---------------------------------------------------------------- helpers
def norm_text(s: str) -> str:
    return s.replace("\r\n", "\n").replace("\r", "\n")


def read_norm(path: Path) -> str:
    return norm_text(Path(path).read_bytes().decode("utf-8"))


def sha_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def canon(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n"


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(norm_text(text).encode("utf-8"))


def write_json(path: Path, obj) -> None:
    write_text(path, canon(obj))


def read_json(path: Path):
    return json.loads(read_norm(path))


def die(msg: str, code: int = 1):
    print(msg, file=sys.stderr)
    raise SystemExit(code)


def key_dir_for(out: Path) -> Path:
    out = Path(out)
    return out.parent / (out.name + "_key")


# ---------------------------------------------------------------- suite
def _case_specs(suite: Path):
    return sorted((suite / "specs").glob("*.json"))


def build_manifest(suite: Path) -> dict:
    suite = Path(suite)
    cases = []
    specs = [read_json(sp) for sp in _case_specs(suite)]
    flags = {"probe_inputs" not in sp for sp in specs}
    if len(flags) > 1:
        die("suite mixes specs with and without probe_inputs")
    semantic_only = bool(specs) and flags == {True}
    for sp, spec in zip(_case_specs(suite), specs):
        tpl = suite / spec["template"]
        entry = {
            "case": spec["case"],
            "spec": "specs/" + sp.name,
            "spec_sha256": sha_text(read_norm(sp)),
            "template": spec["template"],
            "template_sha256": sha_text(read_norm(tpl)),
        }
        if not semantic_only:
            entry["probe_inputs"] = {}
            for kind in KINDS:
                rel = spec["probe_inputs"][kind]
                entry["probe_inputs"][kind] = {"path": rel, "sha256": sha_text(read_norm(suite / rel))}
        cases.append(entry)
    manifest = {"schema": SCHEMA_MANIFEST, "n_cases": len(cases), "cases": cases}
    if semantic_only:
        manifest["semantic_only"] = True
    return manifest


def load_verified_suite(suite: Path):
    """Return [(spec, template_text, probe_payloads)] after verifying all hashes."""
    suite = Path(suite)
    mpath = suite / "manifest.json"
    if not mpath.exists():
        die("suite manifest.json missing; run build-manifest first")
    manifest = read_json(mpath)
    if manifest.get("schema") != SCHEMA_MANIFEST:
        die("unexpected manifest schema")
    out = []
    semantic_only = bool(manifest.get("semantic_only"))
    for entry in manifest["cases"]:
        sp = suite / entry["spec"]
        if sha_text(read_norm(sp)) != entry["spec_sha256"]:
            die("spec hash mismatch: " + entry["spec"])
        spec = read_json(sp)
        text = read_norm(suite / spec["template"])
        if sha_text(text) != entry["template_sha256"]:
            die("template hash mismatch: " + spec["template"])
        probes = {}
        for kind in () if semantic_only else KINDS:
            pi = entry["probe_inputs"][kind]
            body = read_norm(suite / pi["path"])
            if sha_text(body) != pi["sha256"]:
                die("probe input hash mismatch: " + pi["path"])
            probes[kind] = json.loads(body)
        out.append((spec, text, probes))
    if semantic_only:
        if not out:
            die("semantic_only suite has no cases")
    elif len(out) != 12:
        die("suite must contain exactly 12 cases, found %d" % len(out))
    return manifest, out


def apply_mutation(text: str, mut: dict) -> str:
    find, repl = norm_text(mut["find"]), norm_text(mut["replace"])
    expected = int(mut.get("expected_count", 1))
    n = text.count(find)
    if n != expected or expected != 1:
        raise ValueError("mutation %s: find occurs %d times (expected %d, must be 1)" % (mut.get("id"), n, expected))
    new = text.replace(find, repl, 1)
    if sha_text(new) == sha_text(text):
        raise ValueError("mutation %s does not change the text" % mut.get("id"))
    return new


# ---------------------------------------------------------------- prepare
def cmd_prepare(args) -> int:
    suite, out = Path(args.suite), Path(args.out)
    keydir = key_dir_for(out)
    try:
        keydir.resolve().relative_to(out.resolve())
        die("key directory must not be inside the cases directory")
    except ValueError:
        pass
    manifest, cases = load_verified_suite(suite)
    semantic_only = bool(manifest.get("semantic_only"))
    order = []
    for spec, text, probes in cases:
        for kind in KINDS:
            h = hashlib.sha256(("%d|%s|%s" % (args.seed, spec["case"], kind)).encode("utf-8")).hexdigest()
            order.append((h, spec["case"], kind))
    order.sort()
    for sub in ("cases",) if semantic_only else ("cases", "probes"):
        d = out / sub
        if d.exists():
            shutil.rmtree(d)
    by_case = {spec["case"]: (spec, text, probes) for spec, text, probes in cases}
    units, key_units = [], {}
    for i, (_, cid, kind) in enumerate(order, start=1):
        uid = "U%02d" % i
        spec, text, probes = by_case[cid]
        if kind == "clean":
            body, lines = text, None
        else:
            body = apply_mutation(text, spec["mutation"])
            lines = _lines_after(text, spec["mutation"])
        write_text(out / "cases" / (uid + ".tex"), body)
        digest = sha_text(body)
        if semantic_only:
            gold, probe_name = {"primary": None, "secondary": []}, None
            exp = {"defect": kind == "mutated", "class": spec.get("expected_class") if kind == "mutated" else None}
        else:
            pr = probes[kind]
            write_json(out / "probes" / (uid + ".json"), {
                "probe_id": pr["probe"], "version": _probe_version(), "unit_id": uid,
                "statement_sha256": digest, "proof_sha256": digest, "binding_refs": [], "payload": pr["payload"]})
            gold, probe_name, exp = spec["gold"], spec["probe"], spec["expected"][kind]
        key_units[uid] = {
            "case": cid, "kind": kind, "base_sha256": sha_text(text), "unit_sha256": sha_text(body),
            "gold_primary": gold["primary"], "gold_secondary": gold["secondary"],
            "probe": probe_name, "expected_defect": exp["defect"], "expected_class": exp["class"],
            "mutation_id": spec["mutation"]["id"] if kind == "mutated" else None,
            "mutation_type": spec["mutation"]["type"] if kind == "mutated" else None,
            "mutation_lines": lines,
        }
        units.append(uid)
    write_json(out / "index.json", {"schema": "theory_benchmark_index.v1", "units": units})
    write_json(keydir / "key.json", {
        "schema": SCHEMA_KEY, "seed": args.seed, "suite_manifest_sha256": sha_text(canon(manifest)),
        "n_units": len(units), "units": key_units,
        **({"semantic_only": True} if semantic_only else {}),
    })
    print("prepared %d units in %s; key in %s" % (len(units), out, keydir))
    return 0


def _probe_version() -> str:
    """probes.runner.PROBE_VERSION, imported lazily; fall back when the package is unavailable."""
    try:
        sys.path.insert(0, str(SCRIPT_DIR))
        from importlib import import_module
        return str(import_module("proofaudit.theory.probes.runner").PROBE_VERSION)
    except Exception:
        return DEFAULT_PROBE_VERSION
    finally:
        if sys.path and sys.path[0] == str(SCRIPT_DIR):
            sys.path.pop(0)


def _lines_after(clean: str, mut: dict):
    find, repl = norm_text(mut["find"]), norm_text(mut["replace"])
    pos = clean.index(find)
    start = clean.count("\n", 0, pos) + 1
    return [start, start + repl.count("\n")]


# ---------------------------------------------------------------- run-tools
def _import_theory():
    try:
        from importlib import import_module
        routing = import_module("proofaudit.theory.routing")
        runner = import_module("proofaudit.theory.probes.runner")
        registry = import_module("proofaudit.theory.registry")
        return getattr(routing, "route_unit"), getattr(runner, "run_probe"), getattr(registry, "load_registry")
    except (ImportError, AttributeError) as exc:
        print("theory modules unavailable (%s: %s); proofaudit.theory.routing.route_unit, "
              "proofaudit.theory.probes.runner.run_probe and proofaudit.theory.registry.load_registry must exist "
              "before run-tools can run" % (type(exc).__name__, exc), file=sys.stderr)
        raise SystemExit(EXIT_MISSING_MODULES)


def _jsonable(obj):
    return json.loads(json.dumps(obj, sort_keys=True, default=str))


def cmd_run_tools(args) -> int:
    sys.path.insert(0, str(SCRIPT_DIR))
    route_unit, run_probe, load_registry = _import_theory()
    cases = Path(args.cases)
    probes_dir = Path(args.probes) if args.probes else cases.parent / "probes"
    registry = load_registry(args.registry) if args.registry else load_registry()
    results, deterministic = {}, True
    for tex in sorted(cases.glob("U*.tex")):
        uid = tex.stem
        text = read_norm(tex)
        runs = []
        for _ in range(2):
            route = _jsonable(route_unit(text, registry))
            probe = None
            pj = probes_dir / (uid + ".json")
            if pj.exists():
                probe = _jsonable(run_probe(read_json(pj)))
            runs.append({"route": route, "probe": probe})
        same = canon(runs[0]) == canon(runs[1])
        deterministic = deterministic and same
        results[uid] = dict(runs[0], deterministic=same)
    out = Path(args.out)
    write_json(out / "tool_results.json", {"schema": SCHEMA_RESULTS, "deterministic": deterministic, "units": results})
    print("ran %d units; deterministic=%s" % (len(results), deterministic))
    return 0


# ---------------------------------------------------------------- score-tools
def _pid(x):
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        return x.get("pattern_id")
    return None


def route_view(route):
    """route_unit result {"candidates":[{"pattern_id","score",...}],...} -> (primary, candidate id set).

    There is no 'primary' field: the primary is the highest-score candidate, ties broken by pattern id.
    """
    cands = (route or {}).get("candidates") if isinstance(route, dict) else None
    rows = []
    for c in cands if isinstance(cands, list) else []:
        pid = _pid(c)
        if pid:
            score = c.get("score", 0) if isinstance(c, dict) else 0
            rows.append((-(score if isinstance(score, (int, float)) else 0), pid))
    rows.sort()
    return (rows[0][1] if rows else None), {pid for _, pid in rows}


def probe_view(probe):
    """run_probe receipt -> (defect flag, class, float/MC level violations).

    defect = status EXACT_FAILURE. class = the probe's defect class (only meaningful when defect).
    A float/sampled receipt (arithmetic_mode FLOAT_CANDIDATE) must have status CANDIDATE, UNRESOLVED or
    NOT_APPLICABLE; anything else (EXACT_FAILURE, STRUCTURAL_MISMATCH, PASS) is a level violation.
    """
    if not isinstance(probe, dict):
        return False, None, []
    status = str(probe.get("status", "")).upper()
    defect = status == DEFECT_STATUS
    cls = PROBE_CLASS.get(probe.get("probe_id")) if defect else None
    bad = []
    if probe.get("arithmetic_mode") == FLOAT_MODE and status not in FLOAT_ALLOWED_STATUSES:
        bad.append({"status": status, "arithmetic_mode": FLOAT_MODE})
    return defect, cls, bad


def score_tools(results: dict, key: dict) -> dict:
    ku, ru = key["units"], results["units"]
    missing = sorted(set(ku) - set(ru))
    prim_unit, sec_hit, sec_tot, ncands = {}, 0, 0, []
    per_case = {}
    probe_hits, class_hits, clean_fp, float_viol = 0, 0, 0, 0
    n_mut = sum(1 for u in ku.values() if u["kind"] == "mutated")
    n_clean = sum(1 for u in ku.values() if u["kind"] == "clean")
    for uid, k in sorted(ku.items()):
        r = ru.get(uid, {})
        primary, cand = route_view(r.get("route"))
        ok = primary == k["gold_primary"]
        prim_unit[uid] = ok
        per_case.setdefault(k["case"], []).append(ok)
        for g in k["gold_secondary"]:
            sec_tot += 1
            sec_hit += 1 if g in cand else 0
        ncands.append(len(cand))
        defect, cls, bad = probe_view(r.get("probe"))
        float_viol += len(bad)
        if k["kind"] == "mutated":
            if defect:
                probe_hits += 1
                class_hits += 1 if cls == k["expected_class"] else 0
        elif defect:
            clean_fp += 1
    prim_templates = sum(1 for v in per_case.values() if all(v))
    sec_recall = sec_hit / sec_tot if sec_tot else 0.0
    med = statistics.median(ncands) if ncands else 0
    det = bool(results.get("deterministic")) and all(u.get("deterministic", True) for u in ru.values())
    checks = [
        ("primary_route_recall", "%d/%d templates (units %d/%d)" % (prim_templates, len(per_case), sum(prim_unit.values()), len(prim_unit)),
         prim_templates >= THRESHOLDS["primary_route_recall_templates"] and not missing),
        ("secondary_route_recall", "%.3f (%d/%d)" % (sec_recall, sec_hit, sec_tot), sec_recall >= THRESHOLDS["secondary_route_recall_min"]),
        ("median_candidates", "%s" % med, med <= THRESHOLDS["median_candidates_max"]),
        ("probe_recall", "%d/%d mutated flagged (class match %d)" % (probe_hits, n_mut, class_hits), probe_hits >= THRESHOLDS["probe_recall_min_hits"]),
        ("clean_exact_failure_fp", "%d/%d" % (clean_fp, n_clean), clean_fp <= THRESHOLDS["clean_exact_failure_fp_max"]),
        ("byte_identical_reruns", str(det), det),
        ("float_mc_not_above_candidate", "%d violations" % float_viol, float_viol == 0),
    ]
    return {"missing_units": missing, "checks": [{"name": n, "value": v, "pass": bool(p)} for n, v, p in checks],
            "all_pass": all(p for _, _, p in checks)}


def cmd_score_tools(args) -> int:
    rp = Path(args.results)
    if rp.is_dir():
        rp = rp / "tool_results.json"
    key = read_json(Path(args.key))
    if key.get("semantic_only"):
        die("key is from a semantic_only suite; score-tools does not apply (use score-semantic)")
    report = score_tools(read_json(rp), key)
    print("Report A: deterministic machinery")
    for c in report["checks"]:
        print("  [%s] %s: %s" % ("PASS" if c["pass"] else "FAIL", c["name"], c["value"]))
    if report["missing_units"]:
        print("  missing units: " + ",".join(report["missing_units"]))
    print("OVERALL: " + ("PASS" if report["all_pass"] else "FAIL"))
    if args.json_out:
        write_json(Path(args.json_out), report)
    return 0 if report["all_pass"] else 1


# ---------------------------------------------------------------- score-semantic
VERDICTS = ("defect", "clean", "unsure")


def load_verdicts(path: Path) -> dict:
    data = read_json(Path(path))
    if isinstance(data, dict) and "verdicts" in data:
        data = data["verdicts"]
    if isinstance(data, dict):
        data = [dict(v, unit=u) if isinstance(v, dict) else {"unit": u, "verdict": v} for u, v in data.items()]
    out = {}
    for v in data:
        if v.get("verdict") not in VERDICTS:
            raise ValueError("bad verdict for %s: %r" % (v.get("unit"), v.get("verdict")))
        if v["unit"] in out:
            raise ValueError("duplicate verdict for " + v["unit"])
        out[v["unit"]] = v
    return out


def _norm_label(s):
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")


def _loc_hit(loc, lines, slack=3):
    if lines is None or loc is None:
        return False
    nums = [int(x) for x in re.findall(r"\d+", str(loc))]
    if not nums:
        return False
    lo, hi = min(nums), max(nums)
    return lo <= lines[1] + slack and hi >= lines[0] - slack


def semantic_stats(verdicts: dict, key: dict) -> dict:
    ku = key["units"]
    tp = fn = tn = fp = 0
    detected, fps, class_ok, loc_ok = set(), set(), 0, 0
    for uid, k in sorted(ku.items()):
        v = verdicts.get(uid, {"verdict": "unsure"})
        if k["kind"] == "mutated":
            if v["verdict"] == "defect":
                tp += 1
                detected.add(uid)
                labels = {_norm_label(k["expected_class"]), _norm_label(k["mutation_type"]), _norm_label(k["probe"])} - {""}
                class_ok += 1 if _norm_label(v.get("class")) in labels else 0
                loc_ok += 1 if _loc_hit(v.get("location"), k.get("mutation_lines")) else 0
            else:
                fn += 1
        else:
            if v["verdict"] == "clean":
                tn += 1
            elif v["verdict"] == "defect":
                fp += 1
                fps.add(uid)
    n_mut = sum(1 for k in ku.values() if k["kind"] == "mutated")
    n_cl = sum(1 for k in ku.values() if k["kind"] == "clean")
    tpr = tp / n_mut if n_mut else 0.0
    tnr = tn / n_cl if n_cl else 0.0
    return {"tp": tp, "fn": fn, "tn": tn, "fp": fp, "n_mutated": n_mut, "n_clean": n_cl,
            "tpr": tpr, "tnr": tnr, "balanced_accuracy": (tpr + tnr) / 2.0,
            "class_match_among_detected": class_ok, "location_hit_among_detected": loc_ok,
            "detected_units": sorted(detected), "clean_false_positive_units": sorted(fps)}


def cmd_score_semantic(args) -> int:
    key = read_json(Path(args.key))
    cur = semantic_stats(load_verdicts(args.verdicts), key)
    report = {"current": cur}
    if args.baseline:
        base = semantic_stats(load_verdicts(args.baseline), key)
        extra = sorted(set(cur["detected_units"]) - set(base["detected_units"]))
        lost = sorted(set(base["detected_units"]) - set(cur["detected_units"]))
        report["baseline"] = base
        report["extra_mutations_detected"] = len(extra)
        report["extra_units"] = extra
        report["lost_mutations"] = len(lost)
        report["lost_units"] = lost
        report["balanced_accuracy_delta"] = cur["balanced_accuracy"] - base["balanced_accuracy"]
        report["clean_fp_delta"] = cur["fp"] - base["fp"]
    print("Report B: blind semantic verdicts")
    print("  balanced accuracy: %.4f (TPR %.4f = %d/%d, TNR %.4f = %d/%d)" % (
        cur["balanced_accuracy"], cur["tpr"], cur["tp"], cur["n_mutated"], cur["tnr"], cur["tn"], cur["n_clean"]))
    print("  clean false positives: %d" % cur["fp"])
    if args.baseline:
        print("  extra mutations detected vs baseline: %d (lost %d)" % (report["extra_mutations_detected"], report["lost_mutations"]))
        print("  balanced accuracy delta: %+.4f" % report["balanced_accuracy_delta"])
    if args.json_out:
        write_json(Path(args.json_out), report)
    return 0


# ---------------------------------------------------------------- CLI
def build_parser():
    p = argparse.ArgumentParser(prog="theory_benchmark", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("build-manifest")
    s.add_argument("--suite", required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--suite", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--seed", type=int, required=True)
    s = sub.add_parser("run-tools")
    s.add_argument("--cases", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--probes")
    s.add_argument("--registry")
    s = sub.add_parser("score-tools")
    s.add_argument("--results", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--json-out")
    s = sub.add_parser("score-semantic")
    s.add_argument("--verdicts", required=True)
    s.add_argument("--key", required=True)
    s.add_argument("--baseline")
    s.add_argument("--json-out")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "build-manifest":
        m = build_manifest(Path(args.suite))
        write_json(Path(args.suite) / "manifest.json", m)
        print("manifest: %d cases" % m["n_cases"])
        return 0
    fn = {"prepare": cmd_prepare, "run-tools": cmd_run_tools, "score-tools": cmd_score_tools,
          "score-semantic": cmd_score_semantic}[args.cmd]
    return fn(args)


if __name__ == "__main__":
    sys.exit(main())
