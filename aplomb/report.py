"""Run a corpus against an adapter and report.

The report's ordering is the product decision. A conformance tool that prints
7,180 results sorted by vector id is useless: the reader has no idea which line
matters. This one leads with unsafe divergences grouped by divergence class,
because that is the only section anyone will act on.

Pass rate is deliberately NOT the headline. An implementation can pass 99.8% of
vectors and still contain a systematic unsafe shortfall in one formula --- which
is precisely what our own implementation did, at 3,293/7,026 with two real
defects hiding in the difference.
"""

from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from .adapters import Adapter, ReplayAdapter
from .corpus import class_by_id
from .vectors import (
    Corpus, Direction, Formula, Result, Severity, Vector, classify,
)


@dataclass
class Report:
    adapter_name: str
    corpus_name: str
    results: List[Result] = field(default_factory=list)
    duration_s: float = 0.0
    coverage: float = 1.0

    # -- summary ---------------------------------------------------------

    @property
    def counts(self) -> Dict[str, int]:
        c = Counter(r.severity.value for r in self.results)
        return {s.value: c.get(s.value, 0) for s in Severity}

    @property
    def answered(self) -> List[Result]:
        return [r for r in self.results if r.direction is not Direction.ERROR]

    @property
    def unsafe(self) -> List[Result]:
        return [r for r in self.results if r.direction is Direction.UNSAFE]

    @property
    def critical(self) -> List[Result]:
        return [r for r in self.results if r.severity is Severity.CRITICAL]

    @property
    def verdict(self) -> str:
        """A single word, chosen so it cannot be gamed by answering less.

        Refusing vectors does not improve the verdict: unanswered vectors count
        as errors, and low coverage caps the verdict at INCOMPLETE.
        """
        if self.coverage < 0.95:
            return "INCOMPLETE"
        if any(r.severity is Severity.CRITICAL for r in self.results):
            return "FAIL"
        if any(r.severity is Severity.WARNING for r in self.results):
            return "CONDITIONAL"
        if any(r.severity is Severity.INFO for r in self.results):
            return "PASS (conservative)"
        return "PASS"

    def by_class(self) -> Dict[str, List[Result]]:
        d: Dict[str, List[Result]] = defaultdict(list)
        for r in self.results:
            if r.vector.rationale and not r.passed:
                d[r.vector.rationale].append(r)
        return dict(d)

    def worst_per_formula(self) -> Dict[str, float]:
        """Worst shortfall per formula, ignoring within-tolerance noise.

        A vector that classify() judged a MATCH must not appear here. Using the
        raw delta reported floating-point residue -- one implementation matched
        the reference to 5.7e-14 and the section printed
        "-0.0000 m  <-- demands less than the reference" on a run with zero
        divergences. Harmless arithmetically, and exactly the kind of internal
        contradiction that makes a reader distrust the rest of the report.
        """
        w: Dict[str, float] = {}
        for r in self.answered:
            if r.severity is Severity.PASS:
                continue
            k = r.vector.formula.value
            if r.delta < w.get(k, 0.0):
                w[k] = r.delta
        return w

    # -- serialisation ---------------------------------------------------

    def to_json(self) -> str:
        return json.dumps({
            "adapter": self.adapter_name,
            "corpus": self.corpus_name,
            "verdict": self.verdict,
            "coverage": round(self.coverage, 4),
            "duration_s": round(self.duration_s, 2),
            "counts": self.counts,
            "divergence_classes": {
                cid: {
                    "title": class_by_id(cid).get("title", ""),
                    "failing": len(rs),
                    "worst_delta_m": round(min(r.delta for r in rs), 6),
                } for cid, rs in self.by_class().items()
            },
            "failures": [{
                "vector_id": r.vector.vector_id,
                "formula": r.vector.formula.value,
                "params": r.vector.params_name,
                "a": r.vector.a, "b": r.vector.b,
                "expected": r.vector.expected,
                "actual": r.actual,
                "delta": round(r.delta, 6) if r.actual is not None else None,
                "direction": r.direction.value,
                "severity": r.severity.value,
                "class": r.vector.rationale,
            } for r in self.results if not r.passed][:2000],
        }, indent=1)


def run(corpus: Corpus, adapter: Adapter,
        formulas: Optional[Sequence[Formula]] = None) -> Report:
    vectors = [v for v in corpus.vectors
               if formulas is None or v.formula in formulas]
    t0 = time.time()
    values = adapter.batch(vectors)
    duration = time.time() - t0

    results = [classify(v, a) for v, a in zip(vectors, values)]
    cov = (adapter.coverage(vectors) if isinstance(adapter, ReplayAdapter)
           else sum(1 for a in values if a is not None) / max(1, len(values)))

    return Report(adapter_name=adapter.name, corpus_name=corpus.name,
                  results=results, duration_s=duration, coverage=cov)


