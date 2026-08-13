"""Test vectors and the severity model.

A conformance suite has one hard constraint: it must test implementations it
knows nothing about. It cannot import your code, inspect your types, or assume
your language. So every vector is pure data --- inputs and an expected output ---
and the only thing an implementation must provide is a way to answer the
question the vector asks.

That constraint is what makes this sellable. A customer runs it against their
own monitor without handing over source, logs, or anything that would trigger a
security review.

Direction matters more than magnitude
-------------------------------------
A conformance failure is not a scalar. An implementation that demands MORE
distance than the reference is conservative: it will be annoying, it will hurt
mobility, and it will not kill anyone. An implementation that demands LESS is
unsafe, and the same numeric error is a completely different finding.

Every result is therefore classified by direction, and the report leads with
unsafe divergences. Both of the defects this suite was built from --- found in
our own RSS implementation by differential testing against Intel's ad-rss-lib
--- were in the unsafe direction, and neither was caught by 77 unit tests, an
adversarial scenario suite, or replay against 1,439 s of real driving.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional, Sequence


SCHEMA_VERSION = "1.0"


class Formula(str, Enum):
    """The quantities an RSS implementation must be able to compute.

    Deliberately closed. A conformance suite that accepts arbitrary queries
    cannot state what conformance means.
    """
    SAME_DIRECTION = "same_direction"
    OPPOSITE_DIRECTION = "opposite_direction"
    LATERAL = "lateral"


class Direction(str, Enum):
    MATCH = "match"
    CONSERVATIVE = "conservative"   # demands MORE than the reference
    UNSAFE = "unsafe"               # demands LESS than the reference
    ERROR = "error"                 # implementation refused or crashed


class Severity(str, Enum):
    """Severity is assigned from direction and magnitude together.

    The thresholds are deliberately asymmetric. A 5 cm shortfall is reported;
    a 5 cm excess is not. That asymmetry is the safety argument of this tool,
    and softening it to make a report look cleaner would defeat the purpose.
    """
    PASS = "pass"
    INFO = "info"         # conservative, any magnitude
    WARNING = "warning"   # unsafe, below the action threshold
    CRITICAL = "critical" # unsafe, at or above the action threshold


#: Metres of shortfall at which an unsafe divergence becomes CRITICAL.
#: 0.10 m is roughly the localisation error a production stack budgets for, so a
#: systematic shortfall above it is not absorbable by existing margins.
CRITICAL_SHORTFALL_M = 0.10

#: Metres of divergence below which a result counts as a match. Chosen to sit
#: well above double-precision noise and well below any physically meaningful
#: distance.
MATCH_TOLERANCE_M = 1e-6


@dataclass(frozen=True)
class Params:
    """RSS parameters. Named exactly as in the RSS paper, not as in our code.

    An implementation under test uses its own names; the adapter's job is to
    map. Using our internal names here would leak our design into the contract.
    """
    response_time: float          # rho [s]
    max_accel_long: float         # alpha_lon,accel,max [m/s^2]
    min_brake_long: float         # alpha_lon,brake,min [m/s^2]
    max_brake_long: float         # alpha_lon,brake,max [m/s^2]
    min_brake_long_correct: float # alpha_lon,brake,min,correct [m/s^2]
    max_accel_lat: float          # alpha_lat,accel,max [m/s^2]
    min_brake_lat: float          # alpha_lat,brake,min [m/s^2]
    lateral_fluctuation: float    # mu [m]

    def to_dict(self) -> Dict[str, float]:
        return asdict(self)


@dataclass(frozen=True)
class Vector:
    """One question, with the reference answer.

    ``expected`` comes from a reference implementation, not from our own code.
    The provenance field records which, because a conformance suite whose
    expectations came from the tool's author is circular.
    """
    vector_id: str
    formula: Formula
    params_name: str
    params: Params
    #: For longitudinal: (v_rear, v_front) or (v_ego, v_oncoming).
    #: For lateral: (v_left, v_right), positive LEFTWARD.
    a: float
    b: float
    expected: float
    provenance: str
    #: Why this vector exists. Present only for vectors probing a known
    #: divergence class; the swept grid leaves it empty.
    rationale: str = ""

    def to_dict(self) -> Dict:
        d = asdict(self)
        d["formula"] = self.formula.value
        return d

    @staticmethod
    def from_dict(d: Dict) -> "Vector":
        return Vector(
            vector_id=d["vector_id"],
            formula=Formula(d["formula"]),
            params_name=d["params_name"],
            params=Params(**d["params"]),
            a=d["a"], b=d["b"], expected=d["expected"],
            provenance=d["provenance"], rationale=d.get("rationale", ""))


@dataclass
class Result:
    vector: Vector
    actual: Optional[float]
    direction: Direction
    severity: Severity
    delta: float                 # actual - expected; negative = demands less
    error: str = ""

    @property
    def passed(self) -> bool:
        return self.severity is Severity.PASS


def classify(vector: Vector, actual: Optional[float],
             error: str = "") -> Result:
    """Assign direction and severity to one comparison.

    Kept as a free function, and tested directly, because it encodes the
    tool's entire value judgement: that demanding too little is a different
    kind of wrong from demanding too much.
    """
    if actual is None:
        return Result(vector, None, Direction.ERROR, Severity.CRITICAL,
                      float("nan"), error or "no value returned")

    delta = actual - vector.expected

    if abs(delta) <= MATCH_TOLERANCE_M:
        return Result(vector, actual, Direction.MATCH, Severity.PASS, delta)

    if delta > 0:
        # Demands more distance than the reference. Costly, not dangerous.
        return Result(vector, actual, Direction.CONSERVATIVE, Severity.INFO, delta)

    sev = (Severity.CRITICAL if abs(delta) >= CRITICAL_SHORTFALL_M
           else Severity.WARNING)
    return Result(vector, actual, Direction.UNSAFE, sev, delta)


# ---------------------------------------------------------------------------
# Corpus I/O
# ---------------------------------------------------------------------------

@dataclass
class Corpus:
    name: str
    schema_version: str
    vectors: List[Vector] = field(default_factory=list)
    notes: str = ""

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({
            "name": self.name,
            "schema_version": self.schema_version,
            "notes": self.notes,
            "vectors": [v.to_dict() for v in self.vectors],
        }, indent=1))

    @staticmethod
    def load(path: Path) -> "Corpus":
        d = json.loads(Path(path).read_text())
        if d.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(
                f"corpus schema {d.get('schema_version')} != {SCHEMA_VERSION}; "
                f"refusing to run rather than compare against a format we may "
                f"be misreading")
        return Corpus(name=d["name"], schema_version=d["schema_version"],
                      notes=d.get("notes", ""),
                      vectors=[Vector.from_dict(v) for v in d["vectors"]])

    def by_formula(self, f: Formula) -> List[Vector]:
        return [v for v in self.vectors if v.formula is f]
