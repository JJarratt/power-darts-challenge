/* Live clock in the signed-in user's timezone (Account → Timezone). */
(function () {
  "use strict";

  var root = document.querySelector("[data-timezone-clock]");
  if (!root) return;
  var zone = root.dataset.zone || "UTC";

  var hourEl = root.querySelector("[data-tz-h]");
  var minuteEl = root.querySelector("[data-tz-m]");
  var secondEl = root.querySelector("[data-tz-s]");
  var meridiemEl = root.querySelector("[data-tz-ampm]");
  var dateEl = root.querySelector("[data-tz-date]");
  var hourHand = root.querySelector('[data-hand="h"]');
  var minuteHand = root.querySelector('[data-hand="m"]');
  var secondHand = root.querySelector('[data-hand="s"]');

  var formatter;
  try {
    formatter = new Intl.DateTimeFormat("en-US", {
      timeZone: zone,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
      month: "2-digit",
      day: "2-digit",
      year: "numeric",
      weekday: "short",
    });
  } catch (err) {
    formatter = null;
  }

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  function tick() {
    var now = new Date();
    var values;
    if (formatter) {
      var parts = {};
      formatter.formatToParts(now).forEach(function (part) {
        parts[part.type] = part.value;
      });
      values = {
        hour: Number(parts.hour) % 24,
        minute: Number(parts.minute),
        second: Number(parts.second),
        label:
          parts.weekday +
          " " +
          parts.month +
          "/" +
          parts.day +
          "/" +
          String(parts.year).slice(-2),
      };
    } else {
      values = {
        hour: now.getHours(),
        minute: now.getMinutes(),
        second: now.getSeconds(),
        label:
          now.toLocaleDateString("en-US", { weekday: "short" }) +
          " " +
          pad(now.getMonth() + 1) +
          "/" +
          pad(now.getDate()) +
          "/" +
          String(now.getFullYear()).slice(-2),
      };
    }

    if (hourEl) hourEl.textContent = String(values.hour % 12 || 12);
    if (minuteEl) minuteEl.textContent = pad(values.minute);
    if (secondEl) secondEl.textContent = pad(values.second);
    if (meridiemEl) meridiemEl.textContent = values.hour < 12 ? "AM" : "PM";
    if (dateEl) dateEl.textContent = values.label;

    var hourAngle = (values.hour % 12) * 30 + values.minute * 0.5;
    var minuteAngle = values.minute * 6 + values.second * 0.1;
    var secondAngle = values.second * 6;
    if (hourHand) hourHand.setAttribute("transform", "rotate(" + hourAngle + " 50 50)");
    if (minuteHand)
      minuteHand.setAttribute("transform", "rotate(" + minuteAngle + " 50 50)");
    if (secondHand)
      secondHand.setAttribute("transform", "rotate(" + secondAngle + " 50 50)");
  }

  tick();
  window.setInterval(tick, 1000);
})();
