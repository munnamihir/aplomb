# Aplomb

### Does your safety monitor compute the distances it says it does?

*From the French* à plomb — *"to the plumb line." A plumb line is the oldest
reference instrument there is: you hold it against your work and it tells you,
without argument, how far out of true you are.*

---

## The problem this solves

If your stack implements Responsibility-Sensitive Safety, somewhere in it is a
function that answers: *how far behind that vehicle must we be?*

You have tests for it. They pass.

That is not evidence that the function is right, and here is the specific
reason: **tests exercise code against inputs their author invented, from that
author's own model of the problem.** If the defect *is* a misunderstanding of
the model, a test written from the same misunderstanding cannot catch it.

We have measured this rather than asserted it. Against ten real defects in an
RSS monitor:

| validation method | defects detected |
|---|---|
| unit and property tests (77 tests) | **0 of 10** |
| closed-loop scenario simulation | 1 of 10 |
| replay against real driving logs | 5 of 10 |

Two further defects were found only by comparing against an independent
implementation. Both were in the **unsafe direction** — the monitor demanded
*less* distance than RSS requires. One of them, injected into Intel's
`ad-rss-lib`, passes **all 1,541 of that library's own tests**.

That is the gap this tool closes.

---

## What it does

7,180 test vectors. Each is a question with a reference answer, and every
expectation comes from Intel's `ad-rss-lib` — an implementation neither you nor
we wrote.

You supply a way to answer the question. The suite reports where your
implementation diverges, in which direction, and — for known divergence classes
— *why ordinary testing misses it*.

```
  VERDICT: FAIL

  pass             3383
  conservative      483   demands more than the reference
  unsafe (warn)     170   demands less, below 0.10 m
  unsafe (crit)    3144   demands less, at or above 0.10 m

  [D-CORRECT-LANE]  brake_min_correct applied to the wrong vehicle
      30 of 30 probes diverge   worst -1.7298 m   UNSAFE
```

### Direction, not magnitude

A conformance failure is not a scalar.

**Demanding more** than the reference is conservative. It costs mobility, it
generates false alarms, and it will not kill anyone.

**Demanding less** means the safe distance you compute is smaller than the model
requires — the margin you believe you have is not there.

The same numeric error is a completely different finding depending on its sign,
so severity is assigned asymmetrically: a 5 cm shortfall is reported, a 5 cm
excess is not. That asymmetry is the tool's safety argument.

---

## Running it

Three ways to connect an implementation, in increasing order of what they ask of
you.

### 1. Python, in-process

Write three functions:

```python
def same_direction(v_rear, v_front, params):     return ...
def opposite_direction(v_ego, v_oncoming, params): return ...
def lateral(v_left, v_right, params):            return ...
```

`params` is a dict using the RSS paper's names, so your own naming stays inside
your shim. Then:

```bash
aplomb run --corpus vectors/aplomb-rss-v1.json --adapter my_shim.py
```

### 2. Any language, via subprocess

The suite writes JSON lines on stdin and reads JSON lines on stdout:

```
in   {"vector_id":"...", "formula":"same_direction", "a":25.0, "b":10.0,
      "params":{...}}
out  {"vector_id":"...", "value":47.3}
     {"vector_id":"...", "error":"outside validated range"}
```

```bash
aplomb run --corpus vectors/aplomb-rss-v1.json --exec ./my_rss_shim
```

Results are matched by `vector_id`, not by order, so you may parallelise
internally. A protocol that silently depended on ordering would produce wrong
attributions rather than errors.

### 3. Air-gapped

Nothing of ours runs on your machine:

```bash
aplomb export --corpus vectors/aplomb-rss-v1.json --out questions.jsonl
# compute answers yourself, return vector_id,value
aplomb run --corpus vectors/aplomb-rss-v1.json --replay answers.csv
```

This path exists for a specific commercial reality: a safety monitor is core IP,
and "install our tool next to it" can take months of security review. "Run this
loop yourself and send back a CSV" can happen the same afternoon.

Partial submissions are reported as **INCOMPLETE**, not as a pass on the subset
answered. Answering fewer vectors cannot improve your verdict.

---

## Showing it to someone

```bash
./demo.sh            # paced for a live audience, waits between acts
./demo.sh --fast     # no pauses, for recording or a self-check
```

Five minutes, three acts. The order is deliberate: a clean PASS on a formula
known to be correct, then a FAIL on the same implementation, then six defects
injected by hand — three of which are correctly *not* failures.

The third act is the one that matters. Anyone can build a tool that reports
problems; the hard part is a tool whose silence means something.

## Testing Aplomb itself

Before trusting a tool that grades your safety monitor, grade the tool.

### 1. Its own test suite

```bash
python3 -m unittest tests.test_conformance      # 37 tests
```

### 2. Watch it discriminate on a real implementation

`av-guard` is an RSS implementation whose `same_direction` formula matches the
reference to 5.7e-14 while two other formulas carry known defects. Aplomb should
say exactly that:

```bash
# the known-correct formula
python3 -m aplomb.cli run --corpus vectors/aplomb-rss-v1.json \
    --adapter adapters/avguard_adapter.py --formula same_direction
#   VERDICT: PASS        2,710 vectors, zero divergences

# everything
python3 -m aplomb.cli run --corpus vectors/aplomb-rss-v1.json \
    --adapter adapters/avguard_adapter.py
#   VERDICT: FAIL        D-CORRECT-LANE at 30/30 probes
```

Passing one formula and failing another, on the same implementation, is the
point. A tool that only ever complains is not measuring anything.

### 3. Break something yourself

`examples/demo_impl.py` implements the same-direction formula from the RSS
paper and lets you inject one specific error at a time:

