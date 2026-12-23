"""Build a portable review packet from the source and proof evidence."""

import json
import re
from hashlib import sha256
from html import escape
from importlib.resources import files

from .reading import Reading


def _value(x):
    if type(x) is bool:
        return "true" if x else "false"
    return str(x)


def _bindings(values):
    if not values:
        return "—"
    return "".join(
        f"<div>{escape(k)} = <b>{escape(_value(v))}</b></div>" for k, v in values.items()
    )


def _trace(frames):
    rows = []
    for f in frames:
        notes = [f"Fails • {label}" for label in f.failures]
        notes += [f"Due in {n} • {label}" for label, n in f.pending.items()]
        notes += [f"Hit • {label}" for label in f.hits]
        values = "".join(f"<td>{_bindings(v)}</td>" for v in (f.state, f.inputs, f.outputs, f.next))
        note = "<br>".join(escape(line) for line in notes)
        rows.append(f'<tr><th scope="row">{f.step}</th>{values}<td class="notes">{note}</td></tr>')
    return (
        '<div class="scroll" tabindex="0"><table><thead><tr><th>Step</th><th>State</th>'
        "<th>Inputs</th><th>Outputs</th><th>Next state</th><th>Events</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _claim_source(source, at):
    # Get exactly the sentence, including multi-line conditions and punctuation inside labels.
    from .syntax import lex

    lines = source.split("\n")
    start = sum(len(line) + 1 for line in lines[: at.line - 1]) + at.column - 1
    tail = source[start:]
    for token in lex(tail):
        if token.text == ".":
            end = (
                sum(len(line) + 1 for line in tail.split("\n")[: token.at.line - 1])
                + token.at.column
            )
            return tail[:end]
    raise AssertionError("missing claim terminator")


def write_review(path, model, source, result, comparisons=(), probe=None):
    digest = sha256(source.encode()).hexdigest()
    reading = Reading(model)
    claims = []
    for index, c in enumerate(model.claims, 1):
        witness = result.witnesses.get(c.label)
        if c.kind == "assume":
            caption = "Environment assumption"
        elif c.kind == "cover":
            caption = "Scenario"
        else:
            caption = c.kind.title()
        badge = ""
        if witness:
            kind = "Trigger" if c.trigger else "Scenario"
            badge = (
                f"<details><summary>{kind} reached at step {witness[-1].step}</summary>"
                + _trace(witness)
                + "</details>"
            )
        elif c.trigger or c.kind == "cover":
            badge = f'<p class="warn">No witness found in this search ({result.depth} steps).</p>'
        interpretation = reading.claim(c) if model.phrases else _claim_source(source, c.at)
        claims.append(
            f'<article><div class="row"><span class="tag">{caption} · line {c.at.line}</span>'
            f'<label><input type="checkbox" data-id="{index}"> Reviewed</label></div>'
            f"<h3>{escape(c.label)}</h3><pre>{escape(interpretation)}</pre>{badge}</article>"
        )
    signals = []
    for kind, group in (
        ("Constant", model.constants),
        ("Input", model.inputs),
        ("State", model.states),
        ("Output", model.outputs),
    ):
        for s in group:
            typ = str(s.type)
            if s.type.members:
                typ += " (" + ", ".join(s.type.members) + ")"
            initial = _value(s.initial) if s.initial is not None else "—"
            signals.append(
                f"<tr><td>{kind}</td><td>{escape(model.phrases.get(s.name, s.name))}</td>"
                f"<td>{s.name}</td><td>{typ}</td><td>{initial}</td></tr>"
            )
    failed = ""
    if result.counterexample:
        failed = (
            "<section><h2>Counterexample from reset</h2>"
            + _trace(result.counterexample)
            + "</section>"
        )
    missing = result.missing(model)
    implementations = []
    for language, name, file_digest, check in comparisons:
        tone = "proved" if check.status in ("proved", "exhaustive") else "refuted"
        implementations.append(
            f'<article class="result {tone}"><span class="tag">{language} · {escape(name)}</span>'
            f"<h3>{check.status.upper()}</h3><p>{escape(check.detail)}</p>"
            f"<small>File SHA-256 · {file_digest}</small></article>"
        )
    warning = ""
    if missing:
        warning = (
            f'<p class="warn">{len(missing)} unwitnessed trigger(s) or scenario(s). '
            "A requirement can hold because its trigger never happens. Review the assumptions.</p>"
        )
    values = {
        "name": model.name,
        "heading": re.sub(r"(?<=[a-z])(?=[A-Z])", " ", model.name),
        "digest": digest,
        "intent": escape(model.intent or "No intent statement supplied."),
        "summary": escape(result.summary(model)),
        "status": result.status,
        "assumptions": f"{len(model.assumptions)} assumption"
        + ("s" if len(model.assumptions) != 1 else ""),
        "checks": f"{len(model.checks)} safety check" + ("s" if len(model.checks) != 1 else ""),
        "goals": f"{len(result.witnesses)} / {len(model.goals)}",
        "warning": warning,
        "failure": failed,
        "claims": "".join(claims) or "<p>No claims supplied.</p>",
        "signals": "".join(signals),
        "source": escape(source),
        "reading": escape(reading.behavior()),
        "challenge": (
            "<section><h2>Do the claims determine a unique result?</h2><pre>"
            + escape(probe.describe(model))
            + "</pre></section>"
        )
        if probe
        else "",
        "uniqueness": probe.status if probe else "unchecked",
        "implementations": (
            "<section><h2>Implementation checks</h2>" + "".join(implementations) + "</section>"
        )
        if comparisons
        else "",
        "evidence": escape(
            json.dumps(
                [
                    dict(language=lang, file=name, sha256=digest, status=check.status)
                    for lang, name, digest, check in comparisons
                ]
            ),
            quote=True,
        ),
        "labels": escape(json.dumps([c.label for c in model.claims]), quote=True),
    }
    template = files("plainstep").joinpath("review.html").read_text(encoding="utf-8")
    page = re.sub(r"@@(\w+)@@", lambda m: values[m[1]], template)
    path.write_text(page, encoding="utf-8")
