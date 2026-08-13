"""Build the vector corpus.

Two kinds of vector, and the distinction matters commercially.

**Swept grid.** A regular sweep of speeds across several parameter sets. Cheap
to generate, good coverage, finds gross errors. Any competent team could build
this themselves in a day.

**Targeted probes.** Vectors placed at points where implementations are known to
diverge. Each carries a rationale naming the divergence class it detects. These
are the product: they encode findings that cost real investigation, and a
customer cannot write them without first having made the mistakes.

The probe classes below come from two sources: differential testing our own RSS
implementation against Intel's ad-rss-lib, which found two unsafe-direction
defects that 77 unit tests had missed; and the structure of the RSS formulas
themselves, where certain terms vanish and hide errors.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List

from .vectors import Corpus, Formula, Params, SCHEMA_VERSION, Vector

# Parameter sets. Deliberately spread: an implementation can coincide with the
# reference at one setting and diverge everywhere else, so agreement at a
# single point is weak evidence.
PARAM_SETS: Dict[str, Params] = {
    "default": Params(0.6, 3.0, 4.0, 8.0, 2.0, 1.5, 1.5, 0.30),
    "measured": Params(0.6, 6.2, 4.0, 10.2, 2.0, 3.6, 1.5, 0.30),
    "fast_rho": Params(0.2, 3.0, 4.0, 8.0, 2.0, 1.5, 1.5, 0.30),
    "slow_rho": Params(1.2, 3.0, 4.0, 8.0, 2.0, 1.5, 1.5, 0.30),
    "symmetric": Params(0.3, 2.0, 7.0, 7.0, 3.5, 1.0, 2.0, 0.10),
    "weak_brake": Params(0.9, 1.0, 2.5, 9.5, 1.25, 0.5, 0.8, 0.50),
}


# ---------------------------------------------------------------------------
# Divergence classes
# ---------------------------------------------------------------------------
#
# Each entry names a way implementations are known to differ, why it hides from
# ordinary testing, and where in the input space it becomes visible.

DIVERGENCE_CLASSES = [
    {
        "id": "D-CORRECT-LANE",
        "title": "brake_min_correct applied to the wrong vehicle",
        "formula": Formula.OPPOSITE_DIRECTION,
        "why": "RSS assigns the correct-lane vehicle the weaker "
               "brake_min_correct, on the principle that a vehicle with right "
               "of way should not be assumed to brake as hard as one that is "
               "encroaching. An implementation that gives the ego full "
               "brake_min instead demands LESS distance than RSS requires.",
        "hides": "The difference is a constant offset that does not scale with "
                 "ego speed, so a test sweeping speeds sees a uniform bias and "
                 "reads it as a units or rounding issue.",
        "found_by": "differential testing against ad-rss-lib; 77 unit tests, "
                    "an adversarial scenario suite, and 1,439 s of real "
                    "driving replay all missed it",
        # Visible at v_ego = 0, where the ego's own terms vanish and only the
        # disputed term remains.
        "probes": [(0.0, b) for b in (0.0, 4.0, 12.0, 24.0, 36.0)],
    },
    {
        "id": "D-RECEDING-LAT",
        "title": "signed stop distance over-credits a receding object",
        "formula": Formula.LATERAL,
        "why": "For an object moving away laterally, RSS assumes it brakes to "
               "rest and subtracts that stopping distance. An implementation "
               "that credits the object with its full continued travel demands "
               "LESS distance.",
        "hides": "Only manifests when the pair is separating laterally, which "
                 "hand-written test cases rarely construct --- they reach for "
                 "the converging case because that is the dangerous one.",
        "found_by": "differential testing against ad-rss-lib",
        # Lateral grid steps by 0.5 m/s over [-4, 4].
        "probes": [(0.0, -2.0), (0.0, -4.0), (-1.0, -4.0), (1.5, -3.0),
                   (-2.5, -4.0), (2.0, -2.0)],
    },
    {
        "id": "D-STATIONARY",
        "title": "creep allowance omitted at zero speed",
        "formula": Formula.SAME_DIRECTION,
        "why": "Two stationary vehicles still require a gap: the rear one may "
               "accelerate for one response time before braking. An "
               "implementation returning zero has dropped the acceleration "
               "term.",
        "hides": "Reads as obviously correct --- two stopped cars, zero closing "
                 "speed, no danger --- and the omitted term is small enough to "
                 "look like rounding at low speeds.",
        "found_by": "structure of the formula; the RSS paper is explicit",
        # Longitudinal grid steps by 2.0; 0.5 and 1.0 are absent from it.
        "probes": [(0.0, 0.0), (2.0, 0.0), (0.0, 2.0), (2.0, 2.0)],
    },
    {
        "id": "D-LEAD-FASTER",
        "title": "negative distance not clamped when the lead is faster",
        "formula": Formula.SAME_DIRECTION,
        "why": "When the lead is much faster, the raw expression goes negative. "
               "RSS clamps at zero: you are never owed negative distance. An "
               "implementation returning the negative value will accept "
               "overlapping bounding boxes as safe.",
        "hides": "Requires a large speed differential with the lead ahead, "
                 "which is not a conflict anyone writes a test for.",
        "found_by": "structure of the formula",
        "probes": [(0.0, 30.0), (6.0, 40.0), (2.0, 36.0), (0.0, 40.0)],
    },
    {
        "id": "D-BMAX-INERT",
        "title": "max_brake_long has no effect where it should",
        "formula": Formula.SAME_DIRECTION,
        "why": "The lead's braking capability enters only as "
               "-v_lead^2/(2*b_max). Against a stopped lead the term vanishes, "
               "so an implementation that ignores b_max entirely still matches "
               "there. These probes pair a stopped lead with a fast one to "
               "make the parameter observable.",
        "hides": "A suite testing mostly stop-and-go traffic never exercises "
                 "the term at all.",
        "found_by": "calibration against urban logs, where 46% of conflicts "
                    "involved an essentially stationary agent",
        "probes": [(25.0, 0.0), (25.0, 25.0), (30.0, 0.0), (30.0, 30.0)],
    },
    {
        "id": "D-RESPONSE-SQ",
        "title": "the rho-squared term dropped or halved",
        "formula": Formula.SAME_DIRECTION,
        "why": "Distance covered while still accelerating is "
               "v*rho + 0.5*a*rho^2. Dropping the second term, or losing the "
               "factor of one half, is a common transcription error and always "
               "demands LESS distance.",
        "hides": "At short response times the term is small; a suite using "
                 "rho = 0.1 s will not notice a difference of 1.5 cm.",
        "found_by": "structure of the formula",
        # Long rho makes the quadratic term dominant and the error visible.
        "probes": [(0.0, 0.0), (10.0, 10.0), (20.0, 20.0), (30.0, 30.0)],
        "params_hint": "slow_rho",
    },
    {
        "id": "D-HEADON-DIVERGE",
        "title": "head-on requirement applied to separating pairs",
        "formula": Formula.OPPOSITE_DIRECTION,
        "why": "Implementations disagree about what to return when an "
               "opposite-direction pair is separating rather than closing. The "
               "reference computes the required distance regardless. An "
               "implementation that short-circuits and returns something else "
               "-- a raw gap, or zero -- diverges here, and which direction "
               "depends on which shortcut it took. Both directions are "
               "reported: a shortfall understates the requirement, while an "
               "excess floods the log with alarms for conflicts that cannot "
               "occur, burying the real ones.",
        "hides": "Sign conventions differ between implementations, so whether "
                 "a pair counts as 'separating' is easy to get wrong without "
                 "noticing, and the case is rarely written as a test because "
                 "it is not the dangerous one.",
        "found_by": "log replay, where a diverging-pair shortcut accounted for "
                    "roughly 30% of all violations; and differential testing, "
                    "where the same shortcut showed up as a shortfall",
        # The reference grid steps by 2.0 m/s, so probe points must land on
        # it. Odd values silently produce no vectors, which would drop this
        # class from the corpus without any error -- see test_all_classes_
        # represented.
        "probes": [(6.0, 0.0), (0.0, 6.0), (2.0, 0.0), (4.0, 2.0)],
    },
]


# ---------------------------------------------------------------------------

def build_from_reference(csv_path: Path, name: str = "aplomb-rss-v1") -> Corpus:
    """Build a corpus from a reference implementation's output.

    ``csv_path`` is the dump produced by running the reference; the columns are
    params, formula, v_ego, v_other, safe_distance. Expectations therefore come
    from an independent implementation, not from ours --- a conformance suite
    whose expectations came from the tool's own author would be circular.
    """
    grid: List[Vector] = []
    probes: List[Vector] = []

    # Index the reference by (params, formula, a, b) for probe lookup.
    ref: Dict = {}
    with Path(csv_path).open() as fh:
        for r in csv.DictReader(fh):
            key = (r["params"], r["formula"],
                   round(float(r["v_ego"]), 3), round(float(r["v_other"]), 3))
            ref[key] = float(r["safe_distance"])

    # -- swept grid ------------------------------------------------------
    for (pname, formula, a, b), expected in sorted(ref.items()):
        if pname not in PARAM_SETS:
            continue
        grid.append(Vector(
            vector_id=f"G-{pname}-{formula}-{a:g}-{b:g}",
            formula=Formula(formula), params_name=pname,
            params=PARAM_SETS[pname], a=a, b=b, expected=expected,
            provenance="ad-rss-lib 4.x (Intel), swept grid"))

    # -- targeted probes -------------------------------------------------
    for cls in DIVERGENCE_CLASSES:
        pnames = ([cls["params_hint"]] if cls.get("params_hint")
                  else list(PARAM_SETS))
        for pname in pnames:
            for a, b in cls["probes"]:
                key = (pname, cls["formula"].value, round(a, 3), round(b, 3))
                if key not in ref:
                    continue   # reference has no value here; do not invent one
                probes.append(Vector(
                    vector_id=f"P-{cls['id']}-{pname}-{a:g}-{b:g}",
                    formula=cls["formula"], params_name=pname,
                    params=PARAM_SETS[pname], a=a, b=b, expected=ref[key],
                    provenance="ad-rss-lib 4.x (Intel), targeted probe",
                    rationale=cls["id"]))

    return Corpus(
        name=name, schema_version=SCHEMA_VERSION,
        vectors=probes + grid,      # probes first: they fail fastest
        notes=("Expectations from Intel's ad-rss-lib, an independent "
               "implementation. Probe vectors carry a rationale naming the "
               "divergence class they detect."))


def class_by_id(cid: str) -> Dict:
    for c in DIVERGENCE_CLASSES:
        if c["id"] == cid:
            return c
    return {}
