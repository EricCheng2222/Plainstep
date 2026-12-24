"use strict";

(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const slides = Array.from(document.querySelectorAll(".slide"));
  const titles = slides.map(slide => $("h1, h2", slide).textContent);
  const index = $("#index");
  let current = 0;
  let speaker;
  let timer;
  const activeDialog = () => $("dialog[open]");
  const mobile = () => window.matchMedia("(max-width: 640px)").matches;

  function external(root) {
    for (const link of root.querySelectorAll("a[href]")) {
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  external(document);

  function updateSpeaker() {
    if (!speaker || speaker.closed) return;
    const view = speaker.document;
    $(".console h1", view).textContent = titles[current];
    $(".cues", view).innerHTML = $("aside", slides[current]).innerHTML;
    $(".upcoming", view).textContent = current + 1 < titles.length
      ? "Next   /   " + titles[current + 1] : "End of presentation";
    $(".pager span", view).textContent = $("#position").textContent;
    $(".pager button:first-child", view).disabled = current === 0;
    $(".pager button:last-child", view).disabled = current === slides.length - 1;
  }

  function display() {
    const target = slides.findIndex(slide => slide.id === location.hash.slice(1));
    current = Math.max(0, target);
    const focused = document.activeElement.closest(".slide");
    slides.forEach((slide, i) => slide.classList.toggle("active", i === current));
    for (const [i, button] of index.querySelectorAll("ol button").entries()) {
      if (i === current) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    if (focused && focused !== slides[current]) document.activeElement.blur();
    $("#position").textContent = (current + 1) + " / " + slides.length;
    $("#prev").disabled = current === 0;
    $("#next").disabled = current === slides.length - 1;
    document.title = titles[current] + (current ? " · Plainstep" : " · Introduction");
    updateSpeaker();
    window.scrollTo(0, 0);
  }

  function go(n) {
    if (n < 0 || n >= slides.length) return;
    activeDialog()?.close();
    if (current !== n) history.pushState(null, "", "#" + slides[n].id);
    display();
  }

  titles.forEach((title, i) => {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.textContent = title;
    button.onclick = () => go(i);
    li.append(button);
    $("ol", index).append(li);
  });
  for (const dialog of document.querySelectorAll("dialog")) {
    $(".close", dialog).onclick = () => dialog.close();
    dialog.onclick = event => {
      if (event.target === dialog && !dialog.matches(":hover")) dialog.close();
    };
  }

  function notes() {
    activeDialog()?.close();
    $("#notes-title").textContent = titles[current];
    $("#notes div").innerHTML = $("aside", slides[current]).innerHTML;
    $("#notes").showModal();
  }
  function openSpeaker() {
    if (mobile()) return notes();
    if (speaker && !speaker.closed) return speaker.focus();
    speaker = window.open("", "_blank", "popup,width=820,height=760");
    if (!speaker) return notes();
    const view = speaker.document;
    view.documentElement.lang = "en";
    view.title = "Presenter notes · Plainstep";
    const base = view.createElement("base");
    base.href = document.baseURI;
    view.head.append(base, $('link[rel="stylesheet"]').cloneNode());
    view.body.className = "presenter";
    view.body.append($("#speaker-view").content.cloneNode(true));
    $(".pager button:first-child", view).onclick = () => go(current - 1);
    $(".pager button:last-child", view).onclick = () => go(current + 1);
    view.addEventListener("keydown", event => navigate(event, true));
    const start = Date.now();
    clearInterval(timer);
    timer = setInterval(() => {
      if (speaker.closed) return clearInterval(timer);
      const seconds = Math.floor((Date.now() - start) / 1000);
      $("time", view).textContent = [Math.floor(seconds / 60), seconds % 60]
        .map(n => String(n).padStart(2, "0")).join(":");
    }, 1000);
    updateSpeaker();
  }

  async function full() {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
    } catch {
      $("#full").textContent = "Unavailable";
      $("#full").disabled = true;
    }
  }
  if (!document.fullscreenEnabled) $("#full").hidden = true;
  document.addEventListener("fullscreenchange", () => {
    $("#full").textContent = document.fullscreenElement ? "Exit" : "Present";
  });
  $("#prev").onclick = () => go(current - 1);
  $("#next").onclick = () => go(current + 1);
  $("#contents").onclick = () => index.showModal();
  $("#keys").onclick = () => $("#help").showModal();
  $("#full").onclick = full;
  $("#speaker").onclick = openSpeaker;
  $("#mobile-notes").onclick = notes;
  $("#copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText($("#commands").textContent);
      $("#copy").textContent = "Copied";
    } catch {
      window.getSelection().selectAllChildren($("#commands"));
      $("#copy").textContent = "Selected for copying";
    }
    setTimeout(() => { $("#copy").textContent = "Copy commands"; }, 2500);
  };

  function navigate(event, fromSpeaker = false) {
    if (event.altKey || event.ctrlKey || event.metaKey || activeDialog()) return;
    if (event.key === " " && event.target.closest("button, a")) return;
    switch (event.key.toLowerCase()) {
      case "arrowright": case "pagedown": go(current + 1); break;
      case "arrowleft": case "pageup": go(current - 1); break;
      case " ": go(current + (event.shiftKey ? -1 : 1)); break;
      case "home": go(0); break;
      case "end": go(slides.length - 1); break;
      case "s": if (!fromSpeaker) openSpeaker(); break;
      case "f": if (!fromSpeaker && document.fullscreenEnabled) full(); break;
      case "o": if (!fromSpeaker) index.showModal(); break;
      case "?": if (!fromSpeaker) $("#help").showModal(); break;
      default: return;
    }
    event.preventDefault();
  }
  document.addEventListener("keydown", e => navigate(e));
  let touch;
  $("#deck").addEventListener("touchstart", e => {
    touch = e.touches.length === 1 && !e.target.closest("a, button, pre") ? e.touches[0] : null;
  }, { passive: true });
  $("#deck").addEventListener("touchend", e => {
    if (!touch || e.touches.length || activeDialog()) return;
    const dx = e.changedTouches[0].clientX - touch.clientX;
    const dy = e.changedTouches[0].clientY - touch.clientY;
    if (Math.abs(dx) > Math.max(50, 2 * Math.abs(dy))) go(current + (dx < 0 ? 1 : -1));
    touch = null;
  }, { passive: true });

  // Generated FairArbiter.step for [old wait bit][2 * reader + writer].
  // Each entry contains the observed grant and wait bit after the edge.
  const transitions = [
    [["Idle", 0], ["Write", 0], ["Read", 0], ["Read", 1]],
    [["Idle", 0], ["Write", 0], ["Read", 0], ["Write", 0]]
  ];
  const requests = ["None", "Writer", "Reader", "Both"];
  const sample = $(".timeline").cloneNode(true);
  let historyRows = [];
  function renderHistory() {
    const table = $(".timeline");
    for (let column = 0; column < 6; column++) {
      const entry = historyRows[column];
      for (let row = 0; row < 4; row++) {
        const cell = table.rows[row].cells[column + 1];
        cell.textContent = entry ? entry[row] : "–";
        cell.className = entry && row === 2 ? entry[row].toLowerCase() : "";
      }
    }
  }
  function tick(request) {
    const previous = historyRows.at(-1);
    const cycle = previous ? previous[0] + 1 : 1;
    const [grant, wait] = transitions[previous ? previous[3] : 0][request];
    historyRows.push([cycle, requests[request], grant, wait]);
    if (historyRows.length > 6) historyRows.shift();
    renderHistory();
    $("#outcome").textContent = "Cycle " + cycle + " · " + grant + " · Wait bit " + wait;
  }
  for (const button of document.querySelectorAll("[data-request]")) {
    button.onclick = () => tick(Number(button.dataset.request));
  }
  $("#reset").onclick = () => {
    historyRows = [];
    renderHistory();
    $("#outcome").textContent = "Reset complete · Wait bit 0";
  };
  for (let i = 0; i < 6; i++) tick(3);
  $("#outcome").textContent = "";
  window.addEventListener("beforeprint", () => $(".timeline").replaceWith(sample.cloneNode(true)));
  window.addEventListener("afterprint", renderHistory);
  window.addEventListener("hashchange", display);
  window.addEventListener("pagehide", () => {
    clearInterval(timer);
    if (speaker && !speaker.closed) speaker.close();
  });
  display();
  document.documentElement.classList.add("live");
})();
