"""Tests for the conformance suite.

A conformance tool that reports FAIL for everything is worthless, and one that
reports PASS for everything is worse. The tests below pin both ends: a correct
implementation must pass, a known-defective one must fail, and the specific
defect must be attributed to the right divergence class.

The negative controls matter more than the positive ones. It is easy to build a
tool that finds problems; the hard part is a tool whose silence means something.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aplomb.adapters import (  # noqa: E402
    InProcessAdapter, ReplayAdapter, SubprocessAdapter,
)
from aplomb.corpus import DIVERGENCE_CLASSES, PARAM_SETS, build_from_reference
from aplomb.report import run  # noqa: E402
from aplomb.vectors import (  # noqa: E402
    Corpus, Direction, Formula, Params, Severity, Vector, classify,
)

CORPUS_PATH = ROOT / "vectors" / "aplomb-rss-v1.json"


def _corpus() -> Corpus:
    return Corpus.load(CORPUS_PATH)


# ---------------------------------------------------------------------------
# The classifier: the tool's entire value judgement
# ---------------------------------------------------------------------------

class TestClassification(unittest.TestCase):

    def _v(self, expected=10.0):
        return Vector("v", Formula.SAME_DIRECTION, "default",
                      PARAM_SETS["default"], 20.0, 10.0, expected, "test")

    def test_exact_match_passes(self):
        r = classify(self._v(), 10.0)
        self.assertIs(r.severity, Severity.PASS)
        self.assertIs(r.direction, Direction.MATCH)

    def test_demanding_more_is_informational_not_a_failure(self):
        """Conservative is costly, not dangerous. It must not read as FAIL."""
        r = classify(self._v(), 12.0)
        self.assertIs(r.direction, Direction.CONSERVATIVE)
        self.assertIs(r.severity, Severity.INFO)

    def test_demanding_less_is_unsafe(self):
        r = classify(self._v(), 9.5)
        self.assertIs(r.direction, Direction.UNSAFE)
        self.assertIs(r.severity, Severity.CRITICAL)

    def test_severity_is_asymmetric(self):
        """The core value judgement: +0.5 m and -0.5 m are not equivalent."""
        over = classify(self._v(), 10.5)
        under = classify(self._v(), 9.5)
        self.assertIs(over.severity, Severity.INFO)
        self.assertIs(under.severity, Severity.CRITICAL)

    def test_small_shortfall_is_warning_not_critical(self):
        r = classify(self._v(), 10.0 - 0.05)
        self.assertIs(r.severity, Severity.WARNING)

    def test_refusal_is_recorded_not_silently_passed(self):
        r = classify(self._v(), None)
        self.assertIs(r.direction, Direction.ERROR)
        self.assertFalse(r.passed)

    def test_nan_is_a_refusal_not_a_value(self):
        """A NaN compares false against everything; passing it through would
        make the comparison silently succeed or silently fail."""
        from aplomb.adapters import _as_float
        self.assertIsNone(_as_float(float("nan")))
        self.assertIsNone(_as_float(float("inf")))


# ---------------------------------------------------------------------------
# Positive and negative controls
# ---------------------------------------------------------------------------

class TestControls(unittest.TestCase):
    """The suite must pass a correct implementation and fail a broken one."""

    @classmethod
    def setUpClass(cls):
        cls.corpus = _corpus()

    def _oracle_adapter(self, name="oracle", perturb=None):
        """An implementation that simply returns the expected value.

        This is the positive control. If the suite cannot report PASS for an
        implementation that is correct by construction, its FAIL verdicts carry
        no information.
        """
        expected = {v.vector_id: v.expected for v in self.corpus.vectors}

        def fn(formula):
            def inner(a, b, p, _f=formula):
                raise AssertionError("oracle is keyed by vector, not inputs")
            return inner

        class _Oracle(InProcessAdapter):
            def __init__(self):
                self.name = name

            def evaluate(self, vector):
                val = expected[vector.vector_id]
                return val if perturb is None else perturb(vector, val)

        return _Oracle()

    def test_correct_implementation_passes(self):
        rep = run(self.corpus, self._oracle_adapter())
        self.assertEqual(rep.verdict, "PASS", rep.counts)
        self.assertEqual(rep.counts["critical"], 0)
        self.assertEqual(rep.counts["warning"], 0)

    def test_uniformly_conservative_implementation_does_not_fail(self):
        """Adding a metre everywhere is wasteful, not dangerous."""
        rep = run(self.corpus, self._oracle_adapter(
            perturb=lambda v, x: x + 1.0))
        self.assertEqual(rep.verdict, "PASS (conservative)")
        self.assertEqual(rep.counts["critical"], 0)

    def test_a_single_unsafe_vector_fails_the_whole_run(self):
        """One systematic shortfall must not be diluted by 7,000 passes."""
        target = self.corpus.vectors[500].vector_id

        def perturb(v, x):
            return x - 0.5 if v.vector_id == target else x

        rep = run(self.corpus, self._oracle_adapter(perturb=perturb))
        self.assertEqual(rep.verdict, "FAIL")
        self.assertEqual(rep.counts["critical"], 1)

    def test_refusing_vectors_does_not_improve_the_verdict(self):
        """A tool that can be gamed by answering less is not a conformance tool."""
        def perturb(v, x):
            return None if v.formula is Formula.OPPOSITE_DIRECTION else x

        rep = run(self.corpus, self._oracle_adapter(perturb=perturb))
        self.assertNotIn(rep.verdict, ("PASS", "PASS (conservative)"))
        self.assertLess(rep.coverage, 0.95)
        self.assertEqual(rep.verdict, "INCOMPLETE")


# ---------------------------------------------------------------------------
# Detection of the defects the suite was built from
# ---------------------------------------------------------------------------

class TestKnownDefectDetection(unittest.TestCase):
    """av-guard carries two defects found by differential testing.

    If the suite cannot rediscover them, it does not work. This is the closest
    thing to an end-to-end acceptance test the tool has.
    """

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "adapters"))
        try:
            import avguard_adapter as A
        except ImportError as e:
            # av-guard is an optional sibling checkout. Skipping is right for a
            # user who only wants the suite; APLOMB_REQUIRE_AVGUARD=1 makes it
            # a hard failure so our own CI cannot pass by skipping the one
            # acceptance test that proves the tool works.
            if os.environ.get("APLOMB_REQUIRE_AVGUARD"):
                raise
            raise unittest.SkipTest(f"av-guard not available: {e}")
        cls.adapter = InProcessAdapter(
            "av-guard", A.same_direction, A.opposite_direction, A.lateral)
        cls.report = run(_corpus(), cls.adapter)

    def test_verdict_is_fail(self):
        self.assertEqual(self.report.verdict, "FAIL")

    def test_correct_lane_defect_is_detected_and_attributed(self):
        classes = self.report.by_class()
        self.assertIn("D-CORRECT-LANE", classes)
        worst = min(r.delta for r in classes["D-CORRECT-LANE"])
        self.assertLess(worst, 0, "must be reported as demanding LESS")

    def test_receding_lateral_defect_is_detected(self):
        self.assertIn("D-RECEDING-LAT", self.report.by_class())

    def test_same_direction_formula_is_reported_as_correct(self):
        """av-guard's same-direction formula agrees to 5.7e-14 with the
        reference. If the suite flagged it, the suite would be wrong."""
        worst = self.report.worst_per_formula().get("same_direction", 0.0)
        self.assertGreater(worst, -1e-6,
                           "same_direction is known-correct; flagging it is a "
                           "false positive in the suite itself")


# ---------------------------------------------------------------------------
# Adapters
# ---------------------------------------------------------------------------

class TestAdapters(unittest.TestCase):

    def test_subprocess_adapter_roundtrip(self):
        """The language-agnostic path is the commercially important one."""
        script = Path(tempfile.mkdtemp()) / "shim.py"
        script.write_text(
            "import sys, json\n"
            "for line in sys.stdin:\n"
            "    line = line.strip()\n"
            "    if not line: continue\n"
            "    d = json.loads(line)\n"
            "    print(json.dumps({'vector_id': d['vector_id'], 'value': 42.0}))\n")
        corpus = _corpus()
        vs = corpus.vectors[:20]
        ad = SubprocessAdapter("shim", [sys.executable, str(script)])
        vals = ad.batch(vs)
        self.assertEqual(len(vals), 20)
        self.assertTrue(all(v == 42.0 for v in vals))

    def test_subprocess_results_are_matched_by_id_not_order(self):
        """A customer may parallelise internally. Order-dependent matching
        would silently attribute answers to the wrong vectors."""
        script = Path(tempfile.mkdtemp()) / "shuffle.py"
        script.write_text(
            "import sys, json\n"
            "out = []\n"
            "for line in sys.stdin:\n"
            "    line = line.strip()\n"
            "    if not line: continue\n"
            "    d = json.loads(line)\n"
            "    out.append({'vector_id': d['vector_id'], 'value': d['a']})\n"
            "for r in reversed(out):\n"
            "    print(json.dumps(r))\n")
        vs = _corpus().vectors[:10]
        ad = SubprocessAdapter("shuffle", [sys.executable, str(script)])
        vals = ad.batch(vs)
        for v, got in zip(vs, vals):
            self.assertEqual(got, v.a, "results mismatched by ordering")

    def test_subprocess_tolerates_log_noise_on_stdout(self):
        script = Path(tempfile.mkdtemp()) / "noisy.py"
        script.write_text(
            "import sys, json\n"
            "print('INFO: starting up')\n"
            "for line in sys.stdin:\n"
            "    line = line.strip()\n"
            "    if not line: continue\n"
            "    d = json.loads(line)\n"
            "    print('DEBUG: computing')\n"
            "    print(json.dumps({'vector_id': d['vector_id'], 'value': 1.0}))\n")
        vs = _corpus().vectors[:5]
        ad = SubprocessAdapter("noisy", [sys.executable, str(script)])
        self.assertTrue(all(v == 1.0 for v in ad.batch(vs)))

    def test_replay_adapter_reports_partial_coverage(self):
        """An air-gapped customer returning 12% of answers must not read as a
        pass on the 12%."""
        vs = _corpus().vectors[:100]
        f = Path(tempfile.mkdtemp()) / "partial.csv"
        f.write_text("vector_id,value\n" +
                     "\n".join(f"{v.vector_id},{v.expected}" for v in vs[:12]))
        ad = ReplayAdapter("partial", f)
        self.assertAlmostEqual(ad.coverage(vs), 0.12, places=3)


# ---------------------------------------------------------------------------
# Corpus integrity
# ---------------------------------------------------------------------------

class TestCorpusIntegrity(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.corpus = _corpus()

    def test_vector_ids_are_unique(self):
        ids = [v.vector_id for v in self.corpus.vectors]
        self.assertEqual(len(ids), len(set(ids)))

    def test_all_divergence_classes_are_represented(self):
        """A probe point that misses the reference grid produces no vectors and
        silently drops its class. Four classes were empty on the first build
        for exactly this reason."""
        present = {v.rationale for v in self.corpus.vectors if v.rationale}
        for cls in DIVERGENCE_CLASSES:
            self.assertIn(cls["id"], present,
                          f"{cls['id']} has no vectors; its probe points "
                          f"probably miss the reference grid")

    def test_every_class_has_at_least_four_probes(self):
        from collections import Counter
        c = Counter(v.rationale for v in self.corpus.vectors if v.rationale)
        for cls in DIVERGENCE_CLASSES:
            self.assertGreaterEqual(c[cls["id"]], 4, cls["id"])

    def test_probes_come_first(self):
        """Probes fail fastest and are what a reader acts on."""
        first = self.corpus.vectors[0]
        self.assertTrue(first.rationale)

    def test_every_class_documents_why_testing_misses_it(self):
        """The rationale is the product. A class without one is a bare
        assertion that some number differs."""
        for cls in DIVERGENCE_CLASSES:
            for key in ("title", "why", "hides", "found_by"):
                self.assertTrue(cls.get(key), f"{cls['id']} missing {key}")

    def test_expectations_are_not_ours(self):
        """A conformance suite whose expectations came from the tool's own
        author is circular. Every vector must name an external source."""
        for v in self.corpus.vectors:
            self.assertIn("ad-rss-lib", v.provenance)

    def test_schema_version_mismatch_is_refused(self):
        d = json.loads(CORPUS_PATH.read_text())
        d["schema_version"] = "0.9"
        f = Path(tempfile.mkdtemp()) / "old.json"
        f.write_text(json.dumps(d))
        with self.assertRaises(ValueError):
            Corpus.load(f)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestInjectedDefects(unittest.TestCase):
    """Controlled validation: inject a known defect, check the verdict.

    Running against av-guard shows Aplomb finding two real defects, which is
    convincing but uncontrolled --- we did not choose those defects, so we
    cannot say what the tool would have missed.

    Here the defect is chosen. Each case asserts the verdict AND the direction,
    because the direction is the judgement the tool exists to make. Two of these
    cases are the interesting ones: dropping the lead's braking term, and losing
    the factor of one half, both make the implementation demand MORE distance.
    A tool that merely asked "does it match?" would report those as failures.
    They are wasteful, not dangerous, and Aplomb must say so.
    """

    ADAPTER = ROOT / "examples" / "demo_impl.py"

    def _run(self, defect: str):
        import importlib.util
        env = os.environ.get("APLOMB_DEFECT")
        os.environ["APLOMB_DEFECT"] = defect
        try:
            spec = importlib.util.spec_from_file_location(
                f"demo_{defect}", self.ADAPTER)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            ad = InProcessAdapter(f"demo[{defect}]", mod.same_direction)
            return run(_corpus(), ad, [Formula.SAME_DIRECTION])
        finally:
            if env is None:
                os.environ.pop("APLOMB_DEFECT", None)
            else:
                os.environ["APLOMB_DEFECT"] = env

    def test_correct_implementation_passes(self):
        """The negative control. If this fails, every FAIL below is noise."""
        rep = self._run("none")
        self.assertEqual(rep.verdict, "PASS", rep.counts)

    def test_dropped_acceleration_term_is_unsafe(self):
        rep = self._run("no_creep")
        self.assertEqual(rep.verdict, "FAIL")
        self.assertGreater(rep.counts["critical"], 100)

    def test_unclamped_negative_distance_is_unsafe(self):
        rep = self._run("no_clamp")
        self.assertEqual(rep.verdict, "FAIL")

    def test_ignoring_lead_braking_is_conservative_not_unsafe(self):
        """The case that separates a conformance tool from a diff.

        Dropping -v_f^2/(2*b_max) makes the implementation demand MORE
        distance. It is a real defect and it will hurt mobility, but it will
        not put anyone closer to a collision, and reporting it as FAIL would
        train users to ignore the verdict.
        """
        rep = self._run("ignore_bmax")
        self.assertEqual(rep.verdict, "PASS (conservative)")
        self.assertEqual(rep.counts["critical"], 0)
        self.assertGreater(rep.counts["info"], 100)

    def test_lost_one_half_factor_is_conservative(self):
        rep = self._run("half_rho_sq")
        self.assertEqual(rep.verdict, "PASS (conservative)")
        self.assertEqual(rep.counts["critical"], 0)

    def test_uniform_safety_pad_is_conservative(self):
        rep = self._run("conservative")
        self.assertEqual(rep.verdict, "PASS (conservative)")
        self.assertEqual(rep.counts["info"], rep.counts["info"])
        self.assertEqual(rep.counts["critical"], 0)

    def test_every_documented_defect_is_exercised(self):
        """A defect listed in the demo but never tested is a claim we do not
        check. Fails if someone adds one without a test."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("demo_list", self.ADAPTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        tested = {"none", "no_creep", "half_rho_sq", "no_clamp",
                  "ignore_bmax", "conservative"}
        self.assertEqual(set(mod.DEFECTS), tested,
                         "demo_impl.DEFECTS and the tests above have diverged")


