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

  var pills = document.querySelectorAll(".outchart-pills .pillbtn");
  var sections = document.querySelectorAll(".outchart-band");
  if ("IntersectionObserver" in window && pills.length && sections.length) {
    var observer = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          if (!entry.isIntersecting) return;
          var label = entry.target.getAttribute("data-band-label");
          pills.forEach(function (pill) {
            pill.classList.toggle("is-active", pill.textContent.trim() === label);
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
