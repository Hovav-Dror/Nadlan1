(function (root) {
  "use strict";

  function escapeHtml(value) {
    return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, function (character) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[character];
    });
  }

  // All labels are constants. Row values are escaped by their own renderer.
  function label(row, key) {
    if (key === "FULLADRESS") key = "address";
    if (key === "address" && row.address_status === "estimated") return "כתובת משוערת";
    if (key === "floor" && row.floor_status === "estimated") return "קומה משוערת";
    return "";
  }

  function badge(row, key) {
    var text = label(row, key);
    return text ? ' <span class="estimate-badge">' + text + '</span>' : "";
  }

  function explain(row) {
    var address = {estimated:"כתובת משוערת", transaction:"כתובת לפי עסקה תואמת",
      street_only:"רחוב בלבד, מספר הבית חסר", missing:"כתובת חסרה"}[row.address_status];
    var floor = {estimated:"קומה משוערת", transaction:"קומה לפי עסקה תואמת", missing:"קומה חסרה"}[row.floor_status];
    var basis = {nadlan_parcel:"לפי חלקה בנדל״ן לעם", nadlan_street_house:"מספר הבית לפי הרחוב ועסקאות בחלקה",
      property_reference:"לפי מזהה הנכס", govmap_property:"לפי מזהה הנכס ב־GovMap", govmap_building:"לפי הבניין ב־GovMap",
      archive_address:"מהארכיון", govmap_transaction:"מ־GovMap", govmap_parcel_deal:"לפי חלקה ב־GovMap"}[row.location_basis];
    if (row.address_status === "transaction" && row.location_basis === "property_reference") basis = "";
    if (basis && ["estimated","transaction"].includes(row.address_status)) address += " (" + basis + ")";
    if (row.floor_text) floor += " (תיאור בלבד)";
    return [address, floor].filter(Boolean).join(" · ");
  }

  root.NadlanLocation = {badge: badge, label: label, explain: explain};

  function count(value) {
    if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "לא ידוע";
    return Number(value).toLocaleString("he-IL");
  }

  function countAndPercent(value, total) {
    if (value === null || value === undefined || value === "" || !Number.isFinite(Number(value))) return "לא ידוע";
    var result = count(value);
    if (Number(total) > 0) result += " (" + (Number(value) / Number(total) * 100).toLocaleString("he-IL", {maximumFractionDigits: 1}) + "%)";
    return result;
  }

  function dateText(value) {
    var match = String(value || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
    return match ? match[3] + "." + match[2] + "." + match[1] : "לא ידוע";
  }

  function table(headers, rows, caption) {
    return '<div class="table-wrap" tabindex="0" aria-label="'+escapeHtml(caption)+'"><table><caption>'  + escapeHtml(caption) + '</caption><thead><tr>' +
      headers.map(function (header) { return '<th scope="col">' + escapeHtml(header) + '</th>'; }).join("") +
      '</tr></thead><tbody>' + rows.map(function (row) {
        return '<tr>' + row.map(function (cell, index) {
          return (index ? '<td data-label="'+escapeHtml(headers[index])+'">' : '<th scope="row">') + escapeHtml(cell) + (index ? '</td>' : '</th>');
        }).join("") + '</tr>';
      }).join("") + '</tbody></table></div>';
  }

  function normalizeQuery(value) {
    return String(value || "").normalize("NFKC").replace(/[\u0591-\u05C7]/g, "").replace(/יי/g, "י").replace(/[\s\-־–—"'׳״]+/g, "").toLowerCase();
  }

  function render(meta) {
    var target = document.getElementById("pilot-coverage");
    if (!target || !meta) return;
    var oldSearch = document.getElementById("coverage-city-search");
    var query = oldSearch ? oldSearch.value : "";
    var detailsWasOpen = Boolean(target.querySelector("#coverage-extra[open]"));
    var datesWereOpen = Boolean(target.querySelector("#coverage-dates[open]"));
    var source = meta.source || {};
    var summary = meta.data_summary || {};
    var cities = (meta.cities || []).slice().sort(function (a, b) { return a.name.localeCompare(b.name, "he"); });
    var withAddress = cities.filter(city => city.coverage && city.coverage.rows > city.coverage.missing_address).length;
    target.hidden = false;
    target.innerHTML = '<section class="coverage-panel"><h3>המאגר שטעון באתר</h3>' +
      '<label class="coverage-search">חיפוש יישוב<input id="coverage-city-search" type="search" placeholder="הקלידו שם יישוב" autocomplete="off" value="' + escapeHtml(query) + '"></label>' +
      '<p id="coverage-city-count" class="helper-text" aria-live="polite"></p><div id="coverage-city-table"></div>' +
      '<div id="coverage-pages"><button type="button" class="secondary" id="coverage-prev">הקודם</button>' +
      '<span id="coverage-position" aria-live="polite"></span><button type="button" class="secondary" id="coverage-next">הבא</button></div>' +
      '<details class="coverage-detail" id="coverage-dates"' + (datesWereOpen ? ' open' : '') + '><summary>גרסת המאגר, תאריכים והסבר לחוסרים</summary>' +
      '<dl class="coverage-dates"><div><dt>גרסת המקור</dt><dd>' + escapeHtml(source.version === undefined ? "לא ידוע" : source.version) +
      '</dd></div><div><dt>זיהוי גרסת המקור</dt><dd>' + dateText(source.detected_at) +
      '</dd></div><div><dt>בדיקת כתובות וקומות</dt><dd>' + dateText(summary.reviewed_at || summary.generated_at) + '</dd></div></dl>' +
      '<p>ב־' + count(withAddress) + ' מתוך ' + count(cities.length) + ' יישובים יש דיווחים עם כתובת. הספירה כוללת את כל הדיווחים לפני סינון. דירה אחת יכולה להופיע כמה פעמים.</p>' +
      '<p>מועד הבדיקה אינו תאריך העסקה האחרונה. כתובת מלאה כוללת מספר בית. תיאורי קומה כמו ״שנייה וגג״ מוצגים בנפרד ונכללים בספירת הדיווחים ללא קומה מספרית. ערכים משוערים נכללים בנתונים.</p>' +
      '</details>' +
      '<details class="coverage-detail" id="coverage-extra"' + (detailsWasOpen ? ' open' : '') + '><summary>חלקי מכירה וחוסרים נוספים ביישובים שבעמוד זה</summary>' +
      '<p>כל אחוז מחושב מתוך כלל רשומות המגורים באותה עיר. ״התאמת עסקה״ ו״ייחוס לפי מזהה״ הם בסיסי השלמה שונים, ואינם אימות עצמאי של זהות הדירה. ייחוס לפי מזהה עשוי להשלים כתובת גם כשהקומה עדיין חסרה.</p><div id="coverage-detail-table"></div></details>' +
      '<p class="helper-text">העסקה האחרונה אינה מבטיחה כיסוי מלא עד אותו יום. השנה של העסקה האחרונה עשויה להיות חלקית או לכלול מעט דיווחים; יש לבדוק זאת לפני השוואת שנים וערים.</p></section>';

    var page=0, pageSize=25;
    function updateTables() {
      var search = document.getElementById("coverage-city-search");
      var normalized = normalizeQuery(search.value);
      var filtered = cities.filter(function (city) { return normalizeQuery(city.name).indexOf(normalized) !== -1; });
      document.getElementById("coverage-city-count").textContent = "נמצאו " + count(filtered.length) + " מתוך " + count(cities.length) + " יישובים";
      var pages = Math.ceil(filtered.length / pageSize);
      document.getElementById("coverage-pages").hidden = pages <= 1;
      document.getElementById("coverage-prev").disabled = page === 0;
      document.getElementById("coverage-next").disabled = page + 1 >= pages;
      document.getElementById("coverage-position").textContent = "עמוד " + (page+1) + " מתוך " + pages;
      var shown = filtered.slice(page * pageSize, (page + 1) * pageSize);
      var primaryRows = shown.map(function (city) {
        var c = city.coverage || {}, total = c.rows;
        return [city.name, count(total), dateText(c.min_date), dateText(c.max_date), dateText(c.scraped_to),
          countAndPercent(c.missing_address, total), countAndPercent(c.missing_floor, total), count(c.floor_text), count(c.estimated_address), count(c.estimated_floor)];
      });
      document.getElementById("coverage-city-table").innerHTML = filtered.length ?
        table(["עיר", "רשומות מגורים", "עסקה ראשונה", "עסקה אחרונה", "איסוף מקור אחרון", "ללא כתובת מלאה", "ללא מספר קומה", "תיאור קומה בלבד", "כתובת משוערת", "קומה משוערת"], primaryRows, "תקופת כיסוי וחוסרים לפי עיר") :
        '<p class="state">לא נמצאה עיר בשם זה במאגר הפעיל. נסו חלק אחר מהשם.</p>';
      var detailedRows = shown.map(function (city) {
        var c = city.coverage || {}, total = c.rows;
        return [city.name, countAndPercent(c.whole_sales, total), countAndPercent(c.partial_sales, total),
          countAndPercent(c.unknown_share, total), countAndPercent(c.enriched_transactions, total),
          countAndPercent(c.reference_linked_transactions, total), countAndPercent(c.missing_rooms, total), countAndPercent(c.missing_area, total)];
      });
      document.getElementById("coverage-detail-table").innerHTML = filtered.length ?
        table(["עיר", "מכירה מלאה", "מכירה חלקית", "חלק לא ידוע", "התאמת עסקה מחמירה", "ייחוס לפי מזהה", "ללא חדרים", "ללא שטח"], detailedRows, "סוגי המכירות ואיכות השדות — ספירה ואחוז מכלל רשומות העיר") : "";
    }
    function changePage(delta) {
      page += delta;
      updateTables();
      var table = document.querySelector("#coverage-city-table .table-wrap");
      table.focus({preventScroll:true});
      table.scrollIntoView({block:"start"});
    }
    document.getElementById("coverage-prev").onclick=function(){changePage(-1);};
    document.getElementById("coverage-next").onclick=function(){changePage(1);};
    document.getElementById("coverage-city-search").addEventListener("input", function(){page=0;updateTables();});
    updateTables();
  }

  root.NadlanCoverage = {render: render, countAndPercent: countAndPercent, dateText: dateText, normalizeQuery: normalizeQuery};
})(window);
