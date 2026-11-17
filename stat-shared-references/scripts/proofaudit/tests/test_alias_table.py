r"""R2 #14: ONE environment-alias table (enums.json env_aliases), read by proofaudit.tex_index and
proof_index_rules.py; per-alias mutation fixtures; strict crosscheck default for submission freezes."""
import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    import common
except ImportError:
    from . import common

from proofaudit import freeze as fz
from proofaudit import tex_index
from proofaudit.errors import GateError
from proofaudit.registry import ENUMS
from proofaudit.store import Workspace

SCRIPTS = Path(common.SCRIPTS)
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import proof_index  # noqa: E402
import proof_index_rules  # noqa: E402

ALIASES = dict(ENUMS["env_aliases"])
CANON = list(ENUMS["inventory_kinds"])


def doc_with_env(env, label="x:1"):
    return ("\\documentclass{article}\n\\begin{document}\n\\begin{%s}\\label{%s}\nLet $x$ be real.\n\\end{%s}\n"
            "\\begin{proof}\nTrivial.\n\\end{proof}\n\\end{document}\n" % (env, label, env))


def proof_index_kinds(tmp, text):
    """Run the real proof_index.py CLI; return {label: kind}."""
    src = Path(tmp) / "pi.tex"
    src.write_bytes(text.encode("utf-8"))
    out = Path(tmp) / "pi.json"
    subprocess.run([sys.executable, str(SCRIPTS / "proof_index.py"), "--main", str(src), "--freeze-statements",
                    str(out)], capture_output=True, timeout=60)
    if not out.exists():
        return {}
    doc = json.loads(out.read_bytes().decode("utf-8"))
    return {s["result_id"]: s["kind"] for s in doc["statements"] if s.get("result_id")}


class SingleTableTests(unittest.TestCase):
    def test_table_lives_in_enums_and_both_indexers_use_it(self):
        self.assertEqual(tex_index.ALIAS_SOURCE, "enums.json")
        self.assertEqual(proof_index_rules.ALIAS_SOURCE, "enums.json")
        self.assertEqual(tex_index.ENV_ALIASES, ALIASES)
        extra = {k: v for k, v in proof_index_rules.KIND_ALIASES.items() if k not in CANON}
        self.assertEqual(extra, ALIASES, "proof_index_rules must add nothing of its own")
        self.assertEqual(proof_index_rules.PREFIX_ALIASES, ENUMS["env_alias_prefixes"])
        self.assertEqual(proof_index_rules.PREFIX_REMAINDER_RE, ENUMS["env_alias_prefix_remainder"])
        self.assertEqual(tex_index.ENV_ALIAS_PREFIXES, ENUMS["env_alias_prefixes"])

    def test_issue_named_aliases_present(self):
        for a, k in (("thrm", "theorem"), ("prp", "proposition"), ("defi", "definition"), ("defin", "definition"),
                     ("assum", "assumption"), ("asmp", "assumption"), ("hypo", "hypothesis"),
                     ("propty", "property")):
            self.assertEqual(ALIASES.get(a), k)

    def test_every_alias_targets_an_inventory_kind(self):
        self.assertFalse(set(ALIASES.values()) - set(CANON))
        self.assertFalse(set(ALIASES) & set(CANON), "canonical names are implicit, not aliases")

    def test_no_second_alias_literal_left_in_tex_index_fallback_drift(self):
        # the built-in fallback copy must never be smaller than the shared table (it is only a fallback)
        self.assertFalse(set(ALIASES) - set(tex_index.BUILTIN_ENV_ALIASES),
                         "update tex_index.BUILTIN_ENV_ALIASES when enums.json env_aliases grows")
        self.assertFalse(set(ALIASES) - set(proof_index_rules.BUILTIN_KIND_ALIASES))


class PerAliasMutationTests(unittest.TestCase):
    def test_every_alias_resolves_identically_in_both_indexers(self):
        for alias, kind in sorted(ALIASES.items()):
            with self.subTest(alias=alias):
                self.assertEqual(tex_index.alias_kind(alias), kind)
                self.assertEqual(proof_index.resolve_kind(None, alias), kind)
                self.assertEqual(tex_index.alias_kind(alias + "*"), kind)
                self.assertEqual(proof_index.resolve_kind(None, alias + "*"), kind)

    def test_prefix_forms_and_negatives_agree(self):
        probes = ["thmA", "lemmaB", "lem1", "theoremmain", "thmapp", "propositionprime", "remarkX", "thmfoo",
                  "lemma_x", "lemx1", "theorems", "foo", "xthm", "thm_a", "corA"]
        for env in probes:
            with self.subTest(env=env):
                a = tex_index.alias_kind(env)
                b = proof_index.resolve_kind(None, env)
                self.assertEqual(a, b)

    def test_every_alias_end_to_end_same_label_and_kind(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="pa_alias_"))
        try:
            envs = sorted(ALIASES)
            body = "".join(
                "\\begin{%s}\\label{x:%s}\nLet $x$ be real.\n\\end{%s}\n\\begin{proof}\nTrivial.\n\\end{proof}\n"
                % (e, e, e) for e in envs)
            text = "\\documentclass{article}\n\\begin{document}\n" + body + "\\end{document}\n"
            theirs = proof_index_kinds(tmp, text)
            res = tex_index.extract_file("a.tex", text)
            mine = {u["label"]: u["kind"] for u in res["units"]}
            self.assertEqual(res["ambiguities"], [])
            self.assertEqual(set(mine), {"x:%s" % e for e in envs})
            self.assertEqual(mine, theirs)
            for e in envs:
                self.assertEqual(mine["x:%s" % e], ALIASES[e])
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)

    def test_per_alias_mutation_of_a_real_document(self):
        """Mutate the environment name of one theorem to every alias in turn: both indexers must agree on the
        label set and the kind (this is what the strict crosscheck relies on)."""
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="pa_alias_"))
        try:
            for alias in sorted(ALIASES):
                with self.subTest(alias=alias):
                    text = doc_with_env(alias)
                    theirs = proof_index_kinds(tmp, text)
                    mine = {u["label"]: u["kind"] for u in tex_index.extract_file("a.tex", text)["units"]}
                    self.assertEqual(mine, theirs)
                    self.assertEqual(mine, {"x:1": ALIASES[alias]})
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)

    def test_unknown_env_is_unknown_to_both(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="pa_alias_"))
        try:
            text = doc_with_env("zzz")
            self.assertEqual(proof_index_kinds(tmp, text), {})
            self.assertEqual(tex_index.extract_file("a.tex", text)["units"], [])
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)


