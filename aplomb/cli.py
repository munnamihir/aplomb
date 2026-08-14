"""Command-line entry point.

    aplomb run --adapter module.py --corpus vectors/rss-v1.json
    aplomb run --exec ./my_shim --corpus vectors/rss-v1.json
    aplomb run --replay answers.csv --corpus vectors/rss-v1.json
    aplomb export --corpus vectors/rss-v1.json --out vectors.jsonl

``export`` exists for the air-gapped case: it writes the questions, the
customer computes answers on their own machine with nothing of ours running,
and ``--replay`` reads the file back. That path is why this is sellable into
programmes where installing an outside tool next to a safety monitor would take
months of review.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

from .adapters import InProcessAdapter, ReplayAdapter, SubprocessAdapter
from .report import render, run
from .vectors import Corpus, Formula


def _load_module(path: Path):
    spec = importlib.util.spec_from_file_location("adapter_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="aplomb")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run a corpus against an implementation")
    r.add_argument("--corpus", required=True)
    g = r.add_mutually_exclusive_group(required=True)
    g.add_argument("--adapter", help="Python module exposing the three functions")
    g.add_argument("--exec", dest="execmd", help="executable speaking JSON lines")
    g.add_argument("--replay", help="CSV or JSON of pre-computed answers")
    r.add_argument("--name", default=None)
    r.add_argument("--json", dest="json_out", default=None)
    r.add_argument("--show", type=int, default=6)
    r.add_argument("--formula", action="append", default=None,
                   choices=[f.value for f in Formula],
                   help="restrict to one or more formulas; repeatable. Useful "
                        "when an implementation covers only part of RSS, or to "
                        "isolate a single divergence.")

    e = sub.add_parser("export", help="write vectors for offline evaluation")
    e.add_argument("--corpus", required=True)
    e.add_argument("--out", required=True)

    a = ap.parse_args(argv)
    corpus = Corpus.load(Path(a.corpus))

    if a.cmd == "export":
        with open(a.out, "w") as fh:
            for v in corpus.vectors:
                fh.write(json.dumps({
                    "vector_id": v.vector_id, "formula": v.formula.value,
                    "a": v.a, "b": v.b, "params": v.params.to_dict()}) + "\n")
        print(f"wrote {len(corpus.vectors)} vectors to {a.out}")
        print("Compute a value for each and return: vector_id,value")
        return 0

    if a.adapter:
        m = _load_module(Path(a.adapter))
        ad = InProcessAdapter(a.name or Path(a.adapter).stem,
                              m.same_direction,
                              getattr(m, "opposite_direction", None),
                              getattr(m, "lateral", None))
    elif a.execmd:
        ad = SubprocessAdapter(a.name or a.execmd, a.execmd.split())
    else:
        ad = ReplayAdapter(a.name or Path(a.replay).stem, Path(a.replay))

    formulas = ([Formula(f) for f in a.formula] if a.formula else None)
    rep = run(corpus, ad, formulas)
    print(render(rep, show=a.show))
    if a.json_out:
        Path(a.json_out).write_text(rep.to_json())
        print(f"machine-readable report: {a.json_out}")

    # Exit codes are for CI: 0 pass, 1 unsafe divergence, 2 incomplete.
    return {"PASS": 0, "PASS (conservative)": 0,
            "CONDITIONAL": 1, "FAIL": 1, "INCOMPLETE": 2}[rep.verdict]


if __name__ == "__main__":
    raise SystemExit(main())
