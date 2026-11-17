"""Workspace store: lock file, crash-safe multi-file commits, append-only hash-chained events, ID allocation.

Every state mutation goes through Workspace.tx(): inside the lock it loads documents, lets the caller mutate
them, then commit() publishes all dirty documents and appends ONE event that records the sha256 of every file it
wrote. validate() recomputes those hashes, so a hand edit is detected.

Crash safety (finding #13) - commit-intent journal under audit/state/journal/<txid>/:
    1. stage every new file (staged/<i>.bin) and a copy of every file about to be overwritten (prev/<i>.bin),
       then write intent.json (all target paths, old/new hashes, the full event line, events.jsonl size+hash
       before) with tmp + os.replace + fsync. A journal without a valid intent.json touched nothing -> discarded.
    2. replace each target (tmp + fsync + os.replace, retried on Windows PermissionError).
    3. append the event line (fsync).
    4. delete the journal directory.
  recover() runs automatically after the lock is taken by any mutating command (and is exposed as a function for
  the CLI): if the event append completed, or every target already holds its new bytes, it ROLLS FORWARD (finishes
  the installs / the append); otherwise it ROLLS BACK from prev/ (and truncates a torn events tail). Either way the
  workspace validates afterwards. Read-only validation reports a pending journal as an error until recovered.

Hash chain anchor (finding #9): the chain alone only detects accidental or naive edits - a forger can recompute
every hash. write_anchor()/verify_anchor() keep append-only head lines in a file OUTSIDE the workspace (path given
by the caller or env PROOFAUDIT_ANCHOR); verification fails when the workspace chain does not extend the anchored
head. Every verification result carries `anchored` (False when no anchor is configured).
"""
import copy
import datetime
import difflib
import json
import os
import posixpath
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import __version__
from .codec import (_plain, canonical_json, check_authority_json, dumps_human, ext, parse_json_strict,
                    sha256_bytes, to_bytes)
from . import safepaths
from .errors import GateError, IntegrityError, LockError, UsageError
from .registry import AUTHORITY_NAMES, PATHS

try:  # Windows
    import msvcrt
except ImportError:  # pragma: no cover
    msvcrt = None
    import fcntl

GENESIS_HASH = "sha256:" + "0" * 64
ID_WIDTH = {"I": 4, "IN": 4, "E": 4, "RV": 4, "SNAP": 4, "FRZ": 4, "U": 4, "P": 4}
ANCHOR_ENV = "PROOFAUDIT_ANCHOR"
UNANCHORED_NOTE = "no external anchor: the hash chain detects accidental/naive edits only, not a forger who recomputes it"

QUARANTINE_DIR = "journal_quarantine"
ABSENT_HASH = "absent"          # repair_integrity: the recorded file is deliberately gone
_TXID_RE = re.compile(r"^\d{6}-[0-9a-f]{8}$")
_SHA_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_INTENT_KEYS = {"txid", "seq", "targets", "event_line", "events_prev_size", "events_prev_sha256", "intent_sha256"}
_TARGET_KEYS = {"idx", "rel", "new_sha256", "had_prev", "prev_sha256"}
# logical names that are never a commit target (directories, the lock, the event log itself)
_NOT_TARGETS = {"lock", "events", "audit_root", "inbox", "state_dir", "reviews_dir", "review_dir", "snapshots_dir",
                "index_dir", "statements_dir", "repair_dir"}
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", "CLOCK$"} | {"COM%d" % i for i in range(1, 10)} | {
    "LPT%d" % i for i in range(1, 10)}
_ALLOWLIST = None
# R4 #3: generated, human-readable or output-only artifacts. Everything else the allowlist knows is a SEMANTIC
# authority file (issues, inputs, RESULTS, statements, review calls, local checks, manifests, graphs, evidence,
# reports ...): a hand edit of one can never be accepted as the new baseline by repair-integrity.
NON_SEMANTIC_ARTIFACTS = {"execution_order", "check_plan", "proof_index_md", "inputs_md", "local_check_md",
                          "issue_log_md", "dependency_graph_md", "paper_audit_export", "codex_discussion"}
SHADOW_DIR = "shadow"
REPAIR_DIFF_DIR = "repair_diffs"
DIFF_LINE_CAP = 200
# journal problems that mean "the event chain does not look like the interrupted commit expected"
_CHAIN_PROBLEM_PREFIXES = ("events.jsonl", "events prefix", "event seq", "event prev_event_sha256", "event_sha256")


def artifact_allowlist():
    """Compiled regexes, one per commit-target template in artifact-paths.json (the closed allowlist)."""
    global _ALLOWLIST
    if _ALLOWLIST is None:
        out = []
        for name, tmpl in PATHS.items():
            if name in _NOT_TARGETS:
                continue
            parts = re.split(r"\{([^{}]*)\}", tmpl)
            rx = ""
            for i, part in enumerate(parts):
                if i % 2 == 0:
                    rx += re.escape(part)
                else:
                    rx += r"\d+" if part.split(":")[0] == "revision" else r"[A-Za-z0-9_\-]+"
            out.append((name, re.compile("^" + rx + "$")))
        _ALLOWLIST = out
    return _ALLOWLIST


def allowed_artifact(rel):
    """Logical name when `rel` (workspace-relative posix path) is a permitted commit target, else None."""
    for name, rx in artifact_allowlist():
        if rx.match(rel):
            return name
    return None


def is_semantic_rel(rel):
    """True when `rel` is (or is not recognised as) a semantic authority file."""
    return allowed_artifact(rel) not in NON_SEMANTIC_ARTIFACTS


def normalized_lines(data):
    """Stable text view for diffs: strict JSON is re-dumped (sorted keys, indent 2); anything else is decoded and
    split on universal newlines."""
    try:
        return json.dumps(parse_json_strict(data), indent=2, sort_keys=True, ensure_ascii=False).split(chr(10))
    except (ValueError, UnicodeDecodeError):
        text = data.decode("utf-8", "replace").replace(chr(13) + chr(10), chr(10)).replace(chr(13), chr(10))
        return text.split(chr(10))


def rel_path_problem(rel):
    """None when `rel` is a normalized workspace-relative path without traversal / drive / ADS tricks."""
    if not isinstance(rel, str) or not rel or len(rel) > 400:
        return "target path is empty or not a string"
    if "\\" in rel or ":" in rel:
        return "target path contains a backslash or ':' (absolute path / alternate data stream): %r" % rel
    if rel.startswith("/") or any(ord(c) < 32 for c in rel):
        return "target path is absolute or has control characters: %r" % rel
    parts = rel.split("/")
    if any(x in ("", ".", "..") for x in parts):
        return "target path is not normalized (empty, '.' or '..' component): %r" % rel
    for x in parts:
        if x.endswith((".", " ")) or x.split(".")[0].upper() in _WIN_RESERVED or "~" in x:
            return "target path has a Windows-unsafe component %r: %r" % (x, rel)
    if posixpath.normpath(rel) != rel:
        return "target path is not normalized: %r" % rel
    return None


