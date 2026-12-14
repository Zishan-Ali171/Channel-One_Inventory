// Small, dependency-free helpers. Loaded as an external file so the strict
// Content-Security-Policy (no inline scripts) can stay in place.
(function () {
  "use strict";

  // Confirmation before important actions: <form data-confirm="Question?">
  document.addEventListener("submit", function (ev) {
    var msg = ev.target.getAttribute && ev.target.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) ev.preventDefault();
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
