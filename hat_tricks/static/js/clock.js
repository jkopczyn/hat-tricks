// The event clock. It gets only the instants it displays, never the schedule.
// The first paint is the server's label, and the tick corrects for the
// difference between this browser's clock and the server's.
(function () {
  var SECTIONS = ["on-shift", "hat-clock", "leaderboards", "recent-steals", "record-holders"];
  var REFRESH_MS = 60000;

  var formatter = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles",
    weekday: "short",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
  });

  // ICU versions differ on the comma after the weekday and on which space goes
  // before AM/PM, so normalise both, as src/lib/format.ts did.
  function label(at) {
    return formatter.format(at).replace(",", "").replace(/[  ]/g, " ");
  }

  var offset = 0;
  var deadline = null;
  var refreshedFor = null;
  var refreshing = false;

  function readClock() {
    var clock = document.getElementById("hat-clock");
    if (!clock) return null;
    var nowIso = clock.getAttribute("data-now-iso");
    if (nowIso) offset = Date.parse(nowIso) - Date.now();
    var refreshAt = clock.getAttribute("data-refresh-at");
    deadline = refreshAt ? { at: Date.parse(refreshAt), key: refreshAt } : null;
    return clock;
  }

  function refresh() {
    if (refreshing) return;
    refreshing = true;
    fetch(location.href, { headers: { "X-Requested-With": "refresh" } })
      .then(function (response) {
        return response.ok ? response.text() : Promise.reject(response.status);
      })
      .then(function (html) {
        var fresh = new DOMParser().parseFromString(html, "text/html");
        SECTIONS.forEach(function (id) {
          var old = document.getElementById(id);
          var next = fresh.getElementById(id);
          if (old && next) old.replaceWith(next);
        });
        readClock();
      })
      .catch(function () {
        // A failed refresh is left for the next minute.
      })
      .then(function () {
        refreshing = false;
      });
  }

  function tick() {
    var clock = document.getElementById("hat-clock");
    if (!clock) return;
    var at = Date.now() + offset;
    var readout = clock.querySelector(".clock");
    if (readout) readout.textContent = label(new Date(at));
    if (deadline && refreshedFor !== deadline.key && at >= deadline.at) {
      refreshedFor = deadline.key;
      refresh();
    }
  }

  if (!readClock()) return;
  tick();
  setInterval(tick, 1000);
  // Nothing pushes to an open page, and a new schedule or steal should reach it.
  setInterval(function () {
    if (document.visibilityState === "visible") refresh();
  }, REFRESH_MS);
})();
