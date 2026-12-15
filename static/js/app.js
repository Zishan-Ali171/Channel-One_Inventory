// Small, dependency-free helpers. Loaded as an external file so the strict
// Content-Security-Policy (no inline scripts) can stay in place.
(function () {
  "use strict";

  // Confirmation before important actions: <form data-confirm="Question?">
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    var msg = form.getAttribute && form.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) { ev.preventDefault(); return; }
    // Forms marked data-once (post, submit) cannot be sent twice by a double click.
    if (form.hasAttribute && form.hasAttribute("data-once")) {
      if (form.dataset.sent) { ev.preventDefault(); return; }
      form.dataset.sent = "1";
      form.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
    }
  });
  // <button data-confirm-click="Question?"> inside a larger form.
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("[data-confirm-click]");
    if (btn && !window.confirm(btn.getAttribute("data-confirm-click"))) ev.preventDefault();
    if (ev.target.closest && ev.target.closest("[data-print]")) window.print();
  });

  // Excel-like tables: <input data-grid-filter="tableId"> filters rows; <table data-sortable> sorts on header click.
  document.querySelectorAll("[data-grid-filter]").forEach(function (input) {
    var table = document.getElementById(input.getAttribute("data-grid-filter"));
    if (!table) return;
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      table.querySelectorAll("tbody tr[data-row]").forEach(function (tr) {
        tr.hidden = q !== "" && tr.textContent.toLowerCase().indexOf(q) === -1;
      });
    });
  });
  document.querySelectorAll("table[data-sortable]").forEach(function (table) {
    table.querySelectorAll("thead th").forEach(function (th, idx) {
      th.classList.add("sortable");
      th.addEventListener("click", function () {
        var asc = th.dataset.dir !== "asc";
        table.querySelectorAll("thead th").forEach(function (o) { delete o.dataset.dir; });
        th.dataset.dir = asc ? "asc" : "desc";
        table.querySelectorAll("tbody").forEach(function (tbody) {
          var rows = Array.prototype.filter.call(tbody.rows, function (r) { return !r.classList.contains("cat") && !r.classList.contains("subtotal"); });
          rows.sort(function (a, b) {
            var x = (a.cells[idx] || {}).textContent || "", y = (b.cells[idx] || {}).textContent || "";
            var nx = parseFloat(x.replace(/[^0-9.\-]/g, "")), ny = parseFloat(y.replace(/[^0-9.\-]/g, ""));
            var cmp = (!isNaN(nx) && !isNaN(ny) && /^[\s\d.\-–]+$/.test(x + y)) ? nx - ny : x.trim().localeCompare(y.trim());
            return asc ? cmp : -cmp;
          });
          var tail = Array.prototype.filter.call(tbody.rows, function (r) { return r.classList.contains("subtotal"); });
          rows.concat(tail).forEach(function (r) { tbody.appendChild(r); });
        });
      });
    });
  });

  // Fast line entry: scan or type → pick → From/To filled from the server → Enter adds.
  document.querySelectorAll("[data-line-entry]").forEach(function (box) {
    var search = box.querySelector("[data-search]"), list = box.querySelector("[data-results]");
    var ref = box.querySelector("[data-ref]"), picked = box.querySelector("[data-picked]");
    var source = box.querySelector("[data-source]"), target = box.querySelector("[data-target]");
    var qty = box.querySelector("[data-qty]"), add = box.querySelector("[data-add]");
    var serialRow = box.querySelector("[data-serial-fields]"), serial = box.querySelector("[data-serial]");
    var searchUrl = box.getAttribute("data-search-url"), optionsUrl = box.getAttribute("data-options-url");
    var timer, results = [], active = -1;

    function fill(select, options) {
      select.innerHTML = "";
      options.forEach(function (o) {
        var opt = document.createElement("option");
        opt.value = o.value; opt.textContent = o.label;
        if (o.available !== undefined && o.available !== null) opt.dataset.available = o.available;
        select.appendChild(opt);
      });
    }
    function render() {
      list.innerHTML = "";
      results.forEach(function (r, i) {
        var li = document.createElement("li");
        li.textContent = r.label + (r.hint ? "  ·  " + r.hint : "");
        if (i === active) li.className = "on";
        li.addEventListener("mousedown", function (e) { e.preventDefault(); choose(i); });
        list.appendChild(li);
      });
      list.hidden = results.length === 0;
    }
    function choose(i) {
      var r = results[i]; if (!r) return;
      ref.value = r.ref; picked.textContent = "Selected: " + r.label;
      search.value = ""; results = []; render();
      fetch(optionsUrl + "&ref=" + encodeURIComponent(r.ref), { credentials: "same-origin" })
        .then(function (resp) { return resp.json(); })
        .then(function (o) {
          fill(source, o.sources);
          if (o.targets.length) fill(target, o.targets);
          serialRow.hidden = !o.needs_serial;
          qty.readOnly = o.tracking === "SERIAL"; if (qty.readOnly) qty.value = 1;
          add.disabled = o.sources.length === 0 || o.targets.length === 0;
          if (add.disabled && o.units && o.units.length) {
            // Serialized item: let the user pick the unit (or scan its serial instead).
            picked.textContent += " — choose the unit below, or scan its serial";
            results = o.units; active = 0; render(); search.focus();
            return;
          }
          if (add.disabled) picked.textContent += " — none of this item can be used in this document";
          (o.needs_serial ? serial : qty).focus();
        });
    }
    search.addEventListener("input", function () {
      clearTimeout(timer);
      var q = search.value.trim();
      if (q.length < 2) { results = []; render(); return; }
      timer = setTimeout(function () {
        fetch(searchUrl + "?q=" + encodeURIComponent(q), { credentials: "same-origin" })
          .then(function (r) { return r.json(); })
          .then(function (d) { results = d.results; active = results.length ? 0 : -1; render(); });
      }, 200);
    });
    search.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { active = Math.min(active + 1, results.length - 1); render(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); render(); e.preventDefault(); }
      else if (e.key === "Enter") { e.preventDefault(); if (active >= 0) choose(active); }
      else if (e.key === "Escape") { results = []; render(); }
    });
    search.addEventListener("blur", function () { setTimeout(function () { results = []; render(); }, 150); });
  });

  // Idle warning two minutes before the server-side idle timeout.
  // The server is the authority: this only warns and keeps the session alive
  // if the user clicks "Stay signed in".
  var body = document.body;
  var idleMinutes = parseInt(body.getAttribute("data-idle-minutes") || "0", 10);
  if (!idleMinutes) return;
  var pingUrl = body.getAttribute("data-ping-url");
  var loginUrl = body.getAttribute("data-login-url");
  var box = document.getElementById("idle-warning");
  var stay = document.getElementById("idle-stay");
  var warnAfter = Math.max(idleMinutes - 2, 1) * 60 * 1000;
  var logoutAfter = idleMinutes * 60 * 1000 + 5000;
  var warnTimer, logoutTimer;

  function schedule() {
    clearTimeout(warnTimer); clearTimeout(logoutTimer);
    if (box) box.hidden = true;
    warnTimer = setTimeout(function () { if (box) box.hidden = false; }, warnAfter);
    logoutTimer = setTimeout(function () {
      fetch(pingUrl, { headers: { "X-Session-Poll": "1" }, credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (d) { if (!d.authenticated) window.location = loginUrl; else schedule(); })
        .catch(function () { window.location = loginUrl; });
    }, logoutAfter);
  }

  if (stay) stay.addEventListener("click", function () {
    // A normal (non-poll) request counts as activity on the server.
    fetch(pingUrl, { credentials: "same-origin" }).finally(schedule);
  });
  schedule();
})();