DEFAULT_DOCS = {
    "results": lambda: {"schema_version": "2.0", "results": {}, "main_result_ids": [], "summary": {},
                        "event_head": 0},
    "run": lambda: {"schema_version": "2.0", "counters": {}, "phase": "INIT"},
    "issues": lambda: {"schema_version": "2.0", "issues": []},
    "inputs": lambda: {"schema_version": "2.0", "inputs": []},
    "review_calls": lambda: {"schema_version": "2.0", "calls": {}},
    "graph": lambda: {"schema_version": "2.0", "nodes": [], "edges": [], "cycles": [], "undefined_refs": []},
    "semantic_edges": lambda: {"schema_version": "2.0", "edges": []},
    "frozen_manifest": lambda: None,
}

# Test hook: store._FAULT = callable(point_name); a raised BaseException simulates a crash at that point.
_FAULT = None


def _fault(point):
    if _FAULT is not None:
        _FAULT(point)


def now_iso():
    fixed = os.environ.get("PROOFAUDIT_FIXED_TIME")
    if fixed:
        return fixed
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- Windows long paths (see codec.ext)
def _resolve(p):
    q = Path(_plain(p))
    try:
        return Path(_plain(ext(q).resolve()))
    except OSError:
        return Path(os.path.abspath(str(q)))


def _mkdirs(path):
    ext(path).mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- atomic file primitives
def _replace_retry(src, dst, attempts=40, sleep=None):
    """os.replace with exponential backoff on PermissionError.

    Windows Defender / the search indexer / a backup agent can hold a freshly written file open for a few hundred
    milliseconds, which makes os.replace fail with PermissionError (WinError 5/32). Backoff 20ms .. 250ms (about 8 s
    in total) before giving up and re-raising.
    """
    sleep = sleep or time.sleep
    delay = 0.02
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            sleep(delay)
            delay = min(delay * 1.6, 0.25)


