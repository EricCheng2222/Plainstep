"""Build a portable review packet from the source and proof evidence."""

import json
import re
from hashlib import sha256
from html import escape
from importlib.resources import files

from .charts import chart, timing_window
from .english import _sentences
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


def _ranges(addresses):
    windows = "".join(
        f"<tr><td>{escape(name)}</td><td>{first}</td><td>{last}</td>"
        f"<td>0 through {last - first}</td></tr>"
        for name, (first, last) in addresses.items()
    )
    return (
        "<h3>Assigned ranges</h3>"
        "<p>Ranges include both endpoints.</p>"
        '<div class="scroll" tabindex="0"><table><thead><tr>'
        "<th>Instance</th><th>First</th><th>Last</th><th>Offset</th>"
        f"</tr></thead><tbody>{windows}</tbody></table></div>"
    )


def _hierarchy(document, digest):
    model = document.model
    sections = ["<section><h2>How are the components connected?</h2>"]
    for module in reversed(model.modules()):
        if not module.instances:
            continue
        units = ", ".join(f"{i.name} ({i.model.name})" for i in module.instances)
        sections.append(f"<h3>{escape(module.name)}</h3><p>{escape(units)}</p>")
        if addresses := document.ranges.get(module.name):
            sections.append(_ranges(addresses))
        rows = "".join(
            f"<tr><td>{escape(src)}</td><td>{escape(dst)}</td><td>{escape(str(typ))}</td></tr>"
            for src, dst, typ in module.connections()
        )
        if rows:
            sections.append(
                '<div class="scroll" tabindex="0"><table><thead><tr>'
                "<th>Driver</th><th>Receiver</th><th>Type</th></tr></thead>"
                f"<tbody>{rows}</tbody></table></div>"
            )
    sections.append(
        "<details><summary>Read every connection and included definition</summary>"
        f"<pre>{escape(document.expanded)}</pre><small>Expansion SHA-256 · {digest}</small>"
        "</details></section>"
    )
    return "".join(sections)


def write_review(path, document, source, result, comparisons=(), probe=None, *, replayed=None):
    model = document.model
    digest = sha256(source.encode()).hexdigest()
    reading = Reading(model)
    sentences = dict(_sentences(source)) if model.phrases else {}

    def generated(c):
        return bool(sentences) and c.label.lower() != (sentences[c.at] + ".").lower()

    ordered = sorted(model.claims, key=generated)
    derived = sum(map(generated, ordered))
    claims = []
    for index, c in enumerate(ordered, 1):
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
        origin = "Compiler" if generated(c) else "Author"
        if model.instances and generated(c) and " (line " in c.label:
            origin = "Component"
        claims.append(
            f'<article><div class="row"><span class="tag">{origin} · {caption} · line {c.at.line}</span>'
            f'<label><input type="checkbox" data-id="{index}" data-origin="{origin}"> Reviewed</label></div>'
            f"<h3>{escape(c.label)}</h3><pre>{escape(interpretation)}</pre>"
            f"{timing_window(c)}{badge}</article>"
        )
    if derived:
        group = "component and wiring" if model.instances else "compiler-generated"
        claims.insert(
            len(claims) - derived,
            f"<details><summary>Inspect {derived} {group} checks and scenarios</summary>",
        )
        claims.append("</details>")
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
    policy = ""
    expansion_digest = ""
    if model.instances:
        expansion_digest = sha256(document.expanded.encode()).hexdigest()
        policy = _hierarchy(document, expansion_digest)
    if document.synthesis:
        expansion_digest = sha256(document.expanded.encode()).hexdigest()
        summary = (
            "<section><h2>Which decisions did the compiler make?</h2>"
            "<p>Check the priorities and remaining ties. A preference selects among actions "
            "that preserve every hard requirement. An example asks for a witness.</p>"
            f"<pre>{escape(document.synthesis)}</pre>"
        )
        if not model.instances:
            summary += (
                "<details><summary>Read the synthesized English rules</summary>"
                f"<pre>{escape(document.expanded)}</pre>"
                f"<small>Expansion SHA-256 · {expansion_digest}</small></details>"
            )
        policy += summary + "</section>"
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
        "chart": chart(model, result, replayed),
        "chart_script": files("plainstep").joinpath("charts.js").read_text(encoding="utf-8"),
        "claims": "".join(claims) or "<p>No claims supplied.</p>",
        "signals": "".join(signals),
        "source": escape(source),
        "source_open": "open" if derived or policy else "",
        "details_open": "" if derived or policy else "open",
        "policy": policy,
        "expansion_digest": expansion_digest,
        "origin_note": (
            "<p>Review the timing, priority rules and missing cases. The compiler generates "
            "checks from its interpretation of these sentences. An independent requirement "
            "or reference model can expose a mistaken interpretation.</p>"
            if derived and not model.instances
            else ""
        ),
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
        "labels": escape(json.dumps([c.label for c in ordered]), quote=True),
    }
    template = files("plainstep").joinpath("review.html").read_text(encoding="utf-8")
    page = re.sub(r"@@(\w+)@@", lambda m: values[m[1]], template)
    path.write_text(page, encoding="utf-8")
