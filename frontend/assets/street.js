"use strict";

// The landing page owns only the entrance and the quick map. Let the application
// handle every lookup, tab, history entry and share link with its normal IDs.
document.addEventListener("DOMContentLoaded", () => {
  const id = key => document.getElementById(key);
  const home = id("street-home"), search = id("pilot-address-lookup");
  const menu = id("street-tools"), classic = menu.querySelector(".street-classic");
  const city = id("address-lookup-city"), submit = id("run-address-lookup");
  const originalPosition = document.createComment("address search");
  search.before(originalPosition);
  const tabs = [...document.querySelectorAll(".tabs .tab")];
  const tabBar = document.querySelector(".tabs");
  // Keep the active tab visible in the narrow strip without moving the page
  // away from a search result, filter or restored history position.
  function alignTab() {
    const active = tabBar.querySelector(".is-active");
    if (!active || tabBar.scrollWidth <= tabBar.clientWidth) return;
    const strip = tabBar.getBoundingClientRect(), item = active.getBoundingClientRect();
    tabBar.scrollLeft += item.left + item.width / 2 - strip.left - strip.width / 2;
  }
  new MutationObserver(alignTab).observe(tabBar, {subtree:true, attributes:true, attributeFilter:["aria-selected"]});
  if (window.ResizeObserver) new ResizeObserver(alignTab).observe(tabBar);
  const links = tabs.map(tab => {
    const link = document.createElement("a");
    link.href = "./#" + tab.dataset.tab;
    link.textContent = tab.textContent;
    classic.before(link);
    return link;
  });
  menu.addEventListener("click", e => {
    if (e.target.closest("a,button")) menu.open = false;
  });
  document.addEventListener("click", e => {
    if (!menu.contains(e.target)) menu.open = false;
  });
  menu.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      menu.open = false;
      menu.querySelector("summary").focus();
    }
  });

  // Move the live search instead of cloning it. The original change, Enter,
  // validation and lookup handlers stay attached, including future options.
  const options = id("address-lookup-options");
  const corrected = id("lookup-include-corrected")?.parentElement;
  const title = document.title;
  document.title = title + " · הרחוב הישראלי";
  id("navigation-home").textContent = "חזרה לניתוח";
  const shortcuts = document.querySelector(".quick-start");
  const help = document.createElement("details");
  help.className = "street-help";
  const heading = document.createElement("summary");
  heading.textContent = id("quick-heading").textContent;
  shortcuts.before(help);
  help.append(heading, shortcuts);
  const searchLabel = submit.textContent;
  const state = id("metadata-state");
  const sources = id("street-sources");
  id("metadata-state").before(sources);
  const sourceNote = id("street-source-note").querySelector("span");
  const advanced = id("street-filters");
  const filterEntry = id("street-filter-entry");
  const analysisFilters = id("filter-year-min").closest(".control-section");
  const scope = document.createElement("p");
  scope.className = "street-scope";
  scope.hidden = true;
  analysisFilters.querySelector(".section-heading").after(scope);
  let cityReady = () => true;
  function prepareCityPicker() {
    const label = city.parentElement, input = label.querySelector(".city-search-input");
    if (!input || id("street-type-city")) return;
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.id = "street-type-city";
    function typing(active) {
      field.classList.toggle("typing", active);
      label.htmlFor = active ? input.id : city.id;
      toggle.textContent = active ? "לרשימה" : "הקלדה";
      input.value = "";
    }
    toggle.onclick = () => {
      typing(!field.classList.contains("typing"));
      (field.classList.contains("typing") ? input : city).focus();
    };
    const field = document.createElement("div");
    field.className = "street-city-field";
    label.before(field);
    field.append(label, input, city, toggle);
    input.id ||= "street-city-search";
    label.textContent = "יישוב";
    city.required = true;
    typing(false);
    city.addEventListener("change", () => typing(false));
    input.addEventListener("change", () => { if (!input.value) typing(false); });
    input.addEventListener("keydown", e => {
      if (e.key === "Enter") {
        e.stopPropagation();
        if (!input.value) {
          typing(false);
          id("address-lookup-query").focus();
        }
      }
    });
    cityReady = () => {
      if (home.hidden || !field.classList.contains("typing")) return true;
      if (!input.value.trim() && city.value) {
        typing(false);
        return true;
      }
      input.setCustomValidity("בחרו יישוב מהרשימה");
      input.reportValidity();
      input.setCustomValidity("");
      return false;
    };
    submit.addEventListener("click", e => { if (!cityReady()) e.stopImmediatePropagation(); }, true);
    search.addEventListener("keydown", e => {
      if (e.key === "Enter" && e.target !== input && !cityReady()) e.stopPropagation();
    }, true);
  }
  function reveal(target) {
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === "DETAILS") node.open = true;
    }
    target.tabIndex = -1;
    target.focus({preventScroll:true});
    target.scrollIntoView({block:"start"});
  }

  // The analysis tab also hosts address results, individual deals and quarterly
  // reports. Changing its hash alone cannot leave those modes.
  function openAnalysisFilters() {
    const fromAddress = !home.hidden || (document.body.dataset.activeTab === "analysis" &&
      document.body.dataset.analysisMode === "lookup" && id("budget-trend").hidden);
    if (fromAddress && !cityReady()) return;
    if (fromAddress && !search.hidden) {
      for (const input of options.querySelectorAll("input[type=number]")) {
        if (!input.checkValidity()) {
          search.open = options.open = true;
          input.reportValidity();
          return;
        }
      }
    }
    if (fromAddress && submit.disabled) {
      filtersAfterLookup = true;
      return;
    }
    if (fromAddress || document.body.dataset.activeTab !== "analysis" ||
        document.body.dataset.analysisMode !== "chart" || !id("budget-trend").hidden) {
      id("navigation-home").click();
      sync();
    }
    if (fromAddress && city.value) {
      const analysisCity = id("city-select");
      const address = id("address-lookup-query").value.trim();
      if (analysisCity.value !== city.value || id("street-select").selectedOptions.length ||
          id("gush-select").selectedOptions.length) {
        analysisCity.value = city.value;
        analysisCity.dispatchEvent(new Event("change", {bubbles:true}));
      }
      id("analysis-address").value = address;
      const floor = id("address-lookup-floor").value;
      id("filter-floor-min").value = id("filter-floor-max").value = floor;
      id("include-unknown-floor").checked = !floor;
      id("filter-year-min").value = Math.max(1998, Number(id("address-lookup-from").value));
      id("filter-year-max").value = id("address-lookup-to").value;
      if (id("include-corrected")) id("include-corrected").checked = id("lookup-include-corrected").checked;
      id("analysis-address").dispatchEvent(new Event("input", {bubbles:true}));
      id("analysis-address").dispatchEvent(new Event("change", {bubbles:true}));
      scope.hidden = false;
      scope.textContent = "בניתוח חלים גם המסננים שמופיעים כאן. כברירת מחדל נכללות רק מכירות של הנכס כולו. בחיפוש לפי כתובת נכללות גם מכירות חלקיות.";
    }
    reveal(analysisFilters);
  }
  const filterGroups = document.createElement("nav");
  filterGroups.className = "street-budget-groups";
  filterGroups.setAttribute("aria-label", "קבוצות מסננים לחיפוש בתקציב");
  filterGroups.hidden = true;
  id("budget-more").before(filterGroups);
  function budgetFilters() {
    if (id("budget-form").hidden) {
      pendingBudget = true;
      reveal(id("budget-state"));
      return;
    }
    filterGroups.replaceChildren();
    for (const group of id("budget-form").querySelectorAll(":scope > details:not([hidden])")) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "secondary";
      button.textContent = group.querySelector("summary").textContent;
      button.onclick = () => reveal(group);
      filterGroups.append(button);
    }
    filterGroups.hidden = false;
    id("budget-more").open = true;
    reveal(filterGroups);
  }
  let pendingBudget = false;
  function openFilters() {
    const tab = document.body.dataset.activeTab;
    if (!home.hidden) return openAnalysisFilters();
    if (tab === "analysis" && !id("budget-trend").hidden) {
      id("tab-budget").click();
      return budgetFilters();
    }
    if (tab === "budget") return budgetFilters();
    if (tab === "map") return reveal(id("panel-map").querySelector(".map-toolbar"));
    if (tab === "valuation") return reveal(id("valuation-options"));
    if (["city","compare","gush"].includes(tab)) {
      const panel = id("panel-" + tab).querySelector(".workflow-filter-panel");
      panel.classList.add("street-filter-open");
      return reveal(id(tab + "-options"));
    }
    openAnalysisFilters();
  }
  advanced.addEventListener("click", openFilters);
  filterEntry.addEventListener("click", openAnalysisFilters);
  const compareHint = document.createElement("p");
  compareHint.className = "street-compare-hint";
  const chooseAreas = document.createElement("button");
  chooseAreas.type = "button";
  chooseAreas.textContent = "לבחירת אזורים";
  chooseAreas.onclick = () => {
    id("compare-gush-search").focus({preventScroll:true});
    id("panel-compare").querySelector(".compare-area-panel").scrollIntoView({block:"start"});
  };
  compareHint.append("אפשר לסנן עכשיו. כדי לראות תוצאות צריך לבחור אזורים להשוואה.", chooseAreas);
  id("compare-options").querySelector("summary").after(compareHint);
  id("tab-analysis").addEventListener("click", () => {
    if (document.body.dataset.analysisMode === "chart" && id("budget-trend").hidden) return;
    openAnalysisFilters();
  }, true);
  function analysisLink(event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openAnalysisFilters();
  }
  document.querySelectorAll('.street-bar a[href="./#analysis"]').forEach(a => a.onclick = analysisLink);
  document.addEventListener("budget-ready", () => {
    const requested = pendingBudget || new URLSearchParams(location.hash.split("?")[1]).has("filters");
    pendingBudget = false;
    if (!requested || document.body.dataset.activeTab !== "budget") return;
    // Restoring a shared search moves focus to the results when the request
    // finishes. Only the map's edit link should return to the filters.
    const run = id("budget-form").querySelector('[type="submit"]');
    if (!run.disabled) return budgetFilters();
    const ready = new MutationObserver(() => {
      if (run.disabled) return;
      ready.disconnect();
      if (document.body.dataset.activeTab === "budget" && !id("budget-results").hidden) budgetFilters();
    });
    ready.observe(run, {attributes:true, attributeFilter:["disabled"]});
    budgetFilters();
  });
  function sync() {
    const params = new URLSearchParams(location.search);
    const start = !location.hash && !params.has("deal_record") && !params.has("view");
    if (start !== document.body.classList.contains("street-start")) {
      document.body.classList.toggle("street-start", start);
      home.hidden = !start;
      document.title = start ? "הרחוב הישראלי · " + title : title + " · הרחוב הישראלי";
      if (start) {
        id("street-form-slot").append(search);
        if (corrected) options.append(corrected);
        submit.textContent = "הצגת עסקאות";
      } else {
        originalPosition.after(search);
        if (corrected) id("address-lookup-form").after(corrected);
        submit.textContent = searchLabel;
        if (document.body.dataset.analysisMode !== "lookup") search.open = false;
      }
    }
    if (start && !search.open) search.open = true;
    if (!search.hidden) {
      const national = !id("tab-valuation").hidden;
      sources.hidden = !national;
      sourceNote.textContent = national ? "המחירים מבוססים על דיווחי רשות המסים. כתובות וקומות הושלמו ממקורות נוספים, וחלקן משוערות." : "מקור העסקאות בגרסה זו הוא מאגר מידע לעם.";
      options.querySelector("summary").textContent = national ? "קומה, שנים ותיקוני מחיר" : "קומה ושנים";
    }
    if (start && !search.hidden) {
      prepareCityPicker();
      id("street-loading").hidden = true;
      id("street-valuation").hidden = id("tab-valuation").hidden;
    } else if (start && state.querySelector(".error")) {
      id("street-loading").textContent = state.textContent;
    }
    links.forEach((link, index) => {
      link.hidden = tabs[index].hidden;
      if (!start && tabs[index].dataset.tab === document.body.dataset.activeTab) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }
  const observer = new MutationObserver(sync);
  observer.observe(document.body, {attributes:true, attributeFilter:["data-active-tab","data-analysis-mode"]});
  observer.observe(search, {attributes:true, attributeFilter:["hidden","open"]});
  observer.observe(state, {childList:true, subtree:true});
  observer.observe(id("tab-valuation"), {attributes:true, attributeFilter:["hidden"]});
  window.addEventListener("hashchange", sync);
  window.addEventListener("popstate", sync);
  sync();

  const counts = id("global-summary");
  function showCounts() {
    id("street-counts").replaceChildren(...Array.from(counts.children, node => node.cloneNode(true)));
  }
  new MutationObserver(showCounts).observe(counts, {childList:true});
  showCounts();

  // Display the applied criteria next to results, even after scrolling past
  // the search form. Edit the original inputs to run a new search.
  const criteria = document.createElement("div");
  criteria.className = "street-criteria";
  const edit = document.createElement("button");
  edit.className = "secondary";
  edit.textContent = "עריכת החיפוש";
  edit.onclick = () => {
    search.open = true;
    id("address-lookup-query").focus({preventScroll:true});
    search.scrollIntoView({block:"start"});
  };
  const context = document.createElement("strong");
  let filtersAfterLookup = false;
  const filterResults = document.createElement("button");
  filterResults.type = "button";
  filterResults.textContent = "מסננים מתקדמים";
  filterResults.onclick = openAnalysisFilters;
  criteria.append(context, edit, filterResults);
  id("lookup-results-stage").prepend(criteria);
  new MutationObserver(() => {
    if (!submit.disabled) {
      const pending = filtersAfterLookup;
      filtersAfterLookup = false;
      if (pending && home.hidden && document.body.dataset.activeTab === "analysis" &&
          document.body.dataset.analysisMode === "lookup") openAnalysisFilters();
      return;
    }
    const floor = id("address-lookup-floor").value;
    const years = document.createElement("bdi");
    years.dir = "ltr";
    years.textContent = id("address-lookup-from").value + "–" + id("address-lookup-to").value;
    context.replaceChildren([id("address-lookup-query").value, city.selectedOptions[0]?.textContent,
      floor && "קומה " + floor].filter(Boolean).join(" · "), " · ", years);
  }).observe(submit, {attributes:true, attributeFilter:["disabled"]});

  const atlas = id("street-atlas"), form = id("atlas-form"), locality = id("atlas-city");
  const status = id("atlas-status"), more = id("atlas-more"), list = id("atlas-list");
  const format = value => typeof value === "number" ? value.toLocaleString("he-IL")
    : String(value ?? "—").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let map, sales, controller, catalog;
  // The sales layer replaces its markers when zooming. Match the selected
  // position again after each redraw, including keyboard and table selection.
  let selectedPoint;
  function highlightSale() {
    map.eachLayer(layer => {
      if (layer.members) layer.getElement()?.classList.toggle("atlas-selected",
        !!selectedPoint && layer.getLatLng().equals(selectedPoint));
    });
  }
  async function request(url, body, {signal} = {}) {
    const response = await fetch(url, {signal, ...(body && {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)
    })});
    const result = await response.json();
    if (!response.ok) throw Error(result.warnings?.[0] || "טעינת העסקאות נכשלה.");
    return result;
  }

  function clearSales() {
    controller?.abort();
    sales?.remove();
    sales = null;
    list.replaceChildren();
  }

  function renderSales(rows, query) {
    const source = window.budgetFacts(rows);
    const bounds = L.latLngBounds([]);
    const day = r => new Date(r.day * 86400000).toISOString().slice(0,10).split("-").reverse().join(".");
    function showList(indices, selected) {
      list.replaceChildren();
      if (!indices.length) return;
      const table = document.createElement("table");
      const sorted = indices.slice().sort((a,b) => source.get(b).day - source.get(a).day);
      if (selected != null) sorted.unshift(...sorted.splice(sorted.indexOf(selected), 1));
      table.createCaption().textContent = "עסקאות בתצוגה · " + format(indices.length);
      const header = table.createTHead().insertRow();
      for (const title of ["תאריך", "מחיר", "חד׳"]) {
        const cell = document.createElement("th");
        cell.textContent = title;
        header.append(cell);
      }
      const body = table.createTBody();
      for (const i of sorted.slice(0, 8)) {
        const r = source.get(i), button = document.createElement("button"), row = body.insertRow();
        row.insertCell().textContent = day(r);
        button.type = "button";
        button.textContent = format(r.price) + " ₪";
        button.onclick = () => {
          sales.focus(i);
          id("atlas-map").scrollIntoView({block:"center"});
        };
        row.insertCell().append(button);
        row.insertCell().textContent = r.rooms ?? "—";
      }
      list.append(table);
    }
    const view = {
      wide: () => true,
      label: i => format(source.get(i).price) + " ₪",
      summary: group => format(group.length) + " עסקאות",
      cluster: showList, visible: showList,
      viewGroup(group, i) {
        showList(group, i);
        list.querySelector("button")?.focus();
        list.scrollIntoView({block:"nearest"});
      }
    };
    sales = window.budgetSales({map, rows, query, fmt:format, postJson:request, note:status, bounds, source, view});
    status.textContent = "מיקום זמין ל־" + format(source.count) + " מתוך " + format(source.total) +
      " עסקאות. " + (source.count < source.total ? "גם עסקאות ללא מיקום נכללות בחיפוש המתקדם." : "");
    if (bounds.isValid()) map.fitBounds(bounds, {padding:[42,42], maxZoom:17, animate:false});
    else {
      const point = catalog.cities.find(c => c.name === locality.value)?.point;
      if (point) map.setView(point, 13, {animate:false});
      status.textContent = source.total ? "אין מיקום לעסקאות שנמצאו. אפשר לעבור לטבלה." : "לא נמצאו עסקאות מתאימות. נסו לשנות את המחיר או את מספר החדרים.";
    }
    sales.start();
    map.off("moveend", highlightSale).on("moveend", highlightSale);
  }

  function atlasFilters() {
    const rooms = Number(id("atlas-rooms").value);
    const filters = {include:[locality.value], months:12, minimum:1, areas:[],
      price_max:Number(id("atlas-price").value) || 1e10};
    if (rooms) filters.rooms_min = rooms;
    if (rooms && rooms < 6) filters.rooms_max = rooms;
    return filters;
  }
  function updateBudgetLink() {
    const params = new URLSearchParams({filters:"1"});
    if (!form.hidden && form.checkValidity()) params.set("search", JSON.stringify(atlasFilters()));
    more.href = "./#budget?" + params;
  }
  more.onclick = event => {
    if (!form.hidden && !form.reportValidity()) event.preventDefault();
    else updateBudgetLink();
  };
  async function searchMap() {
    clearSales();
    updateBudgetLink();
    const query = {...atlasFilters(), map_points:true, map_facts:true};
    const {signal} = controller = new AbortController();
    status.textContent = "מחפש עסקאות ביישוב…";
    try {
      const {data} = await request("api/budget", query, {signal});
      if (!signal.aborted) renderSales(data.rows, query);
    } catch (error) {
      if (!signal.aborted) status.textContent = error.message;
    }
  }

  async function openAtlas() {
    atlas.showModal();
    atlas.querySelector(".atlas-surface").hidden = false;
    form.hidden = true;
    updateBudgetLink();
    status.textContent = "טוען את המפה…";
    const {signal} = controller = new AbortController();
    try {
      if (!catalog) catalog = (await request("api/budget", null, {signal})).data;
      if (signal.aborted) return;
      if (!window.L || !catalog.points) throw Error("המפה אינה זמינה כרגע. אפשר לסנן עסקאות ולהציג אותן בטבלה.");
      if (!map) {
        map = L.map(id("atlas-map"), {scrollWheelZoom:false}).setView([31.8,34.9], 8);
        map.on("popupopen popupclose", event => {
          selectedPoint = event.type === "popupopen" ? event.popup.getLatLng() : null;
          highlightSale();
        });
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom:19, attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        }).addTo(map);
        for (const c of catalog.cities) locality.add(new Option(c.name, c.name));
      }
      const selected = city.selectedOptions[0]?.textContent;
      if (catalog.cities.some(c => c.name === selected)) locality.value = selected;
      form.hidden = false;
      map.invalidateSize();
      id("atlas-period").textContent = (catalog.full_only ? "מכירות של נכסים שלמים בלבד. " : "") +
        "החיפוש מכסה את 12 החודשים עד " + catalog.latest.split("-").reverse().join(".") +
        ". ייתכן שחסרים דיווחים מהחודשים האחרונים.";
      await searchMap();
    } catch (error) {
      if (!signal.aborted) {
        status.textContent = error.message;
        atlas.querySelector(".atlas-surface").hidden = true;
      }
    }
  }
  form.onsubmit = event => { event.preventDefault(); searchMap(); };
  form.oninput = () => {
    clearSales();
    updateBudgetLink();
    status.textContent = "לעדכון המפה לחצו על ״הצגת עסקאות״. אפשר גם להמשיך ישירות למסננים המתקדמים.";
  };
  document.querySelectorAll("[data-atlas]").forEach(button => button.onclick = openAtlas);
  id("atlas-close").onclick = () => atlas.close();
  atlas.onclose = clearSales;
});
