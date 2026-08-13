"""How an implementation under test is connected to the suite.

Three adapter kinds, in increasing order of what they demand from the customer:

  InProcessAdapter  a Python callable. Fastest, requires the implementation
                    to be importable Python.
  SubprocessAdapter any executable that reads JSON on stdin and writes JSON on
                    stdout. Language-agnostic. **This is the one that matters
                    commercially**: it works for C++, Rust, MATLAB or anything
                    else, and the customer never sends us source.
  ReplayAdapter     a CSV or JSON file of pre-computed answers. For air-gapped
                    environments where nothing may execute on an outside
                    machine at all.

The third exists because of a specific commercial reality: an AV programme's
safety monitor is core IP, and "install our tool next to it" can take months of
security review. "Run this loop yourself and email us a CSV" can happen the same
afternoon. A conformance suite that cannot be run without source access is a
research artifact, not a product.
"""

from __future__ import annotations

import csv
import json
import subprocess
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from .vectors import Formula, Params, Vector


class Adapter(ABC):
    """Answers the question a vector asks."""

    name: str = "unnamed"

    @abstractmethod
    def evaluate(self, vector: Vector) -> Optional[float]:
        """Return the safe distance in metres, or None if not computable.

        Returning None is a legitimate answer, not a failure of the adapter:
        some implementations refuse inputs outside their validated range. The
        report distinguishes "refused" from "wrong".
        """

    def batch(self, vectors: Sequence[Vector]) -> List[Optional[float]]:
        """Override when per-call overhead dominates. Default is a loop."""
        return [self.evaluate(v) for v in vectors]

    def close(self) -> None:
        pass


class InProcessAdapter(Adapter):
    """Wraps three Python callables.

    Each takes (a, b, params_dict) and returns metres. The params dict uses the
    RSS paper's names, so the customer's own naming stays inside their shim.
    """

    def __init__(self, name: str,
                 same_direction: Callable,
                 opposite_direction: Optional[Callable] = None,
                 lateral: Optional[Callable] = None):
        self.name = name
        self._fns = {
            Formula.SAME_DIRECTION: same_direction,
            Formula.OPPOSITE_DIRECTION: opposite_direction,
            Formula.LATERAL: lateral,
        }

    def evaluate(self, vector: Vector) -> Optional[float]:
        fn = self._fns.get(vector.formula)
        if fn is None:
            return None
        try:
            return float(fn(vector.a, vector.b, vector.params.to_dict()))
        except Exception:
            # An exception is a refusal, not a crash of the suite. The report
            # records it; one badly-behaved input must not end the run.
            return None


class SubprocessAdapter(Adapter):
    """Any executable speaking JSON lines.

    Protocol, deliberately minimal so a shim is an hour's work in any language:

      stdin   {"vector_id": "...", "formula": "same_direction",
               "a": 25.0, "b": 10.0, "params": {...}}
      stdout  {"vector_id": "...", "value": 47.3}
              {"vector_id": "...", "error": "outside validated range"}

    One JSON object per line, in and out. Order need not be preserved --- results
    are matched by vector_id --- because a customer may parallelise internally
    and a protocol that silently depends on ordering would produce wrong
    attributions rather than errors.
    """

    def __init__(self, name: str, command: Sequence[str], timeout: int = 300):
        self.name = name
        self.command = list(command)
        self.timeout = timeout

    def evaluate(self, vector: Vector) -> Optional[float]:
        return self.batch([vector])[0]

    def batch(self, vectors: Sequence[Vector]) -> List[Optional[float]]:
        payload = "\n".join(json.dumps({
            "vector_id": v.vector_id,
            "formula": v.formula.value,
            "a": v.a, "b": v.b,
            "params": v.params.to_dict(),
        }) for v in vectors)

        try:
            proc = subprocess.run(self.command, input=payload,
                                  capture_output=True, text=True,
                                  timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return [None] * len(vectors)
        except FileNotFoundError:
            raise RuntimeError(f"adapter command not found: {self.command[0]}")

        got: Dict[str, Optional[float]] = {}
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue   # tolerate log noise on stdout
            vid = d.get("vector_id")
            if vid is None:
                continue
            got[vid] = None if "error" in d else _as_float(d.get("value"))

        return [got.get(v.vector_id) for v in vectors]


class ReplayAdapter(Adapter):
    """Reads pre-computed answers from CSV or JSON.

    For air-gapped programmes: the customer runs a loop we never see, over
    vectors we publish, and returns a file. Two columns: vector_id, value.
    """

    def __init__(self, name: str, path: Path):
        self.name = name
        self._values: Dict[str, Optional[float]] = {}
        p = Path(path)
        if p.suffix.lower() == ".json":
            d = json.loads(p.read_text())
            rows = d["results"] if isinstance(d, dict) else d
            for r in rows:
                self._values[r["vector_id"]] = (
                    None if r.get("error") else _as_float(r.get("value")))
        else:
            with p.open() as fh:
                for r in csv.DictReader(fh):
                    self._values[r["vector_id"]] = _as_float(r.get("value"))

    def evaluate(self, vector: Vector) -> Optional[float]:
        return self._values.get(vector.vector_id)

    def coverage(self, vectors: Sequence[Vector]) -> float:
        """Fraction of vectors the file actually answers.

        Reported prominently: a submission answering 12% of vectors and passing
        all of them is not a pass, and a report that showed only the pass rate
        would say it was.
        """
        if not vectors:
            return 0.0
        return sum(1 for v in vectors if v.vector_id in self._values) / len(vectors)


def _as_float(x) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    # NaN and infinities are refusals, not distances. Passing them through
    # would make every comparison against them silently false.
    if f != f or f in (float("inf"), float("-inf")):
        return None
    return f
