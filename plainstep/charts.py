"""Human-readable timing windows and concrete, replayable review traces."""

import json
import math
from html import escape
from itertools import product

import z3

from .ir import BOOL
from .runtime import Machine, environment, evaluate
from .symbolic import read, unroll


def timing_window(claim):
    """Show one trigger's inclusive response window without inventing a trace."""
    bound = claim.within
    if bound is None:
        return ""
    # A long bound should neither allocate one element per step nor conceal
    # either endpoint. Mark the compressed middle as an interval.
    ticks = ["t"]
    if bound <= 5:
        ticks.extend(f"t + {i}" for i in range(1, bound))
    else:
        ticks.append(f"{bound - 1:,} intervening steps")
    ticks.append(f"t + {bound}")
    cells = "".join(f"<span>{label}</span>" for label in ticks)
    return (
        '<figure class="window"><figcaption>At least one response in the highlighted '
        "window, including both ends</figcaption>"
        '<div class="window-ends"><b>Trigger</b><b>Deadline</b></div>'
        f'<div class="window-steps">{cells}</div></figure>'
    )


def _example(model, seed):
    """Hold a legal input for illustration. Keep simulation distinct from solver evidence."""
    if seed is None:
        initial = unroll(model, 0, reset=True)
        solver = z3.Solver()
        solver.set(timeout=1000)
        solver.add(*initial.constraints)
        if solver.check() != z3.sat:
            return []
        solution = solver.model()
        seed = {s.name: read(solution, initial.inputs[s.name], s.type) for s in model.inputs}
    machine = Machine(model)
    return [machine.step(seed) for _ in range(6)]


def _status(claim, frame, previous):
    """The concrete monitor retains the oldest pending deadline after this step."""
    key = claim.label
    if key in frame.failures:
        return "Failed"
    if claim.kind == "cover":
        return "Hit" if key in frame.hits else "—"
    if key in frame.pending:
        return f"Due {frame.step + frame.pending[key]}"
    if claim.trigger and key not in frame.hits and key not in previous:
        return "—"
    return "Met"


def _scenario(model, title, frames, description, focus, previous=None):
    rows = []
    for role, group, field in (
        ("Input", model.inputs, "inputs"),
        ("State before", model.states, "state"),
        ("Output", model.outputs, "outputs"),
        ("State after", model.states, "next"),
    ):
        for signal in group:
            name = model.phrases.get(signal.name, signal.name)
            values = [getattr(f, field)[signal.name] for f in frames]
            # Browsers cannot parse all 256-bit words as exact JSON numbers.
            if signal.type != BOOL:
                values = [model.phrases.get(v, v) if isinstance(v, str) else str(v) for v in values]
            rows.append(dict(role=role, label=name, values=values, kind="signal"))
    for claim in model.claims:
        if claim.kind == "assume":
            continue
        statuses = [
            _status(claim, f, frames[i - 1].pending if i else previous or {})
            for i, f in enumerate(frames)
        ]
        rows.append(
            dict(
                role=f"{claim.kind.title()} · line {claim.at.line}",
                label=claim.label,
                values=statuses,
                kind="claim",
            )
        )
    return dict(
        title=title,
        description=description,
        focus=focus,
        rows=rows,
        trace="".join(json.dumps(f.to_dict(), ensure_ascii=False) + "\n" for f in frames),
        pending=[
            [f"{key} Due at step {f.step + distance}." for key, distance in f.pending.items()]
            for f in frames
        ],
    )


def scenarios(model, result, replayed=None):
    """Create charts from the same Frame objects used in proofs and trace replay."""
    cases = []
    if replayed:
        cases.append(
            _scenario(
                model,
                "Supplied trace",
                replayed,
                "Replayed from reset. Plainstep checked any supplied observations against the model.",
                next((f.step for f in replayed if f.failures), 0),
            )
        )
    if result.counterexample:
        frames = result.counterexample
        cases.append(
            _scenario(
                model,
                "Counterexample",
                frames,
                "The solver found a failure. Plainstep reproduced it from reset.",
                frames[-1].step,
            )
        )
    seen = set()
    witnesses = sorted(result.witnesses.items(), key=lambda item: (-len(item[1]), item[0]))
    for label, frames in witnesses:
        key = tuple(tuple(f.inputs.values()) for f in frames)
        if key in seen:
            continue
        seen.add(key)
        cases.append(
            _scenario(
                model,
                f"Witness · {label}",
                frames,
                "This solver trace ends when the scenario or trigger occurs. A response may still be due.",
                frames[-1].step,
            )
        )
    if result.status != "inconsistent":
        seed = witnesses[0][1][0].inputs if witnesses else None
        example = _example(model, seed)
        if example:
            simulation = _scenario(
                model,
                "Simulation · six steps with fixed inputs",
                example,
                "Plainstep held one legal input combination for six steps from reset. "
                "This example illustrates one execution. The proof covers its stated scope separately.",
                0,
            )
            cases.insert(1 if replayed or result.counterexample else 0, simulation)
    return cases


