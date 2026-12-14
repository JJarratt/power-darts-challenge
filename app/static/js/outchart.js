/* Outchart tap-to-cycle rows and band pill highlight. */
(function () {
  "use strict";

  var status = document.getElementById("outchart-status");

  function tokenClass(token) {
    if (token === "BULL") return "is-bull";
    if (token === "25") return "is-s25";
    return "is-" + token.charAt(0).toLowerCase();
  }

  function renderRoute(row, route) {
    var routeEl = row.querySelector(".outchart-route");
    if (!routeEl) return;
    routeEl.textContent = "";
    route.forEach(function (token) {
      var cell = document.createElement("span");
      cell.className = "dart " + tokenClass(token);
      cell.textContent = token;
      routeEl.appendChild(cell);
    });
    for (var i = route.length; i < 3; i += 1) {
      var empty = document.createElement("span");
      empty.className = "dart is-empty";
      empty.setAttribute("aria-hidden", "true");
      routeEl.appendChild(empty);
    }
  }

  document.addEventListener("submit", function (event) {
    var form = event.target.closest("form[data-outchart-cycle]");
    if (!form) return;
    var button = form.querySelector("button[type='submit']");
    if (!button) return;
    event.preventDefault();

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    fetch(form.action, {
      method: "POST",
      headers: {
        Accept: "application/json",
        "X-CSRFToken": csrfMeta ? csrfMeta.content : "",
      },
      body: new FormData(form),
    })
      .then(function (response) {
        return response.json().then(function (body) {
          return { ok: response.ok, body: body };
        });
      })
      .then(function (result) {
        if (!result.ok || !result.body || !result.body.ok) {
          throw new Error(
            (result.body && result.body.error) || "Could not change that route."
          );
        }
        var route = result.body.route || [];
        button.dataset.index = String(result.body.index);
        renderRoute(button, route);
        var dot = button.querySelector("[data-custom-dot]");
        if (dot) dot.hidden = !result.body.custom;
        button.setAttribute(
          "aria-label",
          result.body.score + ", " + route.join(" ") + ". Activate to change route."
        );
        if (status) {
          status.textContent =
            result.body.score + " set to " + route.join(" ") + ".";
        }
      })
      .catch(function () {
        // Fall back to the plain form post (server redirects back to the row).
        form.submit();
      });
  });

  /* -- Band pills: arrows, active tracking, auto-scroll ------------------ */
  var pillsBar = document.querySelector(".outchart-pills");
  var pills = document.querySelectorAll(".outchart-pills .pillbtn");
  var sections = document.querySelectorAll(".outchart-band");
  var arrows = document.querySelectorAll("[data-pill-scroll]");
  var reducedMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;

  function updateArrows() {
    if (!pillsBar) return;
    var max = pillsBar.scrollWidth - pillsBar.clientWidth;
    arrows.forEach(function (button) {
      var direction = Number(button.dataset.pillScroll);
      button.disabled =
        direction < 0 ? pillsBar.scrollLeft <= 4 : pillsBar.scrollLeft >= max - 4;
    });
  }

  function scrollPillIntoView(pill, smooth) {
    if (!pillsBar || !pill) return;
    var left = pill.offsetLeft - (pillsBar.clientWidth - pill.offsetWidth) / 2;
    pillsBar.scrollTo({
      left: Math.max(0, left),
      behavior: smooth && !reducedMotion ? "smooth" : "auto",
    });
  }

  if (pillsBar) {
    arrows.forEach(function (button) {
      button.addEventListener("click", function () {
        // Instant (not smooth) so repeated presses always advance the strip.
        pillsBar.scrollBy({
          left: Number(button.dataset.pillScroll) * pillsBar.clientWidth,
          behavior: "auto",
        });
      });
    });
    pillsBar.addEventListener("scroll", updateArrows, { passive: true });
    window.addEventListener("resize", updateArrows);
    var initial = document.querySelector(".outchart-pills .pillbtn.is-active");
    window.requestAnimationFrame(function () {
      scrollPillIntoView(initial, false);
      updateArrows();
    });
  }

  if ("IntersectionObserver" in window && pills.length && sections.length) {
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          var label = entry.target.getAttribute("data-band-label");
          pills.forEach(function (pill) {
            var isActive = pill.textContent.trim() === label;
            pill.classList.toggle("is-active", isActive);
            if (isActive) scrollPillIntoView(pill, true);
          });
        });
      },
      { rootMargin: "-30% 0px -60% 0px" }
    );
    sections.forEach(function (section) {
      observer.observe(section);
    });
  }
})();
