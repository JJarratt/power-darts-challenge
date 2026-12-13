/* Score pad for any game in the registry. */
(function () {
  "use strict";

  var root = document.getElementById("play-root");
  if (!root) return;

  var config = JSON.parse(root.dataset.config);
  var initial = [];
  try {
    initial = JSON.parse(root.dataset.initial || "[]");
  } catch (err) {
    initial = [];
  }
  var sessionId = root.dataset.sessionId ? Number(root.dataset.sessionId) : null;
  var saveUrl = root.dataset.saveUrl;
  var backUrl = root.dataset.backUrl;
  var mode = root.dataset.mode;
  var gameSlug = root.dataset.game;
  var week = root.dataset.week ? Number(root.dataset.week) : null;
  var variant = root.dataset.variant || "";
  var pbByVariant = {};
  try {
    pbByVariant = JSON.parse(root.dataset.pb || "{}");
  } catch (err) {
    pbByVariant = {};
  }

  var TOTAL = config.visits;
  var START = config.startPoints || 0;
  var IS_BOBS = config.scoring === "bobs27";
  var IS_CRICKET = config.pad === "cricket";
  var OPEN = !!config.openEnded;
  var MISS_VALUE = 0;
  if (config.dartOptions && config.dartOptions.length) {
    config.dartOptions.forEach(function (option) {
      if (option.value === 0) MISS_VALUE = 0;
    });
  }
  // Dart games normally count darts matching the bonus dart as the secondary
  // stat. Open-ended bull practice scores 25 and 50, so only bulls (the
  // highest dart value) count.
  var SECONDARY_VALUE = config.bonusDartValue;
  if (OPEN && config.dartOptions && config.dartOptions.length) {
    SECONDARY_VALUE = Math.max.apply(
      null,
      config.dartOptions.map(function (option) {
        return option.value;
      }),
    );
  }
  var initialVisits = new Array(TOTAL).fill(null);
  initial.slice(0, TOTAL).forEach(function (value, index) {
    initialVisits[index] = value;
  });
  var visits = initialVisits.slice();
  var cursor = isBusted() ? bustIndex() : firstEmpty(0);
  var pending = null;
  var saving = false;
  var allowLeave = false;

  var $ = function (id) {
    return document.getElementById(id);
  };

  function filled(value) {
    return value !== null && value !== undefined;
  }

  function firstEmpty(start) {
    for (var i = start || 0; i < TOTAL; i += 1) {
      if (!filled(visits[i])) return i;
    }
    return TOTAL - 1;
  }

  function isNegativeVariant() {
    return IS_BOBS && variant === "negative";
  }

  function pointsFor(index, choice) {
    if (Array.isArray(config.pointsByVisit) && config.pointsByVisit[index]) {
      var value = config.pointsByVisit[index][String(choice)];
      return typeof value === "number" ? value : 0;
    }
    var fallback = config.points[String(choice)];
    return typeof fallback === "number" ? fallback : 0;
  }

  function secondaryFor(index, choice) {
    if (Array.isArray(config.secondaryByVisit) && config.secondaryByVisit[index]) {
      var value = config.secondaryByVisit[index][String(choice)];
      return typeof value === "number" ? value : 0;
    }
    var fallback = config.secondary[String(choice)];
    return typeof fallback === "number" ? fallback : 0;
  }

  function visitScore(value, index) {
    if (IS_CRICKET) {
      var cricketPoints = 0;
      var hits = 0;
      value.forEach(function (dart) {
        if (!filled(dart)) return;
        cricketPoints += pointsFor(index, dart);
        if (dart > 0) hits += 1;
      });
      return { points: cricketPoints, secondary: hits };
    }
    if (config.entry === "darts") {
      var points = value.reduce(function (sum, dart) {
        return sum + (filled(dart) ? dart : 0);
      }, 0);
      var allBonus =
        config.bonusPoints &&
        value.every(function (dart) {
          return dart === config.bonusDartValue;
        });
      if (allBonus) points += config.bonusPoints;
      var secondary = value.filter(function (dart) {
        return dart === SECONDARY_VALUE;
      }).length;
      return { points: points, secondary: secondary };
    }
    return {
      points: pointsFor(index, value),
      secondary: secondaryFor(index, value),
    };
  }

  function totalScore() {
    var points = START;
    var secondary = 0;
    visits.forEach(function (value, index) {
      if (!filled(value)) return;
      var score = visitScore(value, index);
      points += score.points;
      secondary += score.secondary;
    });
    return { points: points, secondary: secondary };
  }

  function bustIndex() {
    if (OPEN) {
      for (var i = 0; i < TOTAL; i += 1) {
        if (!filled(visits[i])) break;
        if (isMissRound(visits[i])) return i;
      }
      return -1;
    }
    if (!IS_BOBS || isNegativeVariant()) return -1;
    var total = START;
    for (var j = 0; j < TOTAL; j += 1) {
      if (!filled(visits[j])) break;
      total += visitScore(visits[j], j).points;
      if (total <= 0) return j;
    }
    return -1;
  }

  function isMissRound(value) {
    return (
      Array.isArray(value) &&
      value.length === 3 &&
      value.every(function (dart) {
        return filled(dart) && dart === 0;
      })
    );
  }

  function filledPrefix() {
    var count = 0;
    for (var i = 0; i < TOTAL; i += 1) {
      if (!filled(visits[i])) break;
      count += 1;
    }
    return count;
  }

  function isBusted() {
    return bustIndex() >= 0;
  }

  function isComplete() {
    if (OPEN) return isBusted();
    if (isBusted()) return true;
    for (var i = 0; i < TOTAL; i += 1) {
      if (!filled(visits[i])) return false;
    }
    return true;
  }

  function completedVisits() {
    var out = [];
    for (var i = 0; i < TOTAL; i += 1) {
      if (!filled(visits[i])) break;
      out.push(visits[i]);
    }
    return out;
  }

  function optionFor(value) {
    return config.dartOptions.find(function (o) {
      return o.value === value;
    });
  }

  function signed(value) {
    if (value > 0) return "+" + value;
    if (value < 0) return "−" + Math.abs(value);
    return "0";
  }

  function scoreUnitSuffix(value) {
    if (config.scoreUnit === "marks") {
      return Math.abs(value) === 1 ? " mark" : " marks";
    }
    return " pts";
  }

  function cricketDartLabel(code, index) {
    if (!filled(code) || code === 0) return "Miss";
    var target = config.targets[index];
    if (target === "Bull") return code === 2 ? "50" : "25";
    if (code === 2) return "D" + target;
    if (code === 3) return "T" + target;
    return String(target);
  }

  function inputLabel(value, index) {
    if (IS_CRICKET) {
      return value
        .map(function (dart) {
          return cricketDartLabel(dart, index);
        })
        .join(" · ");
    }
    if (config.entry === "darts") {
      var labels = value
        .filter(filled)
        .map(function (dart) {
          var option = optionFor(dart);
          return option ? option.short : String(dart);
        })
        .join(" · ");
      return labels || "Miss · Miss · Miss";
    }
    return config.choiceLabels[String(value)] || String(value);
  }

  function dartsForInput() {
    if (Array.isArray(pending)) return pending.slice();
    var stored = visits[cursor];
    return Array.isArray(stored) ? stored.slice() : [null, null, null];
  }

  function ensurePendingDarts() {
    if (!Array.isArray(pending)) {
      pending = dartsForInput();
    }
    return pending;
  }

  function addCricketDart(code) {
    if (isBusted()) return;
    var darts = ensurePendingDarts();
    for (var i = 0; i < 3; i += 1) {
      if (!filled(darts[i])) {
        darts[i] = code;
        renderInput();
        return;
      }
    }
  }

  function buildDartSlots(current, locked) {
    var slots = document.createElement("div");
    slots.className = "dart-slots";

    for (var i = 0; i < 3; i += 1) {
      (function (dartIndex) {
        var value = current[dartIndex];
        var hasValue = filled(value);
        var slot = document.createElement("button");
        slot.type = "button";
        slot.className = "dart-slot" + (hasValue ? " is-filled" : "");
        slot.disabled = !hasValue || locked;
        var option = hasValue && !IS_CRICKET ? optionFor(value) : null;
        var text = hasValue
          ? IS_CRICKET
            ? cricketDartLabel(value, cursor)
            : option
              ? option.short
              : "—"
          : "—";
        slot.innerHTML =
          '<span class="slot-index">' +
          (IS_CRICKET ? String(dartIndex + 1) : "D" + (dartIndex + 1)) +
          '</span> <span class="slot-value">' +
          text +
          "</span>" +
          (hasValue ? '<span class="sr-only">, clear dart</span>' : "");
        if (hasValue && !locked) {
          slot.addEventListener("click", function () {
            var darts = ensurePendingDarts();
            darts[dartIndex] = null;
            renderInput();
          });
        }
        slots.appendChild(slot);
      })(i);
    }

    return slots;
  }

  function renderDots() {
    var wrap = $("visit-dots");
    if (!wrap) return;
    wrap.innerHTML = "";
    var shown = TOTAL;
    if (OPEN) {
      shown = Math.min(
        TOTAL,
        Math.max(cursor + 1, filledPrefix() + (isBusted() ? 0 : 1)),
      );
    }
    for (var i = 0; i < shown; i += 1) {
      var dot = document.createElement("button");
      dot.type = "button";
      dot.className = "visit-dot";
      if (filled(visits[i])) dot.classList.add("is-done");
      if (i === cursor) dot.classList.add("is-current");
      dot.setAttribute("aria-label", config.visitNoun + " " + (i + 1));
      if (OPEN) dot.setAttribute("aria-disabled", "true");
      dot.dataset.index = String(i);
      wrap.appendChild(dot);
    }
  }

  function renderChoices() {
    var area = $("input-area");
    area.innerHTML = "";

    var grid = document.createElement("div");
    grid.className = "choice-grid" + (config.choices.length === 4 ? " cols-4" : "");

    var current = visits[cursor];
    var active = pending !== null ? pending : current;
    var locked = isBusted();

    config.choices.forEach(function (choice) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "choice-btn";
      button.dataset.value = String(choice);
      button.setAttribute("aria-pressed", String(active === choice));
      if (active === choice) button.classList.add("is-selected");
      button.disabled = locked;

      var points = pointsFor(cursor, choice);
      var name = config.choiceLabels[String(choice)] || String(choice);
      button.innerHTML =
        '<span class="choice-points ' +
        (points < 0 ? "is-negative" : "") +
        '">' +
        (points === 0 ? "0 pts" : signed(points) + " pts") +
        '</span><span class="choice-name">' +
        name +
        "</span>";

      button.addEventListener("click", function () {
        if (isBusted()) return;
        pending = choice;
        renderInput();
      });
      grid.appendChild(button);
    });

    area.appendChild(grid);
  }

  function renderDarts() {
    var area = $("input-area");
    area.innerHTML = "";

    var current = dartsForInput();
    var full = current.every(filled);
    var locked = isBusted();

    var slots = buildDartSlots(current, locked);

    var lastFilled = -1;
    for (var j = 2; j >= 0; j -= 1) {
      if (filled(current[j])) {
        lastFilled = j;
        break;
      }
    }

    var choices = document.createElement("div");
    choices.className = "dart-choices";

    config.dartOptions.forEach(function (option) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "dart-btn";
      button.dataset.value = String(option.value);
      button.disabled = full || locked;
      if (lastFilled >= 0 && current[lastFilled] === option.value) {
        button.classList.add("is-selected");
      }
      button.innerHTML =
        '<span class="opt-long">' +
        option.label +
        '</span><span class="opt-short">' +
        (option.short || option.label) +
        "</span>";
      button.addEventListener("click", function () {
        var darts = ensurePendingDarts();
        for (var k = 0; k < 3; k += 1) {
          if (!filled(darts[k])) {
            darts[k] = option.value;
            renderInput();
            return;
          }
        }
      });
      choices.appendChild(button);
    });

    area.appendChild(slots);
    area.appendChild(choices);
  }

  function renderCricket() {
    var area = $("input-area");
    area.innerHTML = "";

    var current = dartsForInput();
    var full = current.every(filled);
    var locked = isBusted();
    var isBull = config.targets[cursor] === "Bull";

    area.appendChild(buildDartSlots(current, locked));

    // One row per round: D on the left, the target in the middle, T on the
    // right. The bull has no treble, so its row is D (2 marks) · B (1 mark) and the
    // third cell is left blank to keep the layout steady.
    var keys = isBull
      ? [
          { label: "D", code: 2 },
          { label: "B", code: 1 },
          null,
        ]
      : [
          { label: "D", code: 2 },
          { label: String(config.targets[cursor]), code: 1, middle: true },
          { label: "T", code: 3 },
        ];

    var pad = document.createElement("div");
    pad.className = "cricket-pad";

    keys.forEach(function (key) {
      if (!key) {
        var blank = document.createElement("span");
        blank.className = "cricket-key is-blank";
        blank.setAttribute("aria-hidden", "true");
        pad.appendChild(blank);
        return;
      }

      var points = pointsFor(cursor, key.code);
      var button = document.createElement("button");
      button.type = "button";
      button.className = "cricket-key" + (key.middle ? " is-middle" : "");
      button.disabled = full || locked;
      button.setAttribute(
        "aria-label",
        key.label + ", scores " + points + scoreUnitSuffix(points) + ", fills the next dart",
      );
      button.innerHTML =
        '<span class="ck-label">' +
        key.label +
        '</span><span class="ck-points">' +
        points +
        scoreUnitSuffix(points) +
        "</span>";
      button.addEventListener("click", function () {
        addCricketDart(key.code);
      });
      pad.appendChild(button);
    });

    area.appendChild(pad);
  }

  function renderInput() {
    renderDots();

    var target = $("target");
    if (target) {
      var targetText = config.targets[cursor] || config.name;
      target.textContent = targetText;
      target.dataset.text = targetText;
    }

    var step = $("visit-step");
    if (step) {
      step.textContent = OPEN
        ? config.visitNoun + " " + (cursor + 1)
        : config.visitNoun +
          " " +
          Math.min(cursor + 1, TOTAL) +
          " of " +
          TOTAL;
    }

    var meta = $("target-meta");
    if (meta) {
      if (IS_BOBS) {
        var hit = pointsFor(cursor, 1);
        meta.textContent = sizesMessage(hit);
      } else if (IS_CRICKET) {
        var roundMax = 0;
        Object.keys(config.pointsByVisit[cursor] || {}).forEach(function (key) {
          var value = config.pointsByVisit[cursor][key];
          if (typeof value === "number" && value > roundMax) roundMax = value;
        });
        meta.textContent =
          roundMax * 3 + scoreUnitSuffix(roundMax * 3) + " available this round";
      } else if (OPEN) {
        meta.textContent = isBusted()
          ? "Game over"
          : "Keep hitting to continue";
      } else if (config.maxPoints) {
        meta.textContent = config.maxPoints + " pts available";
      }
    }

    if (IS_CRICKET) renderCricket();
    else if (config.entry === "darts") renderDarts();
    else renderChoices();

    var record = $("record-btn");
    if (record) record.disabled = isBusted();

    var preview = $("visit-preview");
    if (preview) {
      var value;
      if (config.entry === "darts") {
        value = dartsForInput();
        if (!value.some(filled)) value = null;
      } else {
        value =
          pending !== null
            ? pending
            : filled(visits[cursor])
              ? visits[cursor]
              : null;
      }
      if (filled(value)) {
        var label = inputLabel(value, cursor);
        var score = visitScore(value, cursor);
        var suffix = " · " + signed(score.points) + scoreUnitSuffix(score.points);
        if (
          config.entry === "darts" &&
          Array.isArray(value) &&
          value.length === 3 &&
          value.every(filled)
        ) {
          suffix += " · press Enter";
        }
        preview.textContent = label + suffix;
      } else if (isBusted()) {
        preview.textContent = "Bust — save this attempt.";
      } else if (IS_CRICKET) {
        preview.textContent =
          config.targets[cursor] === "Bull"
            ? "Tap D (2 marks) or B (1 mark) for each dart, then press Enter."
            : "Tap D, the target or T for each dart, then press Enter.";
      } else if (config.entry === "darts") {
        preview.textContent = "Pick darts, or press Enter for Miss · Miss · Miss.";
      } else {
        preview.textContent = "Pick a result, or press Enter for Miss.";
      }
    }
  }

  function sizesMessage(hit) {
    if (!hit) return config.name;
    return "Hit: " + signed(hit) + " pts · Miss: " + signed(-hit) + " pts";
  }

  function renderScore(bump, delta) {
    var total = totalScore();
    var live = $("live-score");
    if (live) {
      var liveValue = live.querySelector(".live-score-value");
      if (liveValue) liveValue.textContent = String(total.points);
      live.dataset.text = String(total.points);
      live.classList.toggle("is-negative", total.points < 0);
      live.classList.toggle("is-busted", IS_BOBS && total.points <= 0);
      if (bump) {
        live.classList.remove("score-bump");
        void live.offsetWidth;
        live.classList.add("score-bump");
      }
    }
    var secondary = $("live-secondary");
    if (secondary) {
      secondary.textContent =
        total.secondary + " " + config.secondaryLabel.toLowerCase();
    }
    var count = $("visit-count");
    if (count) {
      var done = visits.filter(filled).length;
      count.textContent = OPEN ? String(done) : done + "/" + TOTAL;
    }
    var save = $("save-btn");
    if (save) save.disabled = !isComplete() || saving;

    if (bump && typeof delta === "number" && delta !== 0) {
      popScore(delta);
    }
  }

  function renderLog() {
    var log = $("visit-log");
    if (!log) return;
    log.innerHTML = "";
    for (var i = 0; i < TOTAL; i += 1) {
      var value = visits[i];
      if (!filled(value)) continue;
      var score = visitScore(value, i);
      var li = document.createElement("li");
      li.innerHTML =
        '<span class="vl-target">' +
        (config.targets[i] || "V" + (i + 1)) +
        '</span><span class="vl-input">' +
        inputLabel(value, i) +
        '</span><span class="vl-points ' +
        (score.points < 0 ? "is-negative" : "") +
        '">' +
        signed(score.points) +
        "</span>";
      log.appendChild(li);
    }
  }

  function renderAll(bump, delta) {
    renderInput();
    renderScore(bump, delta);
    renderLog();
  }

  function nextCursor() {
    for (var i = cursor + 1; i < TOTAL; i += 1) {
      if (!filled(visits[i])) return i;
    }
    for (var j = 0; j < TOTAL; j += 1) {
      if (!filled(visits[j])) return j;
    }
    return TOTAL - 1;
  }

  function recordVisit() {
    if (saving) return;
    if (isBusted()) {
      window.pdcToast(OPEN ? "Game over — save your attempt." : "Bust — save this attempt.");
      var saveButton = $("save-btn");
      if (saveButton && !saveButton.disabled) saveButton.focus();
      return;
    }

    var value;
    if (config.entry === "darts") {
      var darts = dartsForInput();
      for (var i = 0; i < darts.length; i += 1) {
        if (!filled(darts[i])) darts[i] = MISS_VALUE;
      }
      value = darts.slice(0, 3);
    } else if (pending !== null && pending !== undefined) {
      value = pending;
    } else if (filled(visits[cursor])) {
      value = visits[cursor];
    } else {
      value = 0;
    }

    var delta = visitScore(value, cursor).points;
    visits[cursor] = value;
    pending = null;

    if (isBusted()) {
      cursor = bustIndex();
      renderAll(true, delta);
      window.pdcToast(OPEN ? "Game over — save your attempt." : "Bust — your attempt ends here. Save it.");
      var button = $("save-btn");
      if (button && !button.disabled) button.focus();
      return;
    }

    var wasComplete = false;
    for (var k = 0; k < TOTAL; k += 1) {
      if (!filled(visits[k])) {
        wasComplete = true;
        break;
      }
    }

    cursor = nextCursor();
    renderAll(true, delta);

    if (!wasComplete && isComplete()) {
      window.pdcToast("All rounds recorded — save your attempt.");
      var save = $("save-btn");
      if (save) save.focus();
    }
  }

  function undo() {
    var index = -1;
    for (var i = TOTAL - 1; i >= 0; i -= 1) {
      if (filled(visits[i])) {
        index = i;
        break;
      }
    }
    if (index === -1) {
      window.pdcToast("Nothing to undo.");
      return;
    }
    visits[index] = null;
    cursor = index;
    pending = null;
    renderAll(false);
  }

  function removeLastDart() {
    var darts = ensurePendingDarts();
    for (var i = 2; i >= 0; i -= 1) {
      if (filled(darts[i])) {
        darts[i] = null;
        renderInput();
        return true;
      }
    }
    return false;
  }

  function reset() {
    if (!window.confirm("Clear every round in this attempt?")) return;
    visits = new Array(TOTAL).fill(null);
    cursor = 0;
    pending = null;
    renderAll(false);
  }

  /* -- Score pop -------------------------------------------------------- */
  function popScore(delta) {
    var live = $("live-score");
    if (!live) return;
    var anchor = live.querySelector(".live-score-value") || live;
    var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduced) return;
    var span = document.createElement("span");
    span.className = "score-pop" + (delta < 0 ? " is-negative" : "");
    span.setAttribute("aria-hidden", "true");
    span.textContent = signed(delta);
    anchor.appendChild(span);
    window.setTimeout(function () {
      if (span.parentNode) span.parentNode.removeChild(span);
    }, 900);
  }

  /* -- Personal best celebration ---------------------------------------- */
  function showPersonalBest(pb, redirectUrl) {
    var overlay = $("pb-overlay");
    var score = $("pb-overlay-score");
    var note = $("pb-overlay-note");
    var reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (score) {
      score.textContent =
        pb.points + (pb.max ? " / " + pb.max : "");
    }
    if (note) {
      note.textContent = pb.first
        ? "First score saved."
        : "Previous best: " + pb.previous + ".";
    }
    if (overlay) {
      overlay.hidden = false;
      overlay.classList.add("is-visible");
      if (!reduced) {
        for (var i = 0; i < 28; i += 1) {
          var bit = document.createElement("span");
          bit.className = "confetti";
          bit.style.left = Math.random() * 100 + "%";
          bit.style.animationDelay = Math.random() * 0.5 + "s";
          bit.style.background = ["#FF79C6", "#BD93F9", "#8BE9FD", "#50FA7B", "#FFB86C", "#F1FA8C"][
            i % 6
          ];
          overlay.appendChild(bit);
        }
      }
    }
    window.setTimeout(function () {
      allowLeave = true;
      window.location.href = redirectUrl;
    }, reduced ? 650 : 1650);
  }

  function save() {
    if (saving) return;
    if (!isComplete()) {
      window.pdcToast("Finish the attempt before saving.", true);
      return;
    }
    saving = true;
    var saveButton = $("save-btn");
    if (saveButton) saveButton.disabled = true;

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var payload = {
      mode: mode,
      game_slug: gameSlug,
      variant: variant,
      visits: completedVisits(),
      session_id: sessionId,
    };
    if (mode === "challenge") payload.week = week;
    var dartSetSelect = $("dart-set-select");
    if (dartSetSelect) payload.dart_set_id = Number(dartSetSelect.value) || null;

    fetch(saveUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfMeta ? csrfMeta.content : "",
      },
      body: JSON.stringify(payload),
    })
      .then(function (response) {
        return response.json().then(function (body) {
          return { ok: response.ok, body: body };
        });
      })
      .then(function (result) {
        if (!result.ok || !result.body.ok) {
          throw new Error((result.body && result.body.error) || "Could not save.");
        }
        var redirectUrl = result.body.redirect || backUrl;
        if (result.body.pb && result.body.pb.is_pb) {
          allowLeave = true;
          showPersonalBest(result.body.pb, redirectUrl);
        } else {
          allowLeave = true;
          window.location.href = redirectUrl;
        }
      })
      .catch(function (error) {
        saving = false;
        if (saveButton) saveButton.disabled = !isComplete();
        window.pdcToast(error.message || "Could not save. Check your connection.", true);
      });
  }

  /* -- Variant toggle --------------------------------------------------- */
  function updateVariantUi() {
    var pbValue = $("pb-value");
    if (pbValue) {
      var best = pbByVariant[variant];
      if (typeof best !== "number") best = 0;
      pbValue.innerHTML =
        String(best) + (config.maxPoints ? "<small>/" + config.maxPoints + "</small>" : "");
    }
    var note = $("variant-note");
    if (note) {
      var found = (config.variants || []).find(function (item) {
        return item.key === variant;
      });
      note.textContent = found ? found.description : "";
    }
  }

  function setVariant(next) {
    if (next === variant) return;
    var hasProgress = visits.some(filled);
    if (hasProgress && !window.confirm("Switching variant will clear this attempt. Continue?")) {
      return;
    }
    variant = next;
    root.dataset.variant = variant;
    visits = new Array(TOTAL).fill(null);
    cursor = 0;
    pending = null;
    saving = false;
    var buttons = document.querySelectorAll("#variant-toggle .mode-btn");
    Array.prototype.forEach.call(buttons, function (button) {
      var active = button.dataset.variant === variant;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", String(active));
    });
    updateVariantUi();
    renderAll(false);
  }

  /* -- Unsaved progress guard ------------------------------------------- */
  function hasPendingInput() {
    if (config.entry === "darts") {
      if (!Array.isArray(pending)) return false;
      var stored = visits[cursor];
      var base = Array.isArray(stored) ? stored : [null, null, null];
      return JSON.stringify(pending) !== JSON.stringify(base);
    }
    return pending !== null && pending !== undefined;
  }

  function isDirty() {
    if (saving || allowLeave) return false;
    if (hasPendingInput()) return true;
    for (var i = 0; i < TOTAL; i += 1) {
      var now = visits[i];
      var then = initialVisits[i];
      var nowEmpty = !filled(now);
      var thenEmpty = !filled(then);
      if (nowEmpty && thenEmpty) continue;
      if (nowEmpty !== thenEmpty) return true;
      if (JSON.stringify(now) !== JSON.stringify(then)) return true;
    }
    return false;
  }

  window.addEventListener("beforeunload", function (event) {
    if (!isDirty()) return;
    event.preventDefault();
    event.returnValue = "";
  });

  document.addEventListener(
    "click",
    function (event) {
      if (!isDirty()) return;
      var link = event.target.closest("a[href]");
      if (!link) return;
      if (link.hasAttribute("download")) return;
      if (link.target && link.target !== "_self") return;
      var url;
      try {
        url = new URL(link.href, window.location.href);
      } catch (err) {
        return;
      }
      if (url.origin !== window.location.origin) return;
      var samePage =
        url.pathname === window.location.pathname &&
        url.search === window.location.search;
      if (samePage && url.hash) return;
      if (window.confirm("Are you sure? Progress toward the current attempt will be lost.")) {
        return;
      }
      event.preventDefault();
      event.stopImmediatePropagation();
    },
    true,
  );

  /* -- Events ----------------------------------------------------------- */
  document.addEventListener("click", function (event) {
    var dot = event.target.closest(".visit-dot");
    if (!dot) return;
    if (OPEN) return;
    cursor = Number(dot.dataset.index);
    pending = null;
    renderInput();
  });

  var recordBtn = $("record-btn");
  if (recordBtn) recordBtn.addEventListener("click", recordVisit);
  var undoBtn = $("undo-btn");
  if (undoBtn) undoBtn.addEventListener("click", undo);
  var resetBtn = $("reset-btn");
  if (resetBtn) resetBtn.addEventListener("click", reset);
  var saveBtn = $("save-btn");
  if (saveBtn) saveBtn.addEventListener("click", save);

  var variantToggle = $("variant-toggle");
  if (variantToggle) {
    variantToggle.addEventListener("click", function (event) {
      var button = event.target.closest(".mode-btn");
      if (!button) return;
      setVariant(button.dataset.variant);
    });
  }

  document.addEventListener("keydown", function (event) {
    if (event.target.matches("input, textarea, select")) return;
    if (event.target.closest("button, a")) return;
    if (event.key === "Enter") {
      event.preventDefault();
      recordVisit();
    } else if (event.key === "Backspace") {
      event.preventDefault();
      if (config.entry === "darts" && hasPendingInput()) {
        removeLastDart();
      } else {
        undo();
      }
    } else if (IS_CRICKET && /^[dt]$/i.test(event.key)) {
      event.preventDefault();
      var cricketCode = event.key.toLowerCase() === "d" ? 2 : 3;
      if (cricketCode === 3 && config.targets[cursor] === "Bull") return;
      addCricketDart(cricketCode);
    } else if (/^[1-9]$/.test(event.key) && config.entry !== "darts") {
      var index = Number(event.key) - 1;
      if (index < config.choices.length) {
        pending = config.choices[index];
        renderInput();
      }
    }
  });

  updateVariantUi();
  renderAll(false);
})();