def _editor(model, cases):
    """Precompute a small exhaustive table using the real interpreter.

    Include every reachable monitor history. Omit the editor entirely when
    it cannot fit, leaving normal proofs and trace viewing unaffected.
    """
    if not model.inputs or math.prod(s.type.size for s in model.inputs) > 16:
        return None
    if len(cases[0]["rows"]) > 64:
        return None
    legal, options = [], []
    for values in product(*(range(s.type.size) for s in model.inputs)):
        sample = {s.name: s.type.decode(i) for s, i in zip(model.inputs, values, strict=True)}
        env = environment(model, model.initial(), sample)
        if all(evaluate(c.test, env) for c in model.assumptions):
            legal.append(sample)
            options.append(
                " · ".join(
                    f"{model.phrases.get(key, key)} = {str(value).lower()}"
                    for key, value in sample.items()
                )
            )
    if len(legal) < 2:
        return None
    machines = [Machine(model)]
    positions = {machines[0].position(): 0}
    transitions = []
    for machine in machines:
        if len(machines) * len(legal) > 256:
            return None
        cells = []
        for sample in legal:
            successor = machine.fork()
            frame = successor.step(sample)
            position = successor.position()
            if position not in positions:
                positions[position] = len(machines)
                machines.append(successor)
            record = frame.to_dict()
            del record["step"]  # The same transition may occur at any cycle.
            frame.step = 0
            rows = _scenario(model, "", [frame], "", 0, machine.pending)["rows"]
            cells.append(
                dict(
                    next=positions[position],
                    values=[row["values"][0] for row in rows],
                    pending=frame.pending,
                    record=json.dumps(record, ensure_ascii=False),
                )
            )
        transitions.append(cells)
    for case in cases:
        case["choices"] = [
            legal.index(json.loads(line)["inputs"]) for line in case["trace"].split("\n") if line
        ]
    return dict(options=options, transitions=transitions)


def chart(model, result, replayed=None):
    traces = scenarios(model, result, replayed)
    if not traces:
        return ""
    editor = _editor(model, traces)
    data = escape(json.dumps(traces, ensure_ascii=False, separators=(",", ":")), quote=True)
    controls = escape(json.dumps(editor, ensure_ascii=False, separators=(",", ":")), quote=True)
    return f"""
<section id="timing" data-traces="{data}" data-editor="{controls}" hidden>
  <h2>How does the behavior unfold?</h2>
  <label for="scenario">Choose a trace</label>
  <select id="scenario"></select>
  <p id="description" class="muted"></p>
  <details id="experiment" hidden>
    <summary>Try different inputs</summary>
    <label for="inputs">Inputs at the selected step</label>
    <select id="inputs"></select>
    <div class="row">
      <button id="extend">Repeat last step’s inputs</button>
      <button id="restore">Restore original trace</button>
    </div>
  </details>
  <div class="chart-tools">
    <button id="back" aria-label="Previous step">‹</button>
    <label for="step">Step <output id="current"></output></label>
    <input type="range" id="step" min="0" value="0">
    <button id="forward" aria-label="Next step">›</button>
    <button id="download">Save trace</button>
  </div>
  <div class="scroll" tabindex="0" aria-label="Timing chart">
    <table id="waves"><caption>Signal values and requirement status by step</caption></table>
  </div>
  <p class="muted help">Select a column to inspect a step. A high line means true.
    “Due 3” means a response is pending through step 3. A dash marks an inactive check or an unmet scenario.</p>
  <div class="card" id="inspection" aria-live="polite"></div>
</section>"""
