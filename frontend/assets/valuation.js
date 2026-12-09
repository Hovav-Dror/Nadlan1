(function () {
  "use strict";

  // Non-binding valuation tab. The server picks comparable deals and weights;
  // toggling a deal here recomputes the estimate locally with the same math.
  var state = { data: null, included: {}, addressOptions: null, addressKey: "", addressTimer: null, autoNote: "" };

  function byId(id) { return document.getElementById(id); }

  function escapeHtml(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function shekels(value) {
    if (value == null || !isFinite(value)) return "—";
    if (Math.abs(value) >= 1000000) return (value / 1000000).toLocaleString("he-IL", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " מיליון ₪";
    return Math.round(value).toLocaleString("he-IL") + " ₪";
  }

  function plain(value) { return value == null ? "—" : String(value).replace(/\.0$/, ""); }

  function roundPrice(value) { return Math.round(value / 10000) * 10000; }

  function setState(message, kind) {
    byId("valuation-state").innerHTML = message ? '<div class="notice ' + (kind || "") + '">' + escapeHtml(message) + "</div>" : "";
  }

  function numberValue(id) {
    var raw = byId(id).value.trim();
    return raw === "" ? null : Number(raw);
  }

  function weightedQuantile(values, weights, q) {
    var order = values.map(function (_, i) { return i; }).sort(function (a, b) { return values[a] - values[b]; });
    var total = 0;
    var cumulative = order.map(function (i) { total += weights[i]; return total - weights[i] / 2; });
    var target = q * total;
    var sorted = order.map(function (i) { return values[i]; });
    if (target <= cumulative[0]) return sorted[0];
    for (var k = 1; k < sorted.length; k += 1) {
      if (target <= cumulative[k]) {
        var span = cumulative[k] - cumulative[k - 1];
        return sorted[k - 1] + (span ? (target - cumulative[k - 1]) / span : 0) * (sorted[k] - sorted[k - 1]);
      }
    }
    return sorted[sorted.length - 1];
  }

  function currentEstimate() {
    var area = state.data.subject.area;
    var rows = state.data.comparables.filter(function (row) { return state.included[row.id]; });
    if (rows.length < 3) return null;
    var values = rows.map(function (row) { return row.adjusted_per_m2; });
    var weights = rows.map(function (row) { return row.weight; });
    var mid = weightedQuantile(values, weights, 0.5);
    return {
      price_per_m2: Math.round(mid),
      value: roundPrice(mid * area),
      low: roundPrice(weightedQuantile(values, weights, 0.25) * area),
      high: roundPrice(weightedQuantile(values, weights, 0.75) * area),
      count: rows.length
    };
  }

  function card(label, value, note, extraClass) {
    return '<div class="valuation-card ' + (extraClass || "") + '"><span>' + escapeHtml(label) + "</span><strong>" + escapeHtml(value) + "</strong>" +
      (note ? "<small>" + escapeHtml(note) + "</small>" : "") + "</div>";
  }

  function renderSummary() {
    var data = state.data;
    var changed = data.comparables.some(function (row) { return state.included[row.id] === row.outlier; });
    var estimate = changed ? currentEstimate() : data.estimate;
    if (!estimate) {
      byId("valuation-summary").innerHTML = '<div class="notice warning">יש לסמן לפחות 3 עסקאות כדי לחשב הערכה.</div>';
      return;
    }
    var confidence = data.confidence;
    byId("valuation-summary").innerHTML =
      card("שווי משוער", shekels(estimate.value), "לפי " + estimate.count + " עסקאות" + (changed ? " שבחרת" : ""), "is-main") +
      card("טווח סביר", shekels(estimate.low) + " – " + shekels(estimate.high), "מחצית העסקאות הדומות בטווח הזה") +
      card("מחיר משוער למ״ר", shekels(estimate.price_per_m2), "אחרי התאמה למגמת המחירים") +
      card("אמינות ההערכה", confidence.label, changed ? "לפי הבחירה המקורית" : confidenceNote(confidence), "valuation-confidence-" + confidence.level);
  }

  function confidenceNote(confidence) {
    return confidence.near_deals + " עסקאות קרובות · פיזור " + Math.round(confidence.spread * 100) + "%";
  }

  function renderNotes() {
    var data = state.data;
    var subject = data.subject;
    var place = subject.matched === "building" ? "הנכס אותר: " + (subject.building || subject.street)
      : subject.matched === "street" ? "הרחוב אותר: " + subject.street : "הכתובת לא אותרה";
    var trend = data.city_trend;
    var trendText = "מגמת המחיר למ״ר ביישוב ב־" + trend.years + " השנים האחרונות: " + (trend.change >= 0 ? "+" : "") + Math.round(trend.change * 1000) / 10 + "%.";
    var tiers = data.tiers.map(function (t) { return t.label + " (" + t.count + ")"; }).join(" · ");
    var html = "<p>" + escapeHtml(place) + ". הנתונים מעודכנים עד " + escapeHtml(formatDate(data.data_through)) + ".</p>" +
      "<p>מקור העסקאות: " + escapeHtml(tiers) + (data.comparables_total > data.comparables.length ? ". בטבלה " + data.comparables.length + " העסקאות בעלות המשקל הגבוה מתוך " + data.comparables_total : "") + ".</p>" +
      "<p>" + escapeHtml(trendText) + "</p>";
    if (state.autoNote) html += "<p>" + escapeHtml(state.autoNote) + "</p>";
    (data.warnings || []).forEach(function (warning) { html += '<p class="notice warning">' + escapeHtml(warning) + "</p>"; });
    byId("valuation-notes").innerHTML = html;
  }

  function formatDate(value) {
    var parts = String(value || "").split("-");
    return parts.length === 3 ? parts[2] + "." + parts[1] + "." + parts[0] : value;
  }

  function renderTable() {
    var maxWeight = Math.max.apply(null, state.data.comparables.map(function (row) { return row.weight; }));
    var rows = state.data.comparables.map(function (row) {
      var included = state.included[row.id];
      var weight = Math.max(1, Math.round(row.weight / maxWeight * 5));
      return '<tr class="' + (included ? "" : "is-excluded") + '">' +
        '<td><input type="checkbox" data-valuation-id="' + escapeHtml(row.id) + '"' + (included ? " checked" : "") + ' aria-label="לכלול את העסקה מ־' + escapeHtml(formatDate(row.date)) + '"></td>' +
        "<td>" + escapeHtml(formatDate(row.date)) + "</td>" +
        "<td>" + escapeHtml(row.address || row.gush || "—") + (row.outlier ? ' <span class="valuation-flag">חריגה</span>' : "") + "</td>" +
        "<td>" + escapeHtml(row.tier_label) + "</td>" +
        "<td>" + plain(row.area) + "</td><td>" + plain(row.rooms) + "</td><td>" + plain(row.floor) + "</td><td>" + plain(row.build_year) + "</td>" +
        "<td>" + shekels(row.price) + "</td><td>" + shekels(row.price_per_m2) + "</td><td>" + shekels(row.adjusted_per_m2) + "</td>" +
        '<td title="משקל יחסי בהערכה">' + "●".repeat(weight) + "</td></tr>";
    }).join("");
    byId("valuation-table").innerHTML = "<table><thead><tr><th>בחישוב</th><th>תאריך</th><th>כתובת</th><th>קרבה</th><th>מ״ר</th><th>חדרים</th><th>קומה</th><th>שנת בנייה</th>" +
      "<th>מחיר</th><th>למ״ר</th><th>למ״ר מעודכן</th><th>משקל</th></tr></thead><tbody>" + rows + "</tbody></table>";
  }

  function roomsText(rooms) { return rooms ? plain(rooms) + " חדרים" : "חדרים לא ידועים"; }

  function floorText(option) {
    if (option.floor_min == null) return "";
    return option.floor_min === option.floor_max ? "קומה " + plain(option.floor_min) : "קומות " + plain(option.floor_min) + "–" + plain(option.floor_max);
  }

  function addressKey() { return byId("valuation-city").value + "|" + byId("valuation-address").value.trim(); }

  async function loadAddressOptions() {
    var key = addressKey();
    var address = byId("valuation-address").value.trim();
    if (!byId("valuation-city").value || !/\d/.test(address)) {
      state.addressOptions = null; state.addressKey = ""; byId("valuation-address-options").innerHTML = "";
      return null;
    }
    if (key === state.addressKey && state.addressOptions) return state.addressOptions;
    try {
      var response = await fetch("api/valuation/address-options", {
        method: "POST",
        headers: { "Accept": "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({ city: byId("valuation-city").value, address: address })
      });
      var body = await response.json();
      if (key !== addressKey()) return null;
      state.addressOptions = body.data || { options: [] };
      state.addressKey = key;
      renderAddressOptions();
      return state.addressOptions;
    } catch (error) {
      return null;
    }
  }

  function renderAddressOptions() {
    var data = state.addressOptions;
    var target = byId("valuation-address-options");
    if (!data) { target.innerHTML = ""; return; }
    if (!data.options.length) {
      target.innerHTML = "<p>לא נמצאו עסקאות בכתובת הזו. יש להזין את שטח הדירה.</p>";
      return;
    }
    var area = numberValue("valuation-area");
    var rooms = numberValue("valuation-rooms");
    target.innerHTML = "<p>דירות שנמכרו ב" + escapeHtml(data.building) + ". אפשר לבחור את הדירה הדומה לשלך:</p>" +
      '<div class="valuation-address-choices">' + data.options.map(function (option, index) {
        var pressed = area === option.area && (rooms == null || rooms === option.rooms);
        var details = [floorText(option), option.deals === 1 ? "עסקה אחת" : option.deals + " עסקאות", "אחרונה ב־" + option.last_date.slice(0, 4)].filter(Boolean).join(" · ");
        return '<button type="button" data-address-option="' + index + '" aria-pressed="' + pressed + '">' +
          escapeHtml(roomsText(option.rooms) + " · " + plain(option.area) + " מ״ר") + "<small>" + escapeHtml(details) + "</small></button>";
      }).join("") + "</div>";
  }

  function applyOption(option) {
    byId("valuation-area").value = option.area;
    byId("valuation-rooms").value = option.rooms == null ? "" : option.rooms;
    byId("valuation-kind").value = option.kind || "apartment";
    renderAddressOptions();
  }

  function render() {
    byId("valuation-result").hidden = false;
    renderSummary();
    renderNotes();
    renderTable();
  }

  async function run() {
    state.autoNote = "";
    if (!numberValue("valuation-area")) {
      var found = await loadAddressOptions();
      if (found && found.options.length) {
        applyOption(found.options[0]);
        state.autoNote = "השטח והחדרים נלקחו מהדירה השכיחה בכתובת. אפשר לבחור דירה אחרת מהרשימה.";
      }
    }
    var payload = {
      city: byId("valuation-city").value,
      address: byId("valuation-address").value.trim(),
      area: numberValue("valuation-area"),
      rooms: numberValue("valuation-rooms"),
      floor: numberValue("valuation-floor"),
      build_year: numberValue("valuation-build-year"),
      kind: byId("valuation-kind").value,
      options: {
        years: Number(byId("valuation-years").value),
        size: byId("valuation-size").value,
        scope: byId("valuation-scope").value,
        recency: byId("valuation-recency").value,
        exclude_new: byId("valuation-exclude-new").checked,
        exclude_ground: byId("valuation-exclude-ground").checked
      }
    };
    if (!payload.city) { setState("יש לבחור יישוב.", "warning"); return; }
    if (!payload.area) { setState("יש להזין את שטח הדירה במ״ר, או כתובת עם מספר בית שיש בה עסקאות.", "warning"); byId("valuation-area").focus(); return; }
    var button = byId("run-valuation");
    button.disabled = true;
    setState("מחשב הערכה…", "loading");
    try {
      var response = await fetch("api/valuation", {
        method: "POST",
        headers: { "Accept": "application/json", "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      var body = await response.json().catch(function () { return null; });
      if (!response.ok || !body || !body.data) {
        throw new Error(body && body.warnings && body.warnings.length ? body.warnings.join(" ") : "החישוב נכשל.");
      }
      state.data = body.data;
      state.included = {};
      state.data.comparables.forEach(function (row) { state.included[row.id] = !row.outlier; });
      setState("");
      render();
    } catch (error) {
      byId("valuation-result").hidden = true;
      setState(error.message, "warning");
    } finally {
      button.disabled = false;
    }
  }

  function init() {
    if (!byId("panel-valuation")) return;
    byId("run-valuation").addEventListener("click", run);
    ["valuation-address", "valuation-area", "valuation-rooms", "valuation-floor", "valuation-build-year"].forEach(function (id) {
      byId(id).addEventListener("keydown", function (event) { if (event.key === "Enter") run(); });
    });
    byId("valuation-options").addEventListener("change", function () { if (state.data) run(); });
    var scheduleOptions = function () {
      clearTimeout(state.addressTimer);
      state.addressTimer = setTimeout(loadAddressOptions, 600);
    };
    byId("valuation-address").addEventListener("input", scheduleOptions);
    byId("valuation-city").addEventListener("change", scheduleOptions);
    ["valuation-area", "valuation-rooms"].forEach(function (id) { byId(id).addEventListener("input", renderAddressOptions); });
    byId("valuation-address-options").addEventListener("click", function (event) {
      var button = event.target.closest("[data-address-option]");
      if (!button || !state.addressOptions) return;
      applyOption(state.addressOptions.options[Number(button.getAttribute("data-address-option"))]);
      run();
    });
    byId("valuation-table").addEventListener("change", function (event) {
      var id = event.target.getAttribute("data-valuation-id");
      if (!id || !state.data) return;
      state.included[id] = event.target.checked;
      event.target.closest("tr").classList.toggle("is-excluded", !event.target.checked);
      renderSummary();
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
