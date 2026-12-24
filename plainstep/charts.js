// Read precomputed frames only. The Python interpreter owns all semantics.
(() => {
  const panel = document.getElementById("timing");
  if (!panel) return;
  const get = id => panel.querySelector("#" + id);
  const traces = JSON.parse(panel.dataset.traces);
  const editor = JSON.parse(panel.dataset.editor);
  const select = get("scenario");
  const slider = get("step");
  const table = get("waves");
  let current, start;

  function node(tag, text) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function wave(previous, value) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const path = document.createElementNS(ns, "path");
    const y = value ? 8 : 34;
    const from = previous === undefined ? y : previous ? 8 : 34;
    svg.setAttribute("viewBox", "0 0 96 42");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", String(value));
    path.setAttribute("d", "M0 " + from + " H1 V" + y + " H96");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2.5");
    path.setAttribute("vector-effect", "non-scaling-stroke");
    path.setAttribute("fill", "none");
    svg.append(path);
    return svg;
  }

  function draw() {
    const header = node("thead");
    const body = node("tbody");
    const top = header.insertRow();
    const heading = node("th", "Step");
    heading.scope = "col";
    top.append(heading);
    const end = Math.min(current.pending.length, start + 12);
    for (let i = start; i < end; i++) {
      const th = node("th");
      th.scope = "col";
      th.dataset.index = i;
      const button = node("button", String(i));
      button.setAttribute("aria-label", "Inspect step " + i);
      th.append(button);
      top.append(th);
    }
    for (const row of current.rows) {
      const tr = body.insertRow();
      const th = node("th");
      th.scope = "row";
      th.append(node("span", row.role), document.createTextNode(row.label));
      tr.append(th);
      for (let i = start; i < end; i++) {
        const td = tr.insertCell();
        const value = row.values[i];
        td.dataset.index = i;
        td.title = row.label + " · step " + i + " · " + value;
        if (typeof value === "boolean") {
          const label = node("span", value ? "1" : "0");
          label.className = "logic";
          label.setAttribute("aria-hidden", "true");
          td.append(wave(row.values[i - 1], value), label);
        } else {
          if (row.kind === "claim") {
            td.className = value.startsWith("Due") ? "due" : value === "Failed" ? "failed"
              : value === "—" ? "inactive" : "met";
          }
          const text = node("span", value.length > 14 ? value.slice(0, 11) + "…" : value);
          text.className = "value";
          td.append(text);
        }
      }
    }
    table.replaceChildren(table.caption, header, body);
  }

  function inspect(index) {
    if (index < 0 || index >= current.pending.length) return;
    const offset = Math.floor(index / 12) * 12;
    if (offset !== start) {
      start = offset;
      draw();
    }
    for (const cell of table.querySelectorAll("[data-index]")) {
      const selected = Number(cell.dataset.index) === index;
      cell.classList.toggle("selected", selected);
      if (cell.tagName === "TH") {
        if (selected) cell.firstChild.setAttribute("aria-current", "step");
        else cell.firstChild.removeAttribute("aria-current");
      }
    }
    // Reveal the active column horizontally, without jumping the whole page.
    const scroller = table.parentElement;
    const chosen = table.querySelector("thead .selected");
    const pinned = table.querySelector("thead th");
    const left = chosen.getBoundingClientRect().left - pinned.getBoundingClientRect().right;
    const right = chosen.getBoundingClientRect().right - scroller.getBoundingClientRect().right;
    if (left < 0) scroller.scrollLeft += left;
    else if (right > 0) scroller.scrollLeft += right + 2;
    const last = current.pending.length - 1;
    slider.value = index;
    if (editor) get("inputs").selectedIndex = current.choices[index];
    get("current").textContent = index + " of " + last;
    get("back").disabled = index === 0;
    get("forward").disabled = index === last;
    const inspection = get("inspection");
    const signals = node("dl");
    const events = [];
    for (const row of current.rows) {
      const value = row.values[index];
      if (row.kind === "signal") {
        signals.append(node("dt", row.role + " · " + row.label), node("dd", String(value)));
      } else if (value === "Failed" || value === "Hit") {
        const text = node("p", value + " · " + row.label);
        if (value === "Failed") text.className = "warn";
        events.push(text);
      }
    }
    inspection.replaceChildren(node("h3", "Step " + index), signals, ...events);
    for (const pending of current.pending[index]) {
      const message = node("p", "Pending · " + pending);
      message.className = "warn";
      inspection.append(message);
    }
  }

  function display(trace) {
    current = trace;
    get("description").textContent = current.description;
    slider.max = current.pending.length - 1;
    slider.disabled = current.pending.length === 1;
    start = -1;
    inspect(current.focus);
    table.parentElement.scrollTop = 0;
  }
  function load() {
    display(traces[select.selectedIndex]);
  }
  if (editor) {
    get("experiment").hidden = false;
    const inputs = get("inputs");
    editor.options.forEach((title, i) => inputs.add(new Option(title, i)));
    // Follow only transitions computed by Machine. Rows and JSON records
    // remain exact, even for values wider than JavaScript's safe integers.
    function experiment(choices, focus) {
      let state = 0;
      const rows = current.rows.map(row => ({...row, values: []}));
      const records = [];
      const pending = choices.map((choice, i) => {
        const edge = editor.transitions[state][choice];
        state = edge.next;
        records.push(edge.record);
        edge.values.forEach((value, n) => {
          if (rows[n].kind === "claim" && value.startsWith("Due ")) {
            value = "Due " + (i + Number(value.slice(4)));
          }
          rows[n].values.push(value);
        });
        return Object.entries(edge.pending).map(([key, distance]) =>
          key + " Due at step " + (i + distance) + ".");
      });
      display({
        choices, focus, rows, pending, trace: records.join("\n") + "\n",
        description: "Edited simulation from reset. The original trace and proof are unchanged."
      });
    }
    inputs.onchange = () => {
      const choices = current.choices.slice();
      choices[slider.valueAsNumber] = inputs.selectedIndex;
      experiment(choices, slider.valueAsNumber);
    };
    get("extend").onclick = () => {
      const choices = [...current.choices, current.choices.at(-1)];
      experiment(choices, choices.length - 1);
    };
    get("restore").onclick = load;
  }
  traces.forEach((entry, i) => select.add(new Option(entry.title, i)));
  table.onclick = event => {
    const cell = event.target.closest("[data-index]");
    if (cell) inspect(Number(cell.dataset.index));
  };
  select.onchange = load;
  slider.oninput = () => inspect(slider.valueAsNumber);
  get("back").onclick = () => inspect(slider.valueAsNumber - 1);
  get("forward").onclick = () => inspect(slider.valueAsNumber + 1);
  get("download").onclick = () => {
    const url = URL.createObjectURL(new Blob([current.trace], {type: "application/x-ndjson"}));
    const a = node("a");
    a.href = url;
    a.download = "plainstep-trace.jsonl";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  panel.hidden = false;
  load();
})();
