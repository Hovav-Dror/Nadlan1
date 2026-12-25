"use strict";

// The server applies selections to the whole comparison set, including rows outside the preview.
window.initValuation = function ({postJson, dealUrl, escapeHtml, formatDealDate, formatNumber, setNotice}) {
  const field = name => document.getElementById("valuation-" + name);
  const value = name => field(name).value.trim();
  const amount = n => formatNumber(n) + " ₪";
  const submit = document.getElementById("run-valuation");
  const choices = field("address-options");
  const result = field("result");
  const table = field("table");
  const panel = document.getElementById("panel-valuation");
  let timer, lookup, calculation, profiles = [];

  function render(data, refreshTable) {
    const {estimate: e, subject, comparables, comparables_total: total} = data;
    const partial = field("include-partial").checked;
    const corrected = field("include-corrected").checked;
    const scope = partial ? " דיווחי מכירה · מכירות חלקיות בחישוב " + data.partial_count : " מכירות מלאות";
    const tiers = data.tiers.map(t => t.label + " " + t.count).join(" · ");
    field("summary").innerHTML =
      '<div><span>אומדן לפי ' + e.count + scope + '</span><strong><bdi dir="ltr">' + amount(e.value) +
      '</bdi></strong>' + amount(e.price_per_m2) + ' למ״ר</div>' +
      '<div><b>' + escapeHtml(subject.building) + ' · ' + subject.area + ' מ״ר</b>' +
      '<p>נתוני היישוב עד ' + formatDealDate(data.data_through) + '</p><p>' + escapeHtml(tiers) + '</p></div>';
    const box=field("comparison"), a=data.asking;
    box.hidden=!a;
    if(a) {
      const diff=a.price-e.value;
      const labels=["יותר מ־20% מתחת","5%–20% מתחת","סביב המחיר (±5%)","5%–20% מעל","לפחות 20% מעל"];
      const peak=Math.max(...a.distribution);
      box.innerHTML="<h3>מחיר מבוקש · "+amount(a.price)+"</h3><strong>"+
        (diff?amount(Math.abs(diff))+" "+(diff>0?"מעל האומדן":"מתחת לאומדן")+" ("+Math.abs(100*diff/e.value).toFixed(1)+"%)":"זהה לאומדן")+
        "</strong><p>"+amount(a.sqm)+" למ״ר לעומת חציון של "+amount(a.median)+" למ״ר. אחוזון "+a.percentile+
        " · ב־"+a.percentile+"% מהעסקאות שנכללו המחיר למ״ר היה נמוך מהמבוקש או שווה לו.</p>"+
        '<div class="asking-bars">'+a.distribution.map((n,i)=>'<div><span>'+labels[i]+'</span><i style="width:'+100*n/peak+'%"></i><b>'+n+'</b></div>').join("")+"</div>"+
        a.nearby.map(g=>"<p>"+(g.tier?"באותו רחוב, בבניינים אחרים":"באותו בניין")+" · "+g.count+" עסקאות · חציון "+amount(g.median)+" למ״ר"+(g.count<5?" · △ מדגם קטן":"")+"</p>").join("")+
        '<p class="budget-note">ההתפלגות לפי מחיר למ״ר ביחס למבוקש. לכל עסקה משקל שווה בתרשים ובאחוזון. האומדן משוקלל. '+
        (data.warnings.length?"ללא התאמת זמן.":"המחירים מותאמים בזמן.")+(e.count<10?" △ מדגם קטן.":"")+"</p>";
    }
    const preview = total > comparables.length ? 'מוצגות ' + comparables.length + ' העסקאות בעלות המשקל הגבוה מתוך ' + total + ' מועמדות. ' : "";
    const shareNote = data.partial_count ? "כל דיווח חלקי נספר בנפרד. כמה דיווחים עשויים להתייחס לאותה דירה באותו יום. " : "";
    field("notes").textContent = preview + shareNote + (corrected ? "מחירים מתוקנים באומדן " + data.corrected_count + ". " : "") + data.warnings.join(" ");
    field("range").textContent = 'המחצית האמצעית של המחירים המשוקללים, בהתאמה לשטח הדירה, היא בין ' +
      amount(e.low) + ' ל־' + amount(e.high) + '. הטווח מתאר את העסקאות שנבחרו. מחיר המכירה בפועל עשוי לחרוג ממנו.';
    if (refreshTable) {
      table.querySelectorAll("[data-share-column]").forEach(th => { th.hidden = !partial && !corrected; });
      const headings=[...table.querySelectorAll("th:not([hidden])")].map(th=>th.textContent);
      table.querySelector("tbody").innerHTML = comparables.map(row => {
        const date = formatDealDate(row.date);
        const link = escapeHtml(dealUrl(subject.city, row.id, corrected));
        const location = escapeHtml(row.address || row.gush || "—");
        const checked = row.included ? " checked" : "";
        const prices = partial || corrected ? [amount(row.price_ils), (row.sale_portion*100).toLocaleString("he-IL",{maximumFractionDigits:6})+"%", amount(row.price)] : [amount(row.price)];
        if (row.price_corrected) prices[2] += " · ◆ מחיר מתוקן · " + row.price_review_note;
        const cells = [...prices, row.area, row.rooms, row.floor ?? row.floor_text, row.build_year, row.tier_label,
          amount(row.adjusted_per_m2), row.weight].map((n,i) => '<td data-label="'+escapeHtml(headings[i+3])+'">' + escapeHtml(n ?? "—") +
            (i===prices.length+2 ? window.NadlanLocation.badge(row,"floor") : "") + "</td>").join("");
        return '<tr><td class="valuation-check"><label><input type="checkbox" data-valuation-id="' + escapeHtml(row.id) + '"' + checked +
          ' aria-label="לכלול את המכירה מ־' + date + ' ב' + location + '"><span>בחישוב</span></label></td><td class="valuation-place"><a href="' + link + '">' +
          location + '</a>' + window.NadlanLocation.badge(row,"address") + (row.outlier ? ' <span class="valuation-flag">חריגה</span>' : '') +
          '</td><td data-label="תאריך">' + date + '</td>' + cells + '</tr>';
      }).join("");
    }
    result.hidden = false;
    window.marketMaps?.transactions("valuation",comparables,{postJson,subject,
      toggle:id=>{
        const box=[...table.querySelectorAll("[data-valuation-id]")].find(el=>el.dataset.valuationId===id);
        if(box && !box.disabled) box.click();
      }
    });
  }

  function busy(active) {
    submit.disabled = active;
    panel.querySelectorAll("[data-address-option], [data-valuation-id], #valuation-options :is(select, input)")
      .forEach(el => { el.disabled = active; });
  }

  async function run(changed) {
    if (submit.disabled) return;
    const citySearch = panel.querySelector(".city-search-input");
    if (citySearch && !citySearch.reportValidity()) return;
    if (!value("city") || !value("address")) return setNotice("valuation-state", "בחרו יישוב והזינו רחוב ומספר בית.", "warning");
    if (!value("area")) return setNotice("valuation-state", "בחרו דירה מהאפשרויות או הזינו שטח במ״ר.", "warning");
    if (![...panel.querySelectorAll('input[type="number"]')].every(input => input.reportValidity())) return;

    const toggles = changed ? [...table.querySelectorAll("input")].filter(box => box.checked !== box.defaultChecked) : [];
    const payload = {
      city: value("city"), address: value("address"), kind: value("kind"), area: value("area"),
      asking_price: value("asking"), rooms: value("rooms"), floor: value("floor"), build_year: value("build-year"),
      toggle_ids: toggles.map(box => box.dataset.valuationId),
      options: {
        include_partial: field("include-partial").checked,
        include_corrected: field("include-corrected").checked,
        years: value("years"), size: value("size"), scope: value("scope"), recency: value("recency"),
        exclude_new: field("exclude-new").checked, exclude_ground: field("exclude-ground").checked
      }
    };
    const controller = calculation = new AbortController();
    busy(true);
    setNotice("valuation-state", changed ? "מעדכן את האומדן…" : "מחפש מכירות דומות…", "loading");
    try {
      const response = await postJson("api/valuation", payload, controller);
      if (controller.signal.aborted) return;
      setNotice("valuation-state", "");
      render(response.data, !changed);
      const summary = field("summary");
      if (!changed && !panel.hidden && summary.getBoundingClientRect().bottom > window.innerHeight) {
        summary.scrollIntoView({block: "nearest"});
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      if (changed) changed.checked = !changed.checked;
      else result.hidden = true;
      setNotice("valuation-state", error.message, "warning");
    } finally {
      if (controller === calculation) busy(false);
    }
  }

  async function findProfiles() {
    const controller = lookup = new AbortController();
    choices.textContent = "מחפש דירות בכתובת…";
    try {
      const request = { city: value("city"), address: value("address") };
      const {data} = await postJson("api/valuation/address-options", request, controller);
      if (controller.signal.aborted) return;
      profiles = data.options;
      if (!data.building) {
        choices.textContent = "לא זוהתה כתובת אחת. בדקו את שם הרחוב ומספר הבית.";
        return;
      }
      choices.innerHTML = "<p>" + escapeHtml(data.building) + (data.has_estimates ? " · חלק מהכתובות משוערות" : "") + (profiles.length ? " · בחרו דירה דומה או הזינו שטח" : " · הזינו שטח במ״ר") +
        '</p><div class="valuation-address-choices">' + profiles.map((o, i) => {
          const type = field("kind").querySelector('[value="' + o.kind + '"]').textContent;
          const rooms = o.rooms ? " · " + o.rooms + " חדרים" : "";
          return '<button type="button" data-address-option="' + i + '" aria-pressed="false">' +
            type + " · " + o.area + " מ״ר" + rooms + '</button>';
        }).join("") + "</div>";
      if (submit.disabled) busy(true);
    } catch (error) {
      if (!controller.signal.aborted) choices.textContent = error.message;
    }
  }

  function resetAddress() {
    clearTimeout(timer);
    lookup?.abort();
    profiles = [];
    choices.replaceChildren();
    if (value("city") && /\d/.test(value("address"))) timer = setTimeout(findProfiles, 350);
  }

  function invalidate(event) {
    if (table.contains(event.target) || field("options").contains(event.target)) return;
    calculation?.abort();
    busy(false);
    result.hidden = true;
    setNotice("valuation-state", "");
    const selected = choices.querySelector('[aria-pressed="true"]');
    if (event.target === field("address") || event.target === field("city")) {
      document.getElementById("budget-return").hidden=true;
      if (selected) {
        field("area").value = field("rooms").value = "";
        field("kind").value = "apartment";
      }
      resetAddress();
    } else if (selected && ["valuation-area", "valuation-rooms", "valuation-kind"].includes(event.target.id)) {
      selected.setAttribute("aria-pressed", "false");
    }
  }

  panel.addEventListener("input", event => { if (event.target.tagName !== "SELECT") invalidate(event); });
  panel.addEventListener("change", event => { if (event.target.tagName === "SELECT") invalidate(event); });
  panel.addEventListener("keydown", event => {
    if (event.key === "Enter" && event.target.matches(".valuation-form input[id]")) {
      event.preventDefault();
      run();
    }
  });
  choices.addEventListener("click", event => {
    const button = event.target.closest("[data-address-option]");
    if (!button) return;
    const option = profiles[button.dataset.addressOption];
    field("area").value = option.area;
    field("rooms").value = option.rooms ?? "";
    field("kind").value = option.kind;
    choices.querySelectorAll("button").forEach(el => el.setAttribute("aria-pressed", String(el === button)));
    result.hidden = true;
    run();
  });
  submit.addEventListener("click", () => run());
  field("options").addEventListener("change", () => { if (!result.hidden) run(); });
  table.addEventListener("change", event => run(event.target));
};