def _write_fsync(path, data):
    path = ext(path)
    _mkdirs(path.parent)
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def atomic_write_bytes(path, data):
    path = ext(path)
    _mkdirs(path.parent)
    tmp = ext(path.with_name(path.name + ".tmp.%d.%d" % (os.getpid(), threading.get_ident())))
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace_retry(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _append_line(path, line):
    path = ext(path)
    _mkdirs(path.parent)
    half = len(line) // 2
    with open(path, "ab") as f:
        f.write(line[:half])
        f.flush()
        _fault("mid_append")
        f.write(line[half:])
        f.flush()
        os.fsync(f.fileno())


class FileLock:
    def __init__(self, path, timeout):
        self.path = ext(path)
        self.timeout = timeout
        self.fh = None

    def acquire(self):
        _mkdirs(self.path.parent)
        fh = open(self.path, "a+b")
        if os.path.getsize(self.path) == 0:
            fh.write(b"L")
            fh.flush()
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                if msvcrt is not None:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:  # pragma: no cover
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    fh.close()
                    raise LockError("workspace lock busy: %s" % self.path)
                time.sleep(0.02)
        self.fh = fh

    def release(self):
        fh, self.fh = self.fh, None
        if fh is None:
            return
        try:
            if msvcrt is not None:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


def anchor_path_from_env():
    v = os.environ.get(ANCHOR_ENV)
    return v or None


class Workspace:
    def __init__(self, root, lock_timeout=None, anchor=None):
        p = Path(_plain(root))
        if not p.is_absolute():
            raise UsageError("--workspace must be an absolute path: %s" % root)
        self.root = _resolve(p)
        if lock_timeout is None:
            lock_timeout = float(os.environ.get("PROOFAUDIT_LOCK_TIMEOUT", "10"))
        self.lock_timeout = lock_timeout
        self.anchor = anchor or anchor_path_from_env()
        self.last_recovery = []
        self.last_anchor_error = None
        self._lock = None
        self._depth = 0
        self._owner = None

    # -- paths -----------------------------------------------------------
    def rel(self, name, **kw):
        if name not in PATHS:
            raise KeyError("unknown logical artifact %r" % name)
        return PATHS[name].format(**kw)

    def p(self, name, **kw):
        return ext(self.root / self.rel(name, **kw))

    def relpath_of(self, abs_path):
        """Workspace-relative posix path, or normalized absolute posix path if outside."""
        ap = _resolve(abs_path)
        try:
            return ap.relative_to(self.root).as_posix()
        except ValueError:
            return ap.as_posix()

    def is_inside(self, abs_path):
        try:
            _resolve(abs_path).relative_to(self.root)
            return True
        except ValueError:
            return False

    def abs_of(self, stored):
        sp = Path(stored)
        return ext(sp if sp.is_absolute() else self.root / stored)

    def initialized(self):
        return self.p("run").exists() and self.p("results").exists()

    def require_initialized(self):
        if not self.initialized():
            raise UsageError("workspace not initialized (run init first): %s" % self.root)

    # -- locking ---------------------------------------------------------
    @contextmanager
    def lock(self):
        me = threading.get_ident()
        if self._depth and self._owner == me:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        lk = FileLock(self.p("lock"), self.lock_timeout)
        lk.acquire()
        self._lock, self._depth, self._owner = lk, 1, me
        try:
            self._recover_locked()      # every mutating command starts from a consistent workspace
            yield
        finally:
            self._depth, self._owner, self._lock = 0, None, None
            lk.release()

    # -- reads -----------------------------------------------------------
    def read_json(self, name, **kw):
        path = self.p(name, **kw)
        if not path.exists():
            return None
        return parse_json_strict(path.read_bytes())

    def load(self, name, **kw):
        doc = self.read_json(name, **kw)
        if doc is None and name in DEFAULT_DOCS:
            return DEFAULT_DOCS[name]()
        return doc

    def integrity_preflight(self):
        """Raise IntegrityError unless the chain, every recorded artifact hash and the journal state are clean.

        Runs inside Workspace.tx() after recover() and before any document is loaded, so a hand edit of an
        authority file can never be laundered into a fresh, validly hashed event by the next legal command.
        """
        errs = self.verify_chain(include_anchor=False) + self.verify_artifact_hashes()
        if errs:
            raise IntegrityError("workspace integrity check failed: refusing to mutate (hand edit, tampering or an "
                                 "unrecovered journal); inspect with `validate` and use `recover` or "
                                 "`repair-integrity` deliberately", errors=errs)

    @contextmanager
    def tx(self, _preflight=True):
        with self.lock():
            if _preflight:
                self.integrity_preflight()
            errs = self._anchor_errors() if self.anchor else []
            if errs:
                raise GateError("event chain does not extend the external anchor: refusing to mutate", errors=errs,
                                anchor=str(self.anchor))
            t = Tx(self)
            yield t

    # -- events ----------------------------------------------------------
    def read_events(self):
        path = self.p("events")
        if not path.exists():
            return []
        out = []
        for i, line in enumerate(path.read_bytes().decode("utf-8").split("\n")):
            if not line.strip():
                continue
            try:
                out.append(parse_json_strict(line))
            except ValueError as exc:
                raise UsageError("events.jsonl line %d unparsable: %s" % (i + 1, exc))
        return out

    def verify_chain(self, anchor=None, include_anchor=True):
        """List of error strings (empty = ok). Includes anchor errors when an anchor is configured/passed."""
        errs, prev, seq = [], GENESIS_HASH, 0
        try:
            events = self.read_events()
        except UsageError as exc:
            return [exc.message]
        for ev in events:
            seq += 1
            if ev.get("seq") != seq:
                errs.append("event seq gap/duplicate at %s (expected %d)" % (ev.get("seq"), seq))
            if ev.get("prev_event_sha256") != prev:
                errs.append("event %s: prev hash mismatch" % ev.get("seq"))
            body = {k: v for k, v in ev.items() if k != "event_sha256"}
            h = sha256_bytes(canonical_json(body).encode("utf-8"))
            if ev.get("event_sha256") != h:
                errs.append("event %s: event_sha256 mismatch" % ev.get("seq"))
            prev = ev.get("event_sha256", prev)
        if include_anchor and (anchor or self.anchor):
            errs += self._anchor_errors(anchor)
        return errs

    def verify_artifact_hashes(self):
        """Compare each file's latest recorded hash with the bytes on disk; a pending journal is an error."""
        errs = []
        quar = self.unacknowledged_quarantine()
        if quar:
            errs.append("journal quarantined and not acknowledged (%s): a human must inspect "
                        "audit/state/%s and run repair-integrity" % (", ".join(quar), QUARANTINE_DIR))
        pend = self.pending_journals()
        if pend:
            errs.append("interrupted commit pending in audit/state/journal (%s): run recover" % ", ".join(pend))
            return errs         # events/artifacts are mid-commit; comparing them would only add noise
        last = {}
        try:
            events = self.read_events()
        except UsageError as exc:
            return errs + [exc.message]
        for ev in events:
            for rel, h in (ev.get("artifact_hashes") or {}).items():
                last[rel] = h
        for rel, h in sorted(last.items()):
            path = ext(self.root / rel)
            if h == ABSENT_HASH:
                if path.exists():
                    errs.append("artifact recorded as deliberately removed but present again: %s" % rel)
            elif not path.exists():
                errs.append("recorded artifact missing: %s" % rel)
            elif sha256_bytes(path.read_bytes()) != h:
                errs.append("artifact modified outside the CLI: %s" % rel)
        return errs

    def integrity_report(self, anchor=None, require_head=False):
        """Structured integrity result. `anchored` is False unless an external anchor was checked.
        require_head=True also fails when the anchor does not sit on the current event head (stale anchor)."""
        chain = self.verify_chain(include_anchor=False)
        art = self.verify_artifact_hashes()
        a = self.verify_anchor(anchor, require_head=require_head)
        errors = chain + art + a["errors"]
        return {"ok": not errors, "errors": errors, "anchored": a["anchored"], "anchor_path": a["anchor_path"],
                "anchor_seq": a["anchor_seq"], "anchor_fresh": a.get("fresh"), "chain_errors": chain, "artifact_errors": art,
                "anchor_errors": a["errors"],
                "assurance_note": None if a["anchored"] else UNANCHORED_NOTE}

    # -- external anchor (finding #9) --------------------------------------
    def _identity(self):
        return self.root.as_posix().lower()

    def read_anchor(self, path=None):
        """Parsed anchor lines [{...}] (all workspaces sharing the file). Raises UsageError on a corrupt line."""
        path = path or self.anchor
        if not path:
            return []
        ap = Path(str(path))
        if not ap.exists():
            return []
        out, prev = [], GENESIS_HASH
        for i, line in enumerate(ap.read_bytes().decode("utf-8").split("\n")):
            if not line.strip():
                continue
            try:
                e = parse_json_strict(line)
                body = {k: v for k, v in e.items() if k != "line_sha256"}
                if e.get("line_sha256") != sha256_bytes(canonical_json(body).encode("utf-8")):
                    raise ValueError("line_sha256 mismatch")
                if e.get("prev_line_sha256") != prev:
                    raise ValueError("anchor lines are not chained (deleted/reordered line)")
            except (ValueError, AttributeError) as exc:
                raise UsageError("anchor %s line %d invalid: %s" % (ap, i + 1, exc))
            prev = e["line_sha256"]
            out.append(e)
        return out

    def _anchor_errors(self, path=None):
        path = path or self.anchor
        if not path:
            return []
        try:
            entries = self.read_anchor(path)
        except UsageError as exc:
            return [exc.message]
        mine = [e for e in entries if e.get("workspace") == self._identity()]
        if not mine:
            return []
        try:
            events = self.read_events()
        except UsageError as exc:
            return [exc.message]
        by_seq = {ev.get("seq"): ev for ev in events}
        errs = []
        for e in mine:
            ev = by_seq.get(e["seq"])
            if ev is None:
                errs.append("anchored head seq %s is beyond the workspace chain (events truncated or rolled back)"
                            % e["seq"])
            elif ev.get("event_sha256") != e["event_sha256"]:
                errs.append("workspace event %s differs from the anchored hash (chain rewritten after anchoring)"
                            % e["seq"])
        return errs

    def _head_seq(self):
        try:
            ev = self.read_events()
        except UsageError:
            return None
        return ev[-1]["seq"] if ev else 0

    def verify_anchor(self, path=None, require_head=False):
        """Verify the anchor. With require_head=True it also fails when anchor_seq != the current event head
        (an anchor that is merely 'behind' proves nothing about the newest events). Result carries `fresh`."""
        path = path or self.anchor
        if not path:
            return {"anchored": False, "anchor_path": None, "anchor_seq": None, "errors": [],
                    "note": UNANCHORED_NOTE, "fresh": False, "head_seq": self._head_seq()}
        try:
            mine = [e for e in self.read_anchor(path) if e.get("workspace") == self._identity()]
        except UsageError as exc:
            return {"anchored": True, "anchor_path": str(path), "anchor_seq": None, "errors": [exc.message],
                    "note": None, "fresh": False, "head_seq": self._head_seq()}
        errs = self._anchor_errors(path)
        if not mine:
            errs.append("anchor file has no entry for this workspace (run anchor to start anchoring)")
        aseq = mine[-1]["seq"] if mine else None
        head = self._head_seq()
        fresh = bool(mine) and not errs and aseq == head
        if require_head and mine and aseq != head:
            errs.append("anchor is stale: anchor_seq %s != current event head %s (run anchor write)" % (aseq, head))
        return {"anchored": True, "anchor_path": str(path), "anchor_seq": aseq, "errors": errs, "note": None,
                "fresh": fresh, "head_seq": head}

    def anchor_fresh(self, path=None):
        """True only when an anchor is configured, verifies, and its newest entry for this workspace is the
        current event head."""
        return bool(self.verify_anchor(path, require_head=True)["fresh"])

    def _anchor_lock(self, ap):
        """Cross-process lock for the (possibly shared) anchor file: a separate lock file next to it."""
        return FileLock(Path(str(ap) + ".lock"), self.lock_timeout)

    def write_anchor(self, path=None):
        """Append the current event head to the anchor file (append-only). Refuses a head that does not extend
        the previously anchored one, and any anchor file inside the workspace."""
        path = path or self.anchor
        if not path:
            raise UsageError("no anchor path (pass one or set %s)" % ANCHOR_ENV)
        ap = Path(str(path))
        if not ap.is_absolute():
            raise UsageError("anchor path must be absolute: %s" % path)
        if self.is_inside(ap):
            raise UsageError("anchor must live outside the workspace: %s" % path)
        with self.lock():
            errs = self.verify_chain(include_anchor=False)
            if errs:
                raise GateError("refusing to anchor an inconsistent chain", errors=errs)
            errs = self._anchor_errors(ap)
            if errs:
                raise GateError("workspace chain does not extend the anchored head", errors=errs)
            events = self.read_events()
            if not events:
                raise UsageError("no events to anchor")
            head = events[-1]
            ap.parent.mkdir(parents=True, exist_ok=True)
            alock = self._anchor_lock(ap)
            alock.acquire()         # read-modify-append of the shared anchor file is one critical section
            try:
                entries = self.read_anchor(ap)
                errs = self._anchor_errors(ap)
                if errs:
                    raise GateError("workspace chain does not extend the anchored head", errors=errs)
                mine = [e for e in entries if e.get("workspace") == self._identity()]
                if mine and mine[-1]["seq"] == head["seq"]:
                    return {"anchored": True, "seq": head["seq"], "event_sha256": head["event_sha256"],
                            "anchor_path": str(ap), "appended": False}
                body = {"v": 1, "workspace": self._identity(), "seq": head["seq"],
                        "event_sha256": head["event_sha256"], "anchored_at": now_iso(),
                        "prev_line_sha256": entries[-1]["line_sha256"] if entries else GENESIS_HASH}
                body["line_sha256"] = sha256_bytes(canonical_json(body).encode("utf-8"))
                with open(ext(ap), "ab") as f:
                    f.write((canonical_json(body) + "\n").encode("utf-8"))
                    f.flush()
                    os.fsync(f.fileno())
            finally:
                alock.release()
        return {"anchored": True, "seq": head["seq"], "event_sha256": head["event_sha256"],
                "anchor_path": str(ap), "appended": True}

    # -- journal / recovery (finding #13) ----------------------------------
    def journal_root(self):
        return ext(self.p("state_dir") / "journal")

    def pending_journals(self):
        jr = self.journal_root()
        try:
            return sorted(d.name for d in jr.iterdir() if d.is_dir())
        except OSError:
            return []

    def recover(self):
        """Public entry point (CLI `recover`): take the lock, recover any interrupted commit, return the report."""
        with self.lock():       # lock() already recovers; report what happened
            qchain = ["journal %s quarantined (event chain): %s" % (r["txid"], "; ".join(r["reasons"]))
                      for r in self.last_recovery if r.get("action") == "quarantined" and r.get("chain_error")]
            return {"recovered": list(self.last_recovery), "pending": self.pending_journals(),
                    "quarantined": self.unacknowledged_quarantine(),
                    "chain_errors": qchain + self.verify_chain(), "artifact_errors": self.verify_artifact_hashes()}

    def integrity_discrepancies(self):
        """Structured list of artifact-level discrepancies repair_integrity reports. `semantic` is True for every
        authority file whose content carries audit meaning (everything except generated docs)."""
        last = {}
        for ev in self.read_events():
            for rel, h in (ev.get("artifact_hashes") or {}).items():
                last[rel] = h
        out = []
        for rel, h in sorted(last.items()):
            path = ext(self.root / rel)
            if h == ABSENT_HASH:
                if path.exists():
                    out.append({"rel": rel, "recorded": h, "actual": sha256_bytes(path.read_bytes())})
            elif not path.exists():
                out.append({"rel": rel, "recorded": h, "actual": ABSENT_HASH})
            else:
                act = sha256_bytes(path.read_bytes())
                if act != h:
                    out.append({"rel": rel, "recorded": h, "actual": act})
        for d in out:
            d["semantic"] = is_semantic_rel(d["rel"])
        return out

    # -- shadow copies: tamper-evident baseline for repair diffs ----------------------------------------------------
    def shadow_path(self, rel):
        return ext(self.p("state_dir") / SHADOW_DIR / (rel.replace("/", "__") + ".shadow"))

    def _write_shadows(self, writes):
        """Best-effort copy of the bytes just committed for every semantic authority file (JSON or not: evidence
        scripts, candidate reports ...). A shadow is only ever trusted when its sha256 equals the hash the event
        chain recorded, so it needs no protection of its own."""
        for rel, data in writes.items():
            if not is_semantic_rel(rel):
                continue
            try:
                sp = self.shadow_path(rel)
                _mkdirs(sp.parent)
                with open(sp, "wb") as f:
                    f.write(data)
            except OSError:
                pass

    def recorded_baseline(self, d):
        """Verified recorded bytes for a discrepancy (None when no shadow copy matches the recorded hash)."""
        if d["recorded"] == ABSENT_HASH:
            return b""
        sp = self.shadow_path(d["rel"])
        try:
            b = sp.read_bytes()
        except OSError:
            return None
        return b if sha256_bytes(b) == d["recorded"] else None

    def discrepancy_diffs(self, disc, with_full=False):
        """Normalized unified diff recorded -> actual for each discrepancy plus ONE hash over all full diffs (the
        value `repair-integrity --reviewed-diff-sha256` must echo). Output lines are capped, the hash is not."""
        diffs, full = [], []
        for d in disc:
            path = ext(self.root / d["rel"])
            actual = normalized_lines(path.read_bytes()) if path.exists() else []
            base = self.recorded_baseline(d)
            lines = list(difflib.unified_diff(normalized_lines(base) if base else [], actual,
                                              fromfile="recorded:" + d["rel"], tofile="actual:" + d["rel"],
                                              lineterm="", n=3))
            if base is None:
                lines.insert(0, "# no verified copy of the recorded bytes exists; the actual content is shown as "
                                "added lines")
            full.append({"rel": d["rel"], "lines": lines})
            diffs.append({"rel": d["rel"], "semantic": d["semantic"], "baseline_verified": base is not None,
                          "total_lines": len(lines), "truncated": len(lines) > DIFF_LINE_CAP,
                          "lines": lines[:DIFF_LINE_CAP]})
        if with_full:
            return diffs, sha256_bytes(canonical_json(full).encode("utf-8")), full
        return diffs, sha256_bytes(canonical_json(full).encode("utf-8"))

    def write_repair_diff_artifact(self, full):
        """Immutable artifact: the FULL normalized diff of a repair (no line cap) under audit/state/repair_diffs/.
        Content-addressed (the file name is the diff hash), written once, never overwritten. Returns
        (workspace-relative path, sha256 of the artifact bytes)."""
        data = canonical_json(full).encode("utf-8")
        h = sha256_bytes(data)
        path = ext(self.p("state_dir") / REPAIR_DIFF_DIR / (h.replace(":", "_") + ".json"))
        if path.exists():
            if sha256_bytes(path.read_bytes()) != h:
                raise IntegrityError("repair diff artifact %s exists with different bytes (immutable artifact "
                                     "tampered with)" % path.name)
        else:
            atomic_write_bytes(path, data)
        return self.relpath_of(path), h

    def repair_integrity(self, reason, expected_digest=None, dry_run=False, operator=None, invalidate_all=False,
                         reviewed_diff_sha256=None):
        """Deliberate recovery path (CLI `repair-integrity`). Takes the lock, recovers journals, then:
          * refuses when the hash chain itself or the external anchor is broken (nothing to re-baseline onto);
            it NEVER rewrites, truncates or re-signs the event chain;
          * lists every artifact whose bytes differ from the last recorded hash (and every unacknowledged
            quarantined journal) with a digest and a normalized diff against the recorded bytes;
          * a SEMANTIC authority file (issues, inputs, RESULTS, statements, review calls, local checks, manifests,
            graphs, evidence, reports) can NOT be re-baselined by acceptance alone. The only ways forward are:
            restore the recorded bytes by hand (then there is no discrepancy), or apply with
            invalidate_all=True AND reviewed_diff_sha256 == the diff hash printed by the dry run: every auditable
            unit then goes STALE and the submission gate demands a full refreeze / re-review chain after that event;
          * generated docs (execution order, markdown views, PROOF_AUDIT.json) and quarantine acknowledgements with
            no artifact discrepancy are re-baselined as before (ONE `repair_integrity` event).
        Two-step use: run with dry_run=True, read digest + diffs, re-run with the digest."""
        if not isinstance(reason, str) or len(reason.strip()) < 8:
            raise UsageError("repair-integrity needs --reason (at least 8 characters) describing the discrepancy")
        with self.lock():
            chain = self.verify_chain(include_anchor=False)
            if chain:
                raise IntegrityError("the event hash chain itself is broken; repair-integrity cannot re-baseline it",
                                     errors=chain)
            anchor_errs = self._anchor_errors() if self.anchor else []
            if anchor_errs:
                raise IntegrityError("the chain does not extend the external anchor; repair-integrity refuses",
                                     errors=anchor_errs)
            disc = self.integrity_discrepancies()
            quar = self.unacknowledged_quarantine()
            digest = sha256_bytes(canonical_json({"discrepancies": disc, "quarantine": quar}).encode("utf-8"))
            diffs, diff_sha, full_diff = self.discrepancy_diffs(disc, with_full=True)
            sem = [d for d in disc if d["semantic"]]
            report = {"discrepancies": disc, "quarantined": quar, "digest": digest, "applied": False,
                      "diffs": diffs, "diff_sha256": diff_sha, "semantic_files": [d["rel"] for d in sem]}
            if not disc and not quar:
                return dict(report, note="nothing to repair")
            if dry_run or expected_digest != digest:
                note = ("dry run" if dry_run else "dry run: re-run with expected_digest=%s to apply" % digest)
                if sem:
                    note += ("; SEMANTIC authority file(s) differ from the recorded bytes: restore the recorded "
                             "bytes, or apply with --invalidate-all --reviewed-diff-sha256 %s (every auditable unit "
                             "then goes STALE and must be re-audited)" % diff_sha)
                return dict(report, note=note)
            if sem and not (invalidate_all and reviewed_diff_sha256 == diff_sha):
                raise GateError(
                    "semantic authority file(s) %s differ from the recorded bytes and cannot be accepted as the "
                    "new baseline. Restore the recorded bytes, or re-run with --invalidate-all "
                    "--reviewed-diff-sha256 %s (the hash of the normalized diff printed by --dry-run; every "
                    "auditable unit goes STALE)" % ([d["rel"] for d in sem], diff_sha),
                    semantic_files=[d["rel"] for d in sem], diff_sha256=diff_sha)
            unverified = [d["rel"] for d in diffs if d["semantic"] and not d["baseline_verified"]]
            if sem and unverified and (self.read_json("run") or {}).get("assurance") == "submission":
                raise GateError(
                    "assurance=submission: semantic authority file(s) %s have no verified copy of the recorded "
                    "bytes (baseline_verified is false), so the reviewed diff shows the whole file as added lines "
                    "and the change cannot be judged. Restore the recorded bytes; a semantic rebaseline of an "
                    "unverified baseline is allowed only for assurance=draft" % unverified,
                    unverified_baseline=unverified)
            diff_rel, diff_art_sha = self.write_repair_diff_artifact(full_diff)
            with self.tx(_preflight=False) as tx:
                tx.touch("run")
                stale = []
                if sem:
                    from . import diffing       # local import: diffing imports freeze imports store
                    evs = self.read_events()
                    seq_next = (evs[-1]["seq"] if evs else 0) + 1
                    units = sorted(u for u, r in tx.results["results"].items() if r.get("auditable"))
                    why = {u: ["repair_integrity: semantic authority file(s) re-baselined (%s)"
                               % ", ".join(d["rel"] for d in sem)] for u in units}
                    stale = diffing.mark_stale(tx.results, units, "repair_integrity", why=why)
                    tx.run.setdefault("semantic_repairs", []).append(
                        {"event_seq": seq_next, "files": [d["rel"] for d in sem],
                         "reviewed_diff_sha256": reviewed_diff_sha256})
                rebase = {d["rel"]: (d["actual"] if d["actual"] != ABSENT_HASH else ABSENT_HASH) for d in disc}
                ev = tx.commit("repair_integrity", "workspace", None, actor="human-repair",
                               detail={"reason": reason.strip(), "operator": operator or os.environ.get(
                                   "USERNAME") or os.environ.get("USER") or "unknown",
                                       "digest": digest, "discrepancies": disc,
                                       "acknowledged_quarantine": quar, "semantic": bool(sem),
                                       "semantic_files": [d["rel"] for d in sem],
                                       "reviewed_diff_sha256": reviewed_diff_sha256 if sem else None,
                                       "diff_artifact": diff_rel, "diff_artifact_sha256": diff_art_sha,
                                       "unverified_baseline": unverified,
                                       "invalidated_units": stale}, rebaseline=rebase)
            fresh = {}
            for d in disc:
                try:
                    if d["actual"] != ABSENT_HASH:
                        fresh[d["rel"]] = ext(self.root / d["rel"]).read_bytes()
                except OSError:
                    pass
            self._write_shadows(fresh)
            return dict(report, applied=True, event_seq=ev["seq"], invalidated_units=stale)

    def _recover_locked(self):
        self.last_recovery = []
        for name in self.pending_journals():
            self.last_recovery.append(self._recover_one(self.journal_root() / name))
        return self.last_recovery

    # -- quarantine --------------------------------------------------------
    def quarantine_root(self):
        return ext(self.p("state_dir") / QUARANTINE_DIR)

    def quarantined_journals(self):
        try:
            return sorted(d.name for d in self.quarantine_root().iterdir() if d.is_dir())
        except OSError:
            return []

    def acknowledged_quarantine(self):
        """txids a human acknowledged through repair_integrity (recorded in the hash chain)."""
        acked = set()
        try:
            events = self.read_events()
        except UsageError:
            return acked
        for ev in events:
            if ev.get("action") == "repair_integrity":
                acked.update((ev.get("detail") or {}).get("acknowledged_quarantine") or [])
        return acked

    def unacknowledged_quarantine(self):
        acked = self.acknowledged_quarantine()
        return [q for q in self.quarantined_journals() if q not in acked]

    def _quarantine(self, jdir, reasons, chain_error=False):
        qroot = self.quarantine_root()
        _mkdirs(qroot)
        name = jdir.name
        dest, n = qroot / name, 0
        while dest.exists():
            n += 1
            dest = qroot / ("%s.%d" % (name, n))
        os.replace(str(jdir), str(dest))       # moves a link/junction itself, never what it points at
        try:
            _write_fsync(dest.parent / (dest.name + ".reason.json"),
                         dumps_human({"txid": name, "reasons": reasons, "quarantined_at": now_iso()}).encode("utf-8"))
        except OSError:
            pass
        return {"txid": name, "action": "quarantined", "reasons": reasons, "quarantine_name": dest.name,
                "chain_error": bool(chain_error)}

    # -- strict journal validation (R2 finding 3) -----------------------------
    def _journal_tree_problems(self, jdir):
        """Problems with the journal directory layout itself (links, unknown entries)."""
        probs = []
        if safepaths.is_link_or_junction(jdir):
            probs.append("journal directory is a symlink/junction")
            return probs
        try:
            entries = list(jdir.iterdir())
        except OSError as exc:
            return ["journal directory unreadable: %s" % exc]
        for e in entries:
            nm = e.name
            if safepaths.is_link_or_junction(e):
                probs.append("journal entry %s is a symlink/junction" % nm)
            elif nm in ("staged", "prev"):
                if not e.is_dir():
                    probs.append("journal entry %s is not a directory" % nm)
                    continue
                for c in e.iterdir():
                    if safepaths.is_link_or_junction(c) or not re.fullmatch(r"\d+\.bin", c.name) or not c.is_file():
                        probs.append("unexpected entry %s/%s" % (nm, c.name))
            elif nm == "intent.json":
                if not e.is_file():
                    probs.append("intent.json is not a regular file")
            elif nm.startswith("intent.json.tmp."):
                pass
            else:
                probs.append("unexpected journal entry %s" % nm)
        return probs

    def _validate_intent(self, jdir, intent):
        """Strict schema + containment + hash checks. Returns (problems, events_prefix_bytes_or_None)."""
        probs = []
        if not isinstance(intent, dict):
            return ["intent is not an object"]
        if set(intent) != _INTENT_KEYS:
            probs.append("intent keys differ from the schema: extra=%s missing=%s"
                         % (sorted(set(intent) - _INTENT_KEYS), sorted(_INTENT_KEYS - set(intent))))
            return probs
        body = {k: v for k, v in intent.items() if k != "intent_sha256"}
        if intent["intent_sha256"] != sha256_bytes(canonical_json(body).encode("utf-8")):
            probs.append("intent_sha256 does not match the intent body")
        txid = intent["txid"]
        if not isinstance(txid, str) or not _TXID_RE.match(txid) or txid != jdir.name:
            probs.append("txid %r is malformed or differs from the journal directory name %r" % (txid, jdir.name))
        if not isinstance(intent["seq"], int) or isinstance(intent["seq"], bool) or intent["seq"] < 1:
            probs.append("seq is not a positive integer")
        if (not isinstance(intent["events_prev_size"], int) or isinstance(intent["events_prev_size"], bool)
                or intent["events_prev_size"] < 0):
            probs.append("events_prev_size is not a non-negative integer")
        if not isinstance(intent["events_prev_sha256"], str) or not _SHA_RE.match(intent["events_prev_sha256"]):
            probs.append("events_prev_sha256 is malformed")
        if not isinstance(intent["event_line"], str):
            probs.append("event_line is not a string")
        targets = intent["targets"]
        if not isinstance(targets, list) or not targets:
            probs.append("targets is empty or not a list")
            return probs
        seen = set()
        for pos, t in enumerate(targets):
            if not isinstance(t, dict) or set(t) != _TARGET_KEYS:
                probs.append("target %d has unexpected keys" % pos)
                continue
            if t["idx"] != pos or isinstance(t["idx"], bool):
                probs.append("target %d idx %r is out of order" % (pos, t["idx"]))
            rel = t["rel"]
            prob = rel_path_problem(rel)
            if prob:
                probs.append(prob)
                continue
            if rel in seen:
                probs.append("duplicate target %s" % rel)
            seen.add(rel)
            if allowed_artifact(rel) is None:
                probs.append("target is not in the artifact allowlist (artifact-paths.json): %s" % rel)
                continue
            try:
                safepaths.contained(self.root, self.root / rel, "journal target")
            except Exception as exc:  # noqa: BLE001 - GateError/UsageError/OSError all mean reject
                probs.append("target escapes the workspace or crosses a link: %s (%s)" % (rel, getattr(exc, "message", exc)))
                continue
            if not isinstance(t["new_sha256"], str) or not _SHA_RE.match(t["new_sha256"]):
                probs.append("target %s: new_sha256 malformed" % rel)
            if not isinstance(t["had_prev"], bool):
                probs.append("target %s: had_prev is not boolean" % rel)
            elif t["had_prev"]:
                if not isinstance(t["prev_sha256"], str) or not _SHA_RE.match(t["prev_sha256"]):
                    probs.append("target %s: prev_sha256 malformed" % rel)
            elif t["prev_sha256"] is not None:
                probs.append("target %s: prev_sha256 set but had_prev is false" % rel)
            # staged / prev bytes must exist and hash to what the intent claims
            sp = jdir / "staged" / ("%d.bin" % pos)
            try:
                if sha256_bytes(sp.read_bytes()) != t["new_sha256"]:
                    probs.append("target %s: staged bytes do not hash to new_sha256" % rel)
            except OSError:
                probs.append("target %s: staged copy missing" % rel)
            pp = jdir / "prev" / ("%d.bin" % pos)
            if t["had_prev"]:
                try:
                    if sha256_bytes(pp.read_bytes()) != t["prev_sha256"]:
                        probs.append("target %s: prev bytes do not hash to prev_sha256" % rel)
                except OSError:
                    probs.append("target %s: prev copy missing" % rel)
            elif pp.exists():
                probs.append("target %s: prev copy present although had_prev is false" % rel)
        if probs:
            return probs
        # the event line must be exactly the next valid event on the current chain prefix
        epath = self.p("events")
        cur = epath.read_bytes() if epath.exists() else b""
        psize = intent["events_prev_size"]
        if len(cur) < psize or sha256_bytes(cur[:psize]) != intent["events_prev_sha256"]:
            return ["events.jsonl does not match the interrupted commit %s (its prefix differs from what the "
                    "commit saw): the event chain is inconsistent with this journal" % jdir.name]
        prefix = cur[:psize]
        probs += self._event_line_problems(prefix, intent, {t["rel"]: t["new_sha256"] for t in targets})
        return probs

    @staticmethod
    def _event_line_problems(prefix, intent, new_hashes):
        probs, prev, seq = [], GENESIS_HASH, 0
        try:
            lines = [x for x in prefix.decode("utf-8").split("\n") if x.strip()]
            for ln in lines:
                ev = parse_json_strict(ln)
                seq, prev = ev["seq"], ev["event_sha256"]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
            return ["events prefix unparsable: %s" % exc]
        line = intent["event_line"]
        if not line.endswith("\n") or line.count("\n") != 1:
            return ["event_line is not exactly one newline-terminated line"]
        try:
            ev = parse_json_strict(line)
        except ValueError as exc:
            return ["event_line is not valid JSON: %s" % exc]
        if not isinstance(ev, dict):
            return ["event_line is not an object"]
        if ev.get("seq") != seq + 1 or intent["seq"] != seq + 1:
            probs.append("event seq %r / intent seq %r is not the next event (%d)" % (ev.get("seq"), intent["seq"],
                                                                                    seq + 1))
        if ev.get("prev_event_sha256") != prev:
            probs.append("event prev_event_sha256 does not match the current chain head")
        body = {k: v for k, v in ev.items() if k != "event_sha256"}
        if ev.get("event_sha256") != sha256_bytes(canonical_json(body).encode("utf-8")):
            probs.append("event_sha256 does not match the event body")
        if canonical_json(ev) + "\n" != line:
            probs.append("event_line is not in canonical form")
        for rel, h in new_hashes.items():
            if (ev.get("artifact_hashes") or {}).get(rel) != h:
                probs.append("event artifact_hash for %s is missing or differs from the staged hash" % rel)
        return probs

    def _staging_proof(self, jdir):
        """None when `jdir` (no intent.json) is PROVABLY a legal incomplete staging: layout already clean, event
        chain clean and every recorded artifact still holds its recorded bytes (so no install ever started).
        Otherwise the reason it cannot be proven."""
        try:
            chain = self.verify_chain(include_anchor=False)
            if chain:
                return "the event chain is inconsistent: %s" % chain[0]
            disc = self.integrity_discrepancies()
        except (UsageError, OSError, ValueError) as exc:
            return "workspace state unreadable: %s" % getattr(exc, "message", exc)
        if disc:
            return "recorded artifacts differ from disk (%s): an install may have started" % ", ".join(
                d["rel"] for d in disc[:3])
        return None

    def _recover_one(self, jdir):
        txid = jdir.name
        tree = self._journal_tree_problems(jdir)
        if tree:
            return self._quarantine(jdir, tree)
        ipath = jdir / "intent.json"
        if not ipath.exists():
            why = self._staging_proof(jdir)
            if why:
                return self._quarantine(jdir, ["journal has no intent.json and is not provably an untouched "
                                               "incomplete staging: " + why], chain_error=why.startswith("the event"))
            shutil.rmtree(jdir, ignore_errors=True)     # staging never completed AND the workspace is provably clean
            return {"txid": txid, "action": "discarded_incomplete_staging"}
        try:
            raw = ipath.read_bytes()
            intent = parse_json_strict(raw)
        except (OSError, ValueError) as exc:
            return self._quarantine(jdir, ["intent.json is unreadable or not strict JSON (%s): a human must "
                                           "inspect the journal" % exc])
        probs = self._validate_intent(jdir, intent)
        if probs:
            return self._quarantine(jdir, probs, chain_error=any(p.startswith(_CHAIN_PROBLEM_PREFIXES)
                                                                 for p in probs))
        epath = self.p("events")
        cur = epath.read_bytes() if epath.exists() else b""
        psize, line = intent["events_prev_size"], intent["event_line"].encode("utf-8")
        tail = cur[psize:]
        appended = tail == line
        if tail and not appended:
            if not line.startswith(tail):
                return self._quarantine(jdir, ["events.jsonl has foreign bytes after commit %s (the tail is not a "
                                               "prefix of the journalled event line): the event chain is "
                                               "inconsistent" % txid], chain_error=True)
            with open(epath, "r+b") as f:          # torn append
                f.truncate(psize)
                f.flush()
                os.fsync(f.fileno())
            cur = cur[:psize]
        targets = intent["targets"]

        def cur_hash(t):
            tp = ext(self.root / t["rel"])
            return sha256_bytes(tp.read_bytes()) if tp.exists() else None

        all_new = all(cur_hash(t) == t["new_sha256"] for t in targets)
        if appended or all_new:
            for t in targets:
                if cur_hash(t) != t["new_sha256"]:
                    sp = jdir / "staged" / ("%d.bin" % t["idx"])
                    atomic_write_bytes(self.root / t["rel"], sp.read_bytes())
            if not appended:
                _append_line(epath, line)
            action = "rolled_forward"
        else:
            for t in targets:
                tp = ext(self.root / t["rel"])
                if t["had_prev"]:
                    if cur_hash(t) != t["prev_sha256"]:
                        atomic_write_bytes(tp, (jdir / "prev" / ("%d.bin" % t["idx"])).read_bytes())
                elif tp.exists():
                    tp.unlink()
            action = "rolled_back"
        for t in targets:     # leftovers of an interrupted atomic_write_bytes
            tp = ext(self.root / t["rel"])
            try:
                for stray in tp.parent.glob(tp.name + ".tmp.*"):
                    stray.unlink()
            except OSError:
                pass
        _fault("recover_before_cleanup")
        shutil.rmtree(jdir, ignore_errors=True)
        return {"txid": txid, "action": action, "seq": intent["seq"],
                "targets": [t["rel"] for t in targets]}

    def _publish(self, writes, hashes, line, seq):
        """Journaled multi-file commit: stage -> intent -> replace each -> append event -> drop journal."""
        txid = "%s-%s" % (time.strftime("%H%M%S"), uuid.uuid4().hex[:8])
        jdir = self.journal_root() / txid
        epath = self.p("events")
        cur = epath.read_bytes() if epath.exists() else b""
        targets = []
        for i, (rel, data) in enumerate(sorted(writes.items())):
            tp = ext(self.root / rel)
            prev = tp.read_bytes() if tp.exists() else None
            _write_fsync(jdir / "staged" / ("%d.bin" % i), data)
            if prev is not None:
                _write_fsync(jdir / "prev" / ("%d.bin" % i), prev)
            targets.append({"idx": i, "rel": rel, "new_sha256": hashes[rel], "had_prev": prev is not None,
                            "prev_sha256": sha256_bytes(prev) if prev is not None else None})
        _fault("staged")
        intent = {"txid": txid, "seq": seq, "targets": targets, "event_line": line.decode("utf-8"),
                  "events_prev_size": len(cur), "events_prev_sha256": sha256_bytes(cur)}
        intent["intent_sha256"] = sha256_bytes(canonical_json(intent).encode("utf-8"))
        atomic_write_bytes(jdir / "intent.json", dumps_human(intent).encode("utf-8"))
        _fault("intent_written")
        for i, t in enumerate(targets):
            _fault("before_replace:%d" % i)
            atomic_write_bytes(self.root / t["rel"], writes[t["rel"]])
            _fault("after_replace:%d" % i)
        _fault("before_append")
        _append_line(epath, line)
        _fault("after_append")
        shutil.rmtree(jdir, ignore_errors=True)


class Tx:
    def __init__(self, ws):
        self.ws = ws
        self._docs = {}      # rel -> (name, kw, doc)
        self._dirty = set()
        self._files = {}     # rel -> bytes (non-JSON generated files)
        self._jsons = {}     # rel -> doc for explicit json writes (non-cached)
        self._pending_events = []

    # -- docs -------------------------------------------------------------
    def doc(self, name, **kw):
        rel = self.ws.rel(name, **kw)
        if rel not in self._docs:
            d = self.ws.load(name, **kw)
            self._docs[rel] = (name, kw, d)
        return self._docs[rel][2]

    def set_doc(self, name, doc, **kw):
        rel = self.ws.rel(name, **kw)
        self._docs[rel] = (name, kw, doc)
        self._dirty.add(rel)

    def touch(self, name, **kw):
        rel = self.ws.rel(name, **kw)
        self.doc(name, **kw)
        self._dirty.add(rel)

    # convenient accessors
    @property
    def results(self):
        return self.doc("results")

    @property
    def run(self):
        return self.doc("run")

    @property
    def issues(self):
        return self.doc("issues")

    @property
    def inputs(self):
        return self.doc("inputs")

    @property
    def calls(self):
        return self.doc("review_calls")

    def write_text(self, name, text, **kw):
        self._files[self.ws.rel(name, **kw)] = to_bytes(text)

    def write_bytes(self, name, data, **kw):
        self._files[self.ws.rel(name, **kw)] = data

    def write_json(self, name, doc, **kw):
        check_authority_json(doc)
        self._files[self.ws.rel(name, **kw)] = dumps_human(doc).encode("utf-8")

    def read_json(self, name, **kw):
        """The CURRENT document inside this transaction: a pending (not yet committed) write wins over the bytes on
        disk, so gates evaluated mid-transaction never read a stale object."""
        rel = self.ws.rel(name, **kw)
        if rel in self._files:
            return json.loads(self._files[rel].decode("utf-8"))
        return self.ws.read_json(name, **kw)

    def alloc(self, prefix):
        counters = self.run.setdefault("counters", {})
        n = int(counters.get(prefix, 0)) + 1
        counters[prefix] = n
        self._dirty.add(self.ws.rel("run"))
        return "%s-%0*d" % (prefix, ID_WIDTH.get(prefix, 4), n)

    # -- commit -----------------------------------------------------------
    def commit(self, action, entity_type="workspace", entity_id=None, from_state=None, to_state=None,
               actor="cli", artifact_refs=None, detail=None, rebaseline=None):
        """Publish all dirty docs/files atomically (journaled), then append one event naming their hashes."""
        from . import state as _state  # local import: avoids cycle
        ws = self.ws
        events = ws.read_events()
        prev = events[-1]["event_sha256"] if events else GENESIS_HASH
        seq = (events[-1]["seq"] if events else 0) + 1

        results = self.results
        results["event_head"] = seq
        results["summary"] = _state.compute_summary(results)
        results["updated_at"] = now_iso()
        self._dirty.add(ws.rel("results"))

        hashes = {}
        writes = {}
        for rel in sorted(self._dirty):
            name, kw, doc = self._docs[rel]
            if doc is None:
                continue
            check_authority_json(doc)
            writes[rel] = dumps_human(doc).encode("utf-8")
        for rel, data in self._files.items():
            writes[rel] = data
        for rel, data in writes.items():
            hashes[rel] = sha256_bytes(data)
        for rel, h in (rebaseline or {}).items():      # repair_integrity: acknowledge hand-edited files
            if rel not in hashes:
                hashes[rel] = h

        ev = {
            "seq": seq,
            "event_id": "EVT-%06d" % seq,
            "timestamp": now_iso(),
            "actor": actor,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "from_state": from_state,
            "to_state": to_state,
            "artifact_refs": sorted(artifact_refs or []),
            "artifact_hashes": hashes,
            "detail": detail or {},
            "tool_version": __version__,
            "prev_event_sha256": prev,
        }
        ev["event_sha256"] = sha256_bytes(canonical_json(ev).encode("utf-8"))
        line = (canonical_json(ev) + "\n").encode("utf-8")
        try:
            ws._publish(writes, hashes, line, seq)
        except Exception:
            # a live (non-crash) failure: restore consistency right away; a real crash leaves the journal for recover
            try:
                ws._recover_locked()
            except Exception:  # noqa: BLE001
                pass
            raise
        ws._write_shadows(writes)
        self._dirty.clear()
        self._files.clear()
        if ws.anchor:
            try:
                ws.write_anchor()
                ws.last_anchor_error = None
            except Exception as exc:  # noqa: BLE001 - the commit itself is durable; surface via ws.last_anchor_error
                ws.last_anchor_error = "%s: %s" % (type(exc).__name__, getattr(exc, "message", exc))
        return ev


def deep(obj):
    return copy.deepcopy(obj)