```bash
for d in none no_creep half_rho_sq no_clamp ignore_bmax conservative; do
  APLOMB_DEFECT=$d python3 -m aplomb.cli run \
      --corpus vectors/aplomb-rss-v1.json \
      --adapter examples/demo_impl.py --formula same_direction --show 0
done
```

| injected defect | verdict | why |
|---|---|---|
| `none` | **PASS** | the control; if this fails, every FAIL is noise |
| `no_creep` | FAIL | drops `0.5·a·ρ²` — demands less |
| `no_clamp` | FAIL | returns negative distances |
| `half_rho_sq` | PASS (conservative) | lost factor of ½ — demands **more** |
| `ignore_bmax` | PASS (conservative) | ignores the lead's braking — demands **more** |
| `conservative` | PASS (conservative) | uniform 0.5 m pad |

The last three are the interesting ones. All three are genuine implementation
errors, and none is dangerous: each makes the monitor demand *more* distance
than required. A tool that simply asked "does it match?" would report them as
failures and train you to ignore its verdict.

## The divergence classes

The swept grid is commodity — any competent team could generate it in a day.
The value is in the **targeted probes**: vectors placed where implementations
are known to diverge, each carrying a rationale.

| id | title | direction |
|---|---|---|
| `D-CORRECT-LANE` | `brake_min_correct` applied to the wrong vehicle | unsafe |
| `D-RECEDING-LAT` | signed stop distance over-credits a receding object | unsafe |
| `D-STATIONARY` | creep allowance omitted at zero speed | unsafe |
| `D-LEAD-FASTER` | negative distance not clamped when the lead is faster | unsafe |
| `D-BMAX-INERT` | `max_brake_long` has no effect where it should | either |
| `D-RESPONSE-SQ` | the ρ² term dropped or halved | unsafe |
| `D-HEADON-DIVERGE` | separating pairs handled inconsistently | either |

Each class documents four things: what the divergence is, why it matters, **why
ordinary testing misses it**, and how it was found. That last field is the
provenance of the finding, and it is what distinguishes this from a list of
numbers that happen to differ.

### Worked example: `D-CORRECT-LANE`

RSS assigns the correct-lane vehicle the weaker `brake_min_correct`, on the
principle that a vehicle with right of way should not be assumed to brake as
hard as one that is encroaching. An implementation that gives the ego full
`brake_min` instead demands **less** distance than RSS requires.

**Why testing misses it:** the difference is a constant offset that does not
scale with ego speed. A test sweeping speeds sees a uniform bias and reads it as
a units or rounding issue.

**How it was found:** differential testing against `ad-rss-lib`. Seventy-seven
unit tests, an adversarial scenario suite, and replay against 1,439 seconds of
real driving all missed it.

**Where the probes sit:** at `v_ego = 0`, where the ego's own terms vanish and
only the disputed term remains.

---

## What the verdict means

| verdict | meaning |
|---|---|
| `PASS` | matches the reference within 1e-6 m everywhere |
| `PASS (conservative)` | never demands less; sometimes demands more |
| `CONDITIONAL` | demands less somewhere, all shortfalls under 0.10 m |
| `FAIL` | demands less by 0.10 m or more somewhere |
| `INCOMPLETE` | under 95% of vectors answered |

The 0.10 m threshold is roughly the localisation error a production stack
budgets for, so a systematic shortfall above it is not absorbable by existing
margins.

Exit codes: `0` pass, `1` unsafe divergence, `2` incomplete. Usable in CI.

**Pass rate is deliberately not the headline.** An implementation can pass 99%
of vectors and still carry a systematic unsafe shortfall in one formula. Ours
did: 3,293 of 7,026 matched, and two independent defects hid in the difference.

---

## Is the tool itself trustworthy?

A conformance tool that reports FAIL for everything is worthless. One that
reports PASS for everything is worse.

Twenty-six tests pin both ends:

- **A correct implementation passes.** An oracle returning the reference value
  must produce `PASS`, or `FAIL` carries no information.
- **A conservative implementation does not fail.** Adding a metre everywhere is
  wasteful, not dangerous.
- **One unsafe vector fails the whole run.** A systematic shortfall must not be
  diluted by 7,000 passes.
- **Refusing vectors cannot improve the verdict.** A tool that can be gamed by
  answering less is not a conformance tool.
- **Known defects are rediscovered.** The suite is run against an
  implementation with two documented defects and must attribute both to the
  right class.
- **A known-correct formula must not be flagged.** The same implementation's
  same-direction formula agrees with the reference to 5.7e-14; flagging it
  would be a false positive in the suite itself.

Expectations come from `ad-rss-lib`, not from us. A conformance suite whose
expectations came from its own author would be circular, and a test asserts
that every vector names an external source.

---

## Limitations, stated plainly

**It tests closed-form distances, not whole-situation verdicts.** Responsibility
assignment, proper-response logic, and the conjunction rule are out of scope.
Those need access to your monitor's control flow; this needs only three numbers.

**Conformance to `ad-rss-lib` is not conformance to RSS.** The reference is an
implementation, not the paper. Where it and the paper disagree, this tool
follows the implementation, and that is a real limitation rather than a
technicality.

**Passing does not mean your monitor is safe.** It means your distance
calculations match a widely-deployed reference. The parameters you feed them,
the data you feed them, and everything above them remain yours to validate.

**The 0.10 m threshold is a judgement call.** It is configurable, and a
programme with tighter localisation should tighten it.

---

## Origin

Aplomb was extracted from a study of validation methods for AV safety
monitors, in which ten real defects were reintroduced into an RSS
implementation and presented to four validation methods. The unit test suite
detected none of them.

The two defects that motivated this tool were found only by differential
testing against an independent implementation — the one input in that study
that its author neither wrote nor curated.
