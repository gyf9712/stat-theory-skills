"""R2 #11 (freeze half): a formatting-only revision keeps verdict/gate and rebinds the local check through
localcheck.rebind_local_check; every other case is STALE with a recorded reason."""
import unittest
from unittest import mock

try:
    import common
except ImportError:
    from . import common

from proofaudit import localcheck
from proofaudit.store import Workspace


def recording(calls, real=None, fail=None, ret="pass"):
    """Wrap (or replace) localcheck.rebind_local_check and record how freeze calls it."""
    def rebind(ws, unit_id, old_stmt, new_stmt, *a, **k):
        calls.append((unit_id, old_stmt["statement_id"], new_stmt["statement_id"]))
        if fail:
            raise RuntimeError(fail)
        if ret is None:
            return None
        return real(ws, unit_id, old_stmt, new_stmt, *a, **k)
    return rebind


REAL = localcheck.rebind_local_check


class RebindBase(common.WS):
    def setUp(self):
        super().setUp()
        self.init()
        self.ok("freeze")
        self.lem, self.thm = self.uid("lem:id"), self.uid("thm:main")
        self.set_state(self.lem, "CHECKING")             # the review lifecycle is not under test here
        self.local_check(self.lem)
        self.finalize_directly(self.lem)
        self.finalize_directly(self.thm)

    def set_state(self, uid, state):
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            tx.results["results"][uid]["workflow_state"] = state
            tx.commit("test_state", "result", uid)

    def finalize_directly(self, uid):
        ws = Workspace(str(self.ws))
        with ws.tx() as tx:
            r = tx.results["results"][uid]
            r["workflow_state"], r["verdict"], r["reviewed"] = "FINALIZED", "AUDIT_PASS", True
            tx.commit("test_finalize", "result", uid)

    def edit_paper(self, old, new):
        raw = self.paper.read_bytes()
        self.assertIn(old, raw)
        self.paper.write_bytes(raw.replace(old, new, 1))

    def problems(self, uid):
        ws = Workspace(str(self.ws))
        return localcheck.problems(ws, ws.read_json("results"), ws.read_json("graph"), ws.read_json("issues"),
                                   ws.read_json("inputs"), uid)

    def check_doc(self, uid):
        return Workspace(str(self.ws)).read_json("local_check", unit_id=uid)

    def actions(self):
        return [e["action"] for e in Workspace(str(self.ws)).read_events()]

    def integrity_ok(self):
        self.assertEqual(Workspace(str(self.ws)).integrity_report()["errors"], [])

    FORMAT_EDIT = (b"For all real $x$,", b"% reviewer note: obvious\nFor   all real $x$,")


class FormattingOnlyTests(RebindBase):
    def test_function_is_called_with_the_statement_objects_and_the_unit_keeps_its_verdict(self):
        calls = []
        self.edit_paper(*self.FORMAT_EDIT)
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, REAL), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["reformatted"], [self.lem])
        self.assertEqual(calls, [(self.lem, "ST-%s-r001" % self.lem, "ST-%s-r002" % self.lem)])
        self.assertEqual(r["local_checks_rebound"], [self.lem])
        self.assertEqual(r["local_checks_stale"], [])
        self.assertEqual(self.state(self.lem), "FINALIZED")
        self.assertEqual(self.units()[self.lem]["verdict"], "AUDIT_PASS")
        chk = self.check_doc(self.lem)
        self.assertEqual(chk["statement_id"], "ST-%s-r002" % self.lem)
        self.assertEqual(chk["rebound_from"][0]["statement_id"], "ST-%s-r001" % self.lem)     # provenance kept
        self.assertEqual([e for e in self.problems(self.lem) if "bound to a different" in e], [])
        self.assertIn("rebind_local_check", self.actions())
        self.integrity_ok()

    def test_missing_function_marks_the_unit_stale_and_says_why(self):
        self.edit_paper(*self.FORMAT_EDIT)
        with mock.patch.object(localcheck, "rebind_local_check", None, create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["local_checks_stale"], [self.lem])
        self.assertEqual(self.state(self.lem), "STALE")
        why = self.units()[self.lem]["stale_reason"]
        self.assertIn("not available", why)
        self.assertIn("formatting_only_revision_local_check_not_rebound", why)
        self.assertEqual(self.state(self.thm), "FINALIZED")            # only the unit with the unbound check
        self.integrity_ok()

    def test_raising_function_marks_the_unit_stale(self):
        calls = []
        self.edit_paper(*self.FORMAT_EDIT)
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, fail="disk full"), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["local_checks_stale"], [self.lem])
        self.assertIn("disk full", self.units()[self.lem]["stale_reason"])

    def test_function_that_refuses_marks_the_unit_stale(self):
        calls = []
        self.edit_paper(*self.FORMAT_EDIT)
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, ret=None), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["local_checks_stale"], [self.lem])
        self.assertIn("refused", self.units()[self.lem]["stale_reason"])
        self.assertEqual(self.state(self.lem), "STALE")

    def test_unit_without_a_local_check_is_untouched(self):
        calls = []
        self.edit_paper(b"Under Assumption~\\ref{as:A},", b"Under   Assumption~\\ref{as:A},")
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, REAL), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["reformatted"], [self.thm])
        self.assertEqual(calls, [])
        self.assertEqual(self.state(self.thm), "FINALIZED")


class OtherCasesAreStaleTests(RebindBase):
    def test_semantic_statement_edit_never_rebinds_and_stales_the_consumer_with_a_reason(self):
        calls = []
        self.edit_paper(b"x^2+2x+1", b"x^2+2x+2")
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, REAL), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(calls, [])
        self.assertEqual(r["revised"], [self.lem])
        self.assertEqual(self.state(self.lem), "STATEMENT_FROZEN")
        self.assertEqual(self.state(self.thm), "STALE")
        self.assertIn("depends_on_a_changed_unit", self.units()[self.thm]["stale_reason"])
        self.assertTrue(self.problems(self.lem))                      # the old check no longer holds

    def test_formatting_statement_edit_plus_changed_proof_is_stale_not_rebound(self):
        calls = []
        self.edit_paper(*self.FORMAT_EDIT)
        self.edit_paper(b"Expand the square.", b"Expand the square and then simplify.")
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, REAL), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(calls, [])
        self.assertIn(self.lem, r["stale"])
        self.assertEqual(self.state(self.lem), "STALE")
        self.assertIn("proof_changed", self.units()[self.lem]["stale_reason"])

    def test_proof_only_reformatting_refreshes_the_proof_hash_binding(self):
        calls = []
        old = self.check_doc(self.lem)["proof_sha256"]
        self.edit_paper(b"Expand the square.", b"% harmless note\nExpand   the square.")
        with mock.patch.object(localcheck, "rebind_local_check", recording(calls, REAL), create=True):
            r = self.ok("freeze", "--new-revision")
        self.assertEqual(r["proof_reformatted"], [self.lem])
        self.assertEqual(calls, [])                                   # statement unchanged: nothing to re-point
        self.assertEqual(r["local_checks_rebound"], [self.lem])
        chk = self.check_doc(self.lem)
        self.assertNotEqual(chk["proof_sha256"], old)
        self.assertEqual(chk["rebound_from"][-1]["proof_sha256"], old)   # old binding kept as provenance
        self.assertEqual(self.state(self.lem), "FINALIZED")
        self.assertEqual([e for e in self.problems(self.lem) if "bound to a different" in e], [])
        self.integrity_ok()

    def test_semantic_proof_edit_stales_even_though_only_the_proof_changed(self):
        self.edit_paper(b"Expand the square.", b"Expand the cube.")
        r = self.ok("freeze", "--new-revision")
        self.assertIn(self.lem, r["stale"])
        self.assertIn("proof_changed", self.units()[self.lem]["stale_reason"])


if __name__ == "__main__":
    unittest.main()
