/* ─────────────────────────────────────────────────────────────
   JAMIAT UL ANSAR EVENTS
   This one file feeds the Calendar page AND the homepage
   "Upcoming events" list. Edit events here only.

   Dates are "YYYY-MM-DD". Types: prayer, event, class, special.
   link: page to open when the event is clicked (optional).
   ───────────────────────────────────────────────────────────── */

/* Repeating programs.
   every: "week" (days = list of weekdays, 0 = Sunday ... 6 = Saturday)
          "month" (nth = which week, 1-4, or "last"; weekday = 0-6)
   from / to: first and last date (leave "to" out to keep it going). */
var RECURRING_EVENTS = [
  { name: "Foundational Islamic Program", time: "11:00 AM - 12:30 PM", type: "class",
    link: "/foundational/", every: "week", days: [0], from: "2026-10-04", to: "2026-12-20" },

  { name: "Sisters' Monthly Program", time: "6:00 PM - 7:00 PM", type: "event",
    link: "/sisters/", every: "month", nth: 1, weekday: 3, from: "2026-09-01" },

  { name: "Family Night", time: function (d) { var m = d.getMonth(); return (m >= 10 || m <= 1) ? "After Isha" : "After Maghrib"; },
    type: "event", link: "/familynight/", every: "month", nth: "last", weekday: 5, from: "2026-09-01" }
];

/* One-time events. */
var SINGLE_EVENTS = [
  { date: "2026-11-01", name: "Clocks fall back an hour", time: "All day", type: "special" },
  { date: "2026-11-01", name: "Prayer Times Change", time: "Fajr: 6:05 | Dhuhr: 1:30 (Sundays: 1:45) | Asr: 3:30 | Maghrib: Sunset | Isha: 7:00", type: "prayer" },
  { date: "2026-11-06", name: "New Jumu'ah Timings", time: "First Jumu'ah Khutbah: 12:45 PM | Salah: 1:10 PM || Second Jumu'ah Khutbah: 1:55 PM | Salah: 2:15 PM", type: "prayer", link: "/jumuah/" },
  { date: "2026-11-12", name: "Prayer Times Change", time: "Fajr: 6:20 | Dhuhr: 1:30 (Sundays: 1:45) | Asr: 3:15 | Maghrib: Sunset | Isha: 7:00", type: "prayer" },
  { date: "2026-11-22", name: "Youth Program: Controlling Anger", time: "2:00 PM - 4:30 PM", type: "event", link: "/youthprograms/" },
  { date: "2026-11-24", name: "Prayer Times Change", time: "Fajr: 6:30 | Dhuhr: 1:30 (Sundays: 1:45) | Asr: 3:15 | Maghrib: Sunset | Isha: 7:00", type: "prayer" },
  { date: "2026-12-24", name: "Prayer Times Change", time: "Fajr: 6:45 | Dhuhr: 1:30 (Sundays: 1:45) | Asr: 3:15 | Maghrib: Sunset | Isha: 7:00", type: "prayer" }
];

/* ── No need to edit below this line ── */

function parseDate(s) { var p = s.split("-"); return new Date(+p[0], +p[1] - 1, +p[2]); }

/* Returns every event between two dates, sorted, as
   { date, day, month (0-11), year, name, time, type, link } */
function getEvents(start, end) {
  var out = [];
  function add(e, d) {
    if (d < start || d > end) return;
    out.push({ date: d, day: d.getDate(), month: d.getMonth(), year: d.getFullYear(),
      name: e.name, type: e.type, link: e.link || "",
      time: typeof e.time === "function" ? e.time(d) : e.time });
  }
  SINGLE_EVENTS.forEach(function (e) { add(e, parseDate(e.date)); });
  RECURRING_EVENTS.forEach(function (e) {
    var from = parseDate(e.from), to = e.to ? parseDate(e.to) : end;
    var d = new Date(Math.max(from, start)); d.setDate(1);
    if (e.every === "week") d = new Date(Math.max(from, start));
    for (; d <= to && d <= end; ) {
      if (e.every === "week") {
        if (e.days.indexOf(d.getDay()) > -1 && d >= from) add(e, new Date(d));
        d.setDate(d.getDate() + 1);
      } else {
        var first = new Date(d.getFullYear(), d.getMonth(), 1);
        var day = 1 + ((e.weekday - first.getDay() + 7) % 7) + (e.nth === "last" ? 0 : (e.nth - 1) * 7);
        if (e.nth === "last") { var len = new Date(d.getFullYear(), d.getMonth() + 1, 0).getDate(); while (day + 7 <= len) day += 7; }
        var hit = new Date(d.getFullYear(), d.getMonth(), day);
        if (hit >= from && hit <= to) add(e, hit);
        d = new Date(d.getFullYear(), d.getMonth() + 1, 1);
      }
    }
  });
  return out.sort(function (a, b) { return a.date - b.date; });
}

/* Homepage "Upcoming events" list: fills #upcomingEvents if present. */
(function () {
  var box = document.getElementById("upcomingEvents");
  if (!box) return;
  var MONTHS = ["January","February","March","April","May","June","July","August","September","October","November","December"];
  var today = new Date(); today.setHours(0, 0, 0, 0);
  var later = new Date(today); later.setDate(later.getDate() + 120);
  var list = getEvents(today, later).filter(function (e) { return e.type !== "prayer"; }).slice(0, 4);
  if (!list.length) { box.innerHTML = '<p class="events-empty">No upcoming events right now. Check back soon, insha\'Allah.</p>'; return; }
  box.innerHTML = list.map(function (e) {
    var wd = e.date.toLocaleDateString("en-CA", { weekday: "long" });
    return '<a href="' + (e.link || "/calendar/") + '" class="event-row">' +
      '<div class="event-date"><div class="event-month">' + MONTHS[e.month] + '</div><div class="event-day">' + e.day + '</div></div>' +
      '<div class="event-info"><div class="event-name">' + e.name + '</div>' +
      '<div class="event-meta">' + wd + ' · ' + e.time + '</div></div>' +
      '<span class="event-arrow">→</span></a>';
  }).join("");
})();
