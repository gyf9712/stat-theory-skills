import json
import threading
import unittest

try:
    import common
except ImportError:  # run as package
    from . import common  # noqa: F401

from proofaudit import codec
from proofaudit.errors import UsageError
from proofaudit.store import Workspace, atomic_write_bytes, GENESIS_HASH


class CodecTests(common.WS):
    def test_statement_hash_stable_across_crlf_lf(self):
        lf = "\\begin{theorem}\nA\nB\n\\end{theorem}\n"
        crlf = lf.replace("\n", "\r\n")
        self.assertEqual(codec.sha256_text(lf), codec.sha256_text(crlf))
        self.assertNotEqual(codec.sha256_text(lf), codec.sha256_text(lf + "x"))

    def test_freeze_hash_same_for_crlf_source(self):
        self.init()
        self.ok("freeze")
        h_lf = {u: json.loads((self.ws / ("audit/01_index/statements/%s.json" % u)).read_text())["verbatim_sha256"]
                for u in self.units()}
        # second workspace with CRLF source gives identical statement hashes
        self.ws2 = self.tmp / "paper2"
        self.ws2.mkdir()
        (self.ws2 / "paper.tex").write_bytes(self.TEX.replace("\n", "\r\n").encode("utf-8"))
        import io, contextlib
        from proofaudit import cli
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["init", "--workspace", str(self.ws2), "--main", str(self.ws2 / "paper.tex")]), 0)
            self.assertEqual(cli.main(["freeze", "--workspace", str(self.ws2)]), 0)
        h_crlf = {u: json.loads((self.ws2 / ("audit/01_index/statements/%s.json" % u)).read_text())["verbatim_sha256"]
                  for u in h_lf}
        self.assertEqual(h_lf, h_crlf)
        # but the raw manifest hashes differ and line endings are recorded
        m2 = json.loads((self.ws2 / "audit/state/frozen_manifest.json").read_text())
        self.assertEqual(m2["source_files"][0]["line_endings"], "CRLF")

    def test_strict_utf8_rejected(self):
        bad = self.tmp / "bad.tex"
        bad.write_bytes(b"\\begin{theorem} \xff\xfe \\end{theorem}")
        with self.assertRaises(UsageError):
            codec.read_source(bad)

    def test_bom_stripped_and_recorded(self):
        p = self.tmp / "bom.tex"
        p.write_bytes(b"\xef\xbb\xbfhello\r\n")
        text, info = codec.read_source(p)
        self.assertEqual(text, "hello\n")
        self.assertEqual(info["encoding"], "utf-8-sig")
        self.assertEqual(info["line_endings"], "CRLF")

    def test_canonical_json_and_no_floats(self):
        self.assertEqual(codec.canonical_json({"b": 1, "a": "é"}), '{"a":"é","b":1}')
        with self.assertRaises(ValueError):
            codec.check_authority_json({"x": 0.5})
        with self.assertRaises(ValueError):
            codec.parse_json_strict('{"a": NaN}')
        with self.assertRaises(ValueError):
            codec.parse_json_strict('{"a": 1, "a": 2}')

    def test_generated_text_is_lf_nobom(self):
        b = codec.to_bytes("a\r\nb\r\n\r\n")
        self.assertEqual(b, b"a\nb\n")


class StoreTests(common.WS):
    def test_atomic_write_leaves_no_temp(self):
        p = self.tmp / "d" / "f.json"
        atomic_write_bytes(p, b"{}\n")
        atomic_write_bytes(p, b'{"a":1}\n')
        self.assertEqual(p.read_bytes(), b'{"a":1}\n')
        self.assertEqual([x.name for x in p.parent.iterdir()], ["f.json"])

    def test_relative_workspace_rejected(self):
        with self.assertRaises(UsageError):
            Workspace("relative/dir")

    def test_concurrent_id_allocation_unique(self):
        self.init()
        ids, errs = [], []

        def worker():
            try:
                ws = Workspace(str(self.ws))
                for _ in range(6):
                    with ws.tx() as tx:
                        i = tx.alloc("I")
                        tx.commit("test_alloc", "issue", i)
                        ids.append(i)
            except Exception as exc:  # noqa: BLE001
                errs.append(repr(exc))

        ts = [threading.Thread(target=worker) for _ in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(len(ids), 36)
        self.assertEqual(len(set(ids)), 36)
        self.assertEqual(Workspace(str(self.ws)).verify_chain(), [])

    def test_lock_conflict_exit_4(self):
        self.init()
        ws = Workspace(str(self.ws), lock_timeout=0.3)
        with ws.lock():
            other = Workspace(str(self.ws), lock_timeout=0.3)
            from proofaudit.errors import LockError
            with self.assertRaises(LockError):
                with other.lock():
                    pass

    def test_event_chain_detects_edit(self):
        self.init()
        self.ok("freeze")
        ws = Workspace(str(self.ws))
        self.assertEqual(ws.verify_chain(), [])
        ev = ws.p("events")
        lines = ev.read_bytes().decode().split("\n")
        d = json.loads(lines[1])
        d["action"] = "forged"
        lines[1] = json.dumps(d, sort_keys=True, separators=(",", ":"))
        ev.write_bytes("\n".join(lines).encode())
        self.assertTrue(ws.verify_chain())
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)

    def test_hand_edit_of_authority_file_detected(self):
        self.init()
        self.ok("freeze")
        p = self.ws / "audit/state/RESULTS.json"
        d = json.loads(p.read_text())
        u = next(iter(d["results"]))
        d["results"][u]["verdict"] = "AUDIT_PASS"
        p.write_text(json.dumps(d, indent=2), encoding="utf-8")
        code, out = self.run_cli("validate")
        self.assertEqual(code, 1)
        self.assertTrue(any("outside the CLI" in e for e in out["errors"]))

    def test_registry_loaded(self):
        from proofaudit.registry import ENUMS, PATHS
        self.assertIn("PENDING_PREDECESSOR_CLAUSE", ENUMS["input_provenance"])
        self.assertEqual(ENUMS["mechanical_severity_to_s"], {"CRITICAL": "S0", "HIGH": "S1", "MEDIUM": "S2", "LOW": "S3"})
        self.assertIn("results", PATHS)


if __name__ == "__main__":
    unittest.main()