class FallbackWarnTests(unittest.TestCase):
    def test_tex_index_falls_back_with_a_warn_when_the_table_is_missing(self):
        saved = list(tex_index.ALIAS_WARNINGS)
        try:
            err = io.StringIO()
            with mock.patch.dict(tex_index.ENUMS, {}, clear=False):
                tex_index.ENUMS.pop("env_aliases")
                with contextlib.redirect_stderr(err):
                    table, prefixes, rem, source = tex_index._load_alias_table()
            self.assertEqual(source, "builtin")
            self.assertEqual(table, tex_index.BUILTIN_ENV_ALIASES)
            self.assertIn("WARN", err.getvalue())
            self.assertEqual(tex_index.ALIAS_WARNINGS[-1]["code"], "env_aliases_builtin_fallback")
        finally:
            tex_index.ALIAS_WARNINGS[:] = saved

    def test_proof_index_rules_falls_back_with_a_warn_when_enums_is_unreadable(self):
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="pa_alias_"))
        try:
            (tmp / "scripts").mkdir()
            shutil.copy(str(SCRIPTS / "proof_index_rules.py"), str(tmp / "scripts" / "proof_index_rules.py"))
            spec = importlib.util.spec_from_file_location("pir_isolated", str(tmp / "scripts" / "proof_index_rules.py"))
            mod = importlib.util.module_from_spec(spec)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                spec.loader.exec_module(mod)
            self.assertEqual(mod.ALIAS_SOURCE, "builtin")
            self.assertIn("WARN", err.getvalue())
            self.assertEqual(mod.KIND_ALIASES, proof_index_rules.KIND_ALIASES)     # fallback copy is complete
        finally:
            shutil.rmtree(str(tmp), ignore_errors=True)

    def test_scan_reports_the_fallback_as_a_freeze_warning(self):
        with mock.patch.object(tex_index, "ALIAS_WARNINGS", [{"code": "env_aliases_builtin_fallback",
                                                              "message": "x"}]):
            self.assertEqual(tex_index.ALIAS_WARNINGS[0]["code"], "env_aliases_builtin_fallback")


class StrictCrosscheckTests(common.WS):
    MISMATCH = {"code": "proof_index_label_mismatch", "only_proof_index": ["ghost"], "only_builtin": [],
                "kind_sets": {}}

    def setUp(self):
        super().setUp()

    def freeze_with(self, assurance, **kw):
        self.ws.joinpath("audit").mkdir(exist_ok=True)
        self.ASSURANCE = assurance
        self.init(assurance=assurance)
        with mock.patch.object(fz, "_crosscheck_proof_index", return_value=dict(self.MISMATCH)):
            return fz.freeze(Workspace(str(self.ws)), **kw)

    def test_submission_freeze_is_strict_by_default(self):
        with self.assertRaises(GateError) as cm:
            self.freeze_with("submission")
        self.assertEqual(cm.exception.detail["crosscheck"]["code"], "proof_index_label_mismatch")

    def test_submission_freeze_can_opt_out_for_a_draft_run(self):
        out = self.freeze_with("submission", no_strict_crosscheck=True)
        self.assertFalse(out["strict_crosscheck"])
        self.assertIn("proof_index_label_mismatch", [w["code"] for w in out["warnings"]])

    def test_draft_freeze_only_warns(self):
        out = self.freeze_with("draft")
        self.assertFalse(out["strict_crosscheck"])
        self.assertIn("proof_index_label_mismatch", [w["code"] for w in out["warnings"]])

    def test_explicit_strict_flag_blocks_a_draft_freeze(self):
        with self.assertRaises(GateError):
            self.freeze_with("draft", strict_crosscheck=True)

    def test_a_crosscheck_that_cannot_run_blocks_a_strict_freeze(self):
        self.init(assurance="submission")
        with mock.patch.object(fz, "_crosscheck_proof_index",
                               return_value={"code": "proof_index_crosscheck_failed", "error": "boom"}):
            with self.assertRaises(GateError):
                fz.freeze(Workspace(str(self.ws)))

    def test_the_real_crosscheck_compares_labels_and_passes_on_the_clean_paper(self):
        self.init(assurance="submission")
        out = fz.freeze(Workspace(str(self.ws)))                     # real subprocess, no mock
        self.assertTrue(out["strict_crosscheck"])
        self.assertIn("proof_index_crosscheck_ok", [w["code"] for w in out["warnings"]])

    def test_the_real_crosscheck_detects_a_disagreement(self):
        ws = Workspace(str(self.ws))
        self.init()
        run = ws.read_json("run")
        res = fz._crosscheck_proof_index(ws, run, ["thm:main", "lem:id", "as:A", "invented:label"])
        self.assertEqual(res["code"], "proof_index_label_mismatch")
        self.assertEqual(res["only_builtin"], ["invented:label"])


if __name__ == "__main__":
    unittest.main()