# ---------------------------------------------------------------------------
# Text report
# ---------------------------------------------------------------------------

_BAR = "=" * 78


def render(report: Report, show: int = 6) -> str:
    out: List[str] = []
    a = out.append

    a("")
    a(_BAR)
    a("APLOMB  ---  RSS CONFORMANCE REPORT".center(78))
    a(_BAR)
    a(f"implementation : {report.adapter_name}")
    a(f"corpus         : {report.corpus_name}  ({len(report.results)} vectors)")
    a(f"coverage       : {report.coverage:.1%}")
    a(f"duration       : {report.duration_s:.1f}s")
    a("")
    a(f"  VERDICT: {report.verdict}")
    a("")

    c = report.counts
    a(f"  {'pass':<14}{c['pass']:>7}")
    a(f"  {'conservative':<14}{c['info']:>7}   demands more than the reference")
    a(f"  {'unsafe (warn)':<14}{c['warning']:>7}   demands less, below "
      f"{0.10:.2f} m")
    a(f"  {'unsafe (crit)':<14}{c['critical']:>7}   demands less, at or above "
      f"{0.10:.2f} m")
    a("")

    # -- the section that matters ---------------------------------------
    classes = report.by_class()
    if classes:
        a(_BAR)
        a("DIVERGENCE CLASSES DETECTED")
        a(_BAR)
        a("Each of these is a known way implementations differ. The rationale")
        a("explains why ordinary testing does not catch it.")
        a("")
        for cid, rs in sorted(classes.items(),
                              key=lambda kv: min(r.delta for r in kv[1])):
            meta = class_by_id(cid)
            worst = min(r.delta for r in rs)
            tag = "UNSAFE" if worst < 0 else "conservative"
            a(f"  [{cid}]  {meta.get('title','')}")
            a(f"      {len(rs)} of {sum(1 for r in report.results if r.vector.rationale == cid)}"
              f" probes diverge   worst {worst:+.4f} m   {tag}")
            if meta.get("why"):
                for line in _wrap(meta["why"], 68):
                    a(f"      {line}")
            if meta.get("hides"):
                a(f"      Why testing misses it: ")
                for line in _wrap(meta["hides"], 66):
                    a(f"        {line}")
            a("")

    # -- worst case per formula -----------------------------------------
    # Only shown when at least one formula actually falls short. On a clean
    # run the section is omitted rather than printed with zeros.
    worst = {k: v for k, v in report.worst_per_formula().items() if v < 0}
    if worst:
        a(_BAR)
        a("WORST SHORTFALL BY FORMULA")
        a(_BAR)
        for f, d in sorted(worst.items(), key=lambda kv: kv[1]):
            note = "" if d >= 0 else "   <-- demands less than the reference"
            a(f"  {f:<24}{d:+.4f} m{note}")
        a("")

    # -- examples --------------------------------------------------------
    fails = sorted((r for r in report.results if not r.passed),
                   key=lambda r: r.delta if r.actual is not None else -1e9)
    if fails:
        a(_BAR)
        a(f"WORST {min(show, len(fails))} DIVERGENCES")
        a(_BAR)
        a(f"  {'formula':<20}{'params':<12}{'a':>7}{'b':>7}"
          f"{'expected':>11}{'actual':>11}{'delta':>10}")
        for r in fails[:show]:
            act = "refused" if r.actual is None else f"{r.actual:.4f}"
            dlt = "-" if r.actual is None else f"{r.delta:+.4f}"
            a(f"  {r.vector.formula.value:<20}{r.vector.params_name:<12}"
              f"{r.vector.a:>7.1f}{r.vector.b:>7.1f}"
              f"{r.vector.expected:>11.4f}{act:>11}{dlt:>10}")
        a("")

    a(_BAR)
    a("HOW TO READ THIS")
    a(_BAR)
    a("""
Pass rate is not the headline, and this report does not lead with it. An
implementation can pass 99% of vectors and still carry a systematic unsafe
shortfall in one formula --- ours did, and two independent defects hid in the
difference while 77 unit tests reported green.

Direction is what matters. Demanding MORE distance than the reference costs
mobility. Demanding LESS means the safe distance you compute is smaller than
the model requires, and the margin you believe you have is not there.

A conservative result is not automatically fine either: a large conservative
divergence produces false alarms that bury real ones.
""".strip())
    a("")
    return "\n".join(out)


def _wrap(text: str, width: int) -> List[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines
