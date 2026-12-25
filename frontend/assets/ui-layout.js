(function () {
  "use strict";

  // Move the original controls so the application keeps its event handlers and IDs.
  function disclosure(label, className) {
    var details = document.createElement("details");
    details.className = "ui-disclosure " + (className || "");
    var summary = document.createElement("summary");
    summary.textContent = label;
    details.appendChild(summary);
    return details;
  }

  // Keep common room counts visible when the filters are open.
  function isCommonRoom(value) {
    var room = Number(value);
    return Number.isFinite(room) && room >= 1 && room <= 6 && Number.isInteger(room * 2);
  }

  function decorateRoomChips(target, select) {
    if (!target || !select) return;
    var options = Array.from(select.options).filter(function (option) { return option.value; });
    var buttons = Array.from(target.children).filter(function (node) { return node.matches("button.filter-chip"); });
    if (buttons.length !== options.length) return;
    var extra = disclosure("ערכים נוספים", "ui-extra-rooms");
    var grid = document.createElement("div");
    grid.className = "filter-chip-group ui-extra-room-grid";
    var selected = 0;
    var total = 0;
    buttons.forEach(function (button, index) {
      var option = options[index];
      button.setAttribute("aria-pressed", String(option.selected));
      if (isCommonRoom(option.value)) return;
      total += 1;
      if (option.selected) selected += 1;
      var room = Number(option.value);
      if (!Number.isFinite(room) || room < 1 || room > 20 || !Number.isInteger(room * 2)) {
        button.classList.add("ui-suspect-value");
        button.title = "ערך לא שגרתי כפי שדווח במקור; מומלץ לבדוק את פרטי העסקה";
      }
      grid.appendChild(button);
    });
    if (!total) return;
    extra.querySelector("summary").textContent = "ערכים נוספים (" + total + "; נבחרו " + selected + ")";
    var note = document.createElement("p");
    note.className = "helper-text";
    note.textContent = "כולל נכסים עם יותר מ־6 חדרים וערכי מקור לא שגרתיים. סגירת הרשימה אינה משנה את הסינון.";
    extra.appendChild(note);
    extra.appendChild(grid);
    extra.open = target.dataset.extraRoomsOpen === "true";
    extra.addEventListener("toggle", function () { target.dataset.extraRoomsOpen = String(extra.open); });
    target.appendChild(extra);
  }

  function refreshAvailability() {
    document.querySelectorAll('select[id$="roof-select"], select[id$="new-project-select"]').forEach(function (select) {
      if (!select.disabled || select.value !== "both" || select.closest(".ui-unavailable-filters")) return;
      var field = select.closest(".segmented-field") || select.closest("label");
      if (!field) return;
      var container = field.closest(".filter-cluster") || field.parentElement;
      var unavailable = container.querySelector(":scope > .ui-unavailable-filters");
      if (!unavailable) {
        unavailable = disclosure("מאפיינים שאינם זמינים במקור הנתונים", "ui-unavailable-filters");
        var note = document.createElement("p");
        note.className = "helper-text";
        note.textContent = "סיווג דירת גג ופרויקט חדש אינו זמין בנתונים הפעילים. מאפיינים אלה אינם מסננים עסקאות.";
        unavailable.appendChild(note);
        container.appendChild(unavailable);
      }
      unavailable.appendChild(field);
      var heading = container.querySelector(":scope > .filter-section-heading");
      if (heading && !container.querySelector(":scope > .segmented-field")) heading.hidden = true;
    });
  }

  function reveal(target) {
    if (!target) return;
    for (var node = target; node; node = node.parentElement) {
      if (node.tagName === "DETAILS") node.open = true;
    }
    var focus = target.tagName === "DETAILS" ? target.querySelector("summary") : target;
    if (!focus.matches("button,summary,input,select,a,[tabindex]")) focus.tabIndex = -1;
    focus.focus({preventScroll:true});
    target.scrollIntoView({block:"start"});
  }

  // The compact actions use the same controls, requests and validation as desktop.
  function bindWorkflowActions() {
    var bar = document.getElementById("mobile-workflow");
    var workflows = {
      compare: ["#panel-compare .compare-area-panel","#compare-options","#compare-state"],
      city: ["#panel-city .city-selector-panel","#city-options","#city-state"],
      gush: ["#panel-gush .city-selector-panel","#gush-options","#gush-state"],
      map: ["#analysis-area-selection","#panel-map .map-toolbar","#map-state"]
    };
    var run = bar.querySelector('[data-action="run"]');
    var filter = bar.querySelector('[data-action="filters"]');
    var results = bar.querySelector('[data-action="results"]');
    function sync() {
      var tab = document.body.dataset.activeTab;
      bar.hidden = !workflows[tab];
      if (bar.hidden) return;
      var cancel = document.getElementById("cancel-"+tab);
      var busy = cancel && !cancel.hidden;
      run.textContent = busy ? "ביטול" : "עדכון";
      run.disabled = !busy && document.getElementById("run-"+tab).disabled;
      filter.textContent = tab==="map" ? "אפשרויות" : "מסננים";
      filter.hidden = tab==="compare" && document.body.dataset.compareHasSelection==="false";
      results.textContent = tab==="map" ? "מפה" : "תוצאות";
    }
    var observer = new MutationObserver(sync);
    observer.observe(document.body,{attributes:true,attributeFilter:["data-active-tab","data-compare-has-selection"]});
    Object.keys(workflows).forEach(function (tab) {
      ["run-", "cancel-"].forEach(function (key) {
        var control = document.getElementById(key+tab);
        if (control) observer.observe(control,{attributes:true,attributeFilter:["disabled","hidden"]});
      });
    });
    sync();
    bar.addEventListener("click",function (event) {
      var action = event.target.closest("button")?.dataset.action;
      var tab = document.body.dataset.activeTab;
      if (!action || !workflows[tab]) return;
      var controls = workflows[tab];
      if (action === "run") {
        var cancel = document.getElementById("cancel-"+tab);
        if (cancel && !cancel.hidden) return cancel.click();
        document.getElementById("run-"+tab).click();
        var scope = tab === "map" ? "#analysis-filters" : "#panel-" + tab;
        if (document.querySelector(scope + ' [aria-invalid="true"]')) return;
        action = "results";
      }
      reveal(document.querySelector(controls[["choose","filters","results"].indexOf(action)]));
    });
    document.addEventListener("click",function (event) {
      var link = event.target.closest("[data-jump]");
      if (link) reveal(document.getElementById(link.dataset.jump));
    });
  }

  function init() {
    bindWorkflowActions();
    refreshAvailability();
    document.querySelectorAll(".table-wrap").forEach(function (table) {
      table.tabIndex = 0;
      if (!table.getAttribute("aria-label")) table.setAttribute("aria-label", "טבלת תוצאות — אפשר לגלול אופקית");
    });
  }

  window.NadlanLayout = { reveal: reveal, decorateRoomChips: decorateRoomChips, refreshAvailability: refreshAvailability, isCommonRoom: isCommonRoom };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