class TestReportDoesNotContradictItself(unittest.TestCase):
    """A PASS report must not also claim a shortfall.

    worst_per_formula originally used the raw delta, so an implementation
    matching the reference to 5.7e-14 produced

        WORST SHORTFALL BY FORMULA
          same_direction   -0.0000 m   <-- demands less than the reference

    on a run with zero divergences. Arithmetically harmless; but a report that
    contradicts itself in one section teaches the reader to discount the others,
    and this tool's whole value is that its verdicts are trusted.
    """

    def _oracle(self, perturb=None, name="oracle"):
        corpus = _corpus()
        expected = {v.vector_id: v.expected for v in corpus.vectors}

        class _O(InProcessAdapter):
            def __init__(self):
                self.name = name

            def evaluate(self, vector):
                val = expected[vector.vector_id]
                return val if perturb is None else perturb(vector, val)

        return _O()

    def test_within_tolerance_noise_is_not_a_shortfall(self):
        """Deltas that classify() called a MATCH must not appear as shortfalls."""
        rep = run(_corpus(), self._oracle(
            perturb=lambda v, x: x - 1e-14))
        self.assertEqual(rep.verdict, "PASS")
        self.assertEqual(rep.worst_per_formula(), {},
                         "floating-point residue reported as a shortfall")

    def test_pass_report_omits_the_shortfall_section(self):
        from aplomb.report import render
        text = render(run(_corpus(), self._oracle()))
        self.assertNotIn("WORST SHORTFALL", text)
        self.assertIn("VERDICT: PASS", text)

    def test_conservative_report_omits_the_shortfall_section(self):
        """Demanding more is not a shortfall and must not be printed as one."""
        from aplomb.report import render
        text = render(run(_corpus(), self._oracle(
            perturb=lambda v, x: x + 0.5)))
        self.assertNotIn("WORST SHORTFALL", text)

    def test_real_shortfall_is_still_reported(self):
        """The suppression must not hide a genuine finding."""
        from aplomb.report import render

        def perturb(v, x):
            return x - 0.5 if v.formula is Formula.LATERAL else x

        rep = run(_corpus(), self._oracle(perturb=perturb))
        text = render(rep)
        self.assertIn("WORST SHORTFALL", text)
        self.assertIn("lateral", rep.worst_per_formula())
        self.assertNotIn("same_direction", rep.worst_per_formula(),
                         "an unperturbed formula must not appear")
