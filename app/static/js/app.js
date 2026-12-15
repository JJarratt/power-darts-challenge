/* Power Darts Challenge — shared front-end behaviour. */
(function () {
  "use strict";

  /* -- Toast ------------------------------------------------------------ */
  var toastEl = null;
  var toastTimer = null;

  window.pdcToast = function (message, isError) {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "toast";
      toastEl.setAttribute("role", "status");
      document.body.appendChild(toastEl);
    }
    toastEl.textContent = message;
    toastEl.classList.toggle("is-error", Boolean(isError));
    toastEl.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.classList.remove("is-visible");
    }, 3200);
  };

  /* -- Offline banner --------------------------------------------------- */
  function updateOnlineState() {
    var banner = document.getElementById("offline-banner");
    if (!banner) return;
    banner.hidden = navigator.onLine;
  }
  window.addEventListener("online", updateOnlineState);
  window.addEventListener("offline", updateOnlineState);
  updateOnlineState();

  /* -- Install prompt --------------------------------------------------- */
  var deferredPrompt = null;
  var installBtn = document.getElementById("install-btn");

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    deferredPrompt = event;
    if (installBtn) installBtn.hidden = false;
  });

  if (installBtn) {
    installBtn.addEventListener("click", function () {
      if (!deferredPrompt) return;
      deferredPrompt.prompt();
      deferredPrompt.userChoice.finally(function () {
        deferredPrompt = null;
        installBtn.hidden = true;
      });
    });
  }

  window.addEventListener("appinstalled", function () {
    deferredPrompt = null;
    if (installBtn) installBtn.hidden = true;
  });

  /* -- Confirm destructive forms --------------------------------------- */
  document.addEventListener("submit", function (event) {
    var form = event.target.closest("form[data-confirm]");
    if (!form) return;
    if (!window.confirm(form.getAttribute("data-confirm"))) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  });

  /* -- Auto-submit filters ---------------------------------------------- */
  document.addEventListener("change", function (event) {
    var select = event.target.closest("select[data-auto-submit]");
    if (!select || !select.form) return;
    if (typeof select.form.requestSubmit === "function") {
      select.form.requestSubmit();
    } else {
      select.form.submit();
    }
  });

  /* -- Copy buttons ----------------------------------------------------- */
  document.addEventListener("click", function (event) {
    var trigger = event.target.closest("[data-copy-target]");
    if (!trigger) return;
    var input = document.querySelector(trigger.getAttribute("data-copy-target"));
    if (!input) return;
    var value = input.value || input.textContent || "";
    var done = function () {
      window.pdcToast("Invite link copied.");
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done).catch(function () {
        input.select();
        document.execCommand("copy");
        done();
      });
    } else {
      input.select();
      document.execCommand("copy");
      done();
    }
  });

  /* -- Fullscreen ------------------------------------------------------- */
  var fullscreenBtn = document.getElementById("fullscreen-btn");
  if (fullscreenBtn && document.fullscreenEnabled) {
    fullscreenBtn.hidden = false;
    var syncFullscreen = function () {
      var active = Boolean(document.fullscreenElement);
      fullscreenBtn.setAttribute("aria-pressed", String(active));
      fullscreenBtn.setAttribute("aria-label", active ? "Exit fullscreen" : "Enter fullscreen");
      fullscreenBtn.classList.toggle("is-active", active);
    };
    fullscreenBtn.addEventListener("click", function () {
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(function () {});
      } else {
        document.documentElement.requestFullscreen().catch(function () {});
      }
    });
    document.addEventListener("fullscreenchange", syncFullscreen);
    syncFullscreen();
  }

  /* -- Auto-hide header on small screens -------------------------------- */
  var header = document.querySelector(".site-header");
  var headerMedia = window.matchMedia("(max-width: 720px)");
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  var headerRoot = document.documentElement;

  function setHeaderHidden(hidden) {
    if (!header) return;
    header.classList.toggle("is-hidden", hidden);
    headerRoot.classList.toggle(
      "site-header-hidden",
      hidden && headerMedia.matches
    );
  }

  function updateHeaderHeight() {
    if (!header) return;
    if (headerMedia.matches) {
      headerRoot.style.setProperty(
        "--site-header-height",
        header.getBoundingClientRect().height + "px"
      );
    } else {
      headerRoot.style.removeProperty("--site-header-height");
      headerRoot.classList.remove("site-header-hidden");
    }
  }

  if (header && reduceMotion.matches) setHeaderHidden(false);
  var lastScrollY = window.scrollY;
  var scrollTicking = false;

  function updateHeaderOnScroll() {
    scrollTicking = false;
    if (!header) return;
    if (!headerMedia.matches) {
      setHeaderHidden(false);
      return;
    }
    if (reduceMotion.matches) {
      setHeaderHidden(false);
      lastScrollY = window.scrollY;
      return;
    }
    var y = Math.max(0, window.scrollY);
    var delta = y - lastScrollY;
    if (y < 90) {
      setHeaderHidden(false);
    } else if (delta > 8) {
      setHeaderHidden(true);
    } else if (delta < -8) {
      setHeaderHidden(false);
    }
    lastScrollY = y;
  }

  if (header) {
    updateHeaderHeight();
    window.addEventListener("resize", updateHeaderHeight, { passive: true });
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(updateHeaderHeight);
    }
    window.addEventListener(
      "scroll",
      function () {
        if (scrollTicking) return;
        scrollTicking = true;
        window.requestAnimationFrame(updateHeaderOnScroll);
      },
      { passive: true }
    );
    header.addEventListener("focusin", function () {
      setHeaderHidden(false);
    });
    var onHeaderMediaChange = function () {
      if (!headerMedia.matches) setHeaderHidden(false);
      updateHeaderHeight();
      lastScrollY = window.scrollY;
    };
    if (headerMedia.addEventListener) {
      headerMedia.addEventListener("change", onHeaderMediaChange);
    } else if (headerMedia.addListener) {
      headerMedia.addListener(onHeaderMediaChange);
    }
    if (headerMedia.matches) {
      var activeLink = header.querySelector(".nav a.is-active");
      if (activeLink) {
        activeLink.scrollIntoView({ block: "nearest", inline: "center" });
      }
    }
  }

  /* -- Service worker --------------------------------------------------- */
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {
        /* offline support is a bonus; ignore failures */
      });
    });
  }
})();
