(function () {
  "use strict";

  function number(value) {
    return value == null ? "—" : new Intl.NumberFormat("he-IL", {maximumFractionDigits: 3}).format(value);
  }

  function escape(value) {
    return String(value).replace(/[&<>"']/g, function (char) {
      return {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[char];
    });
  }

  function renderSummary(data, target, unit) {
    var insights = data.insights;
    target.hidden = !insights || !insights.matching_deals;
    if (target.hidden) { target.innerHTML = ""; return; }
    var cards = [
      ["עסקאות תואמות", number(insights.matching_deals), "אחרי סינון, לפני דגימת הגרף"],
      ["חציון · " + unit, number(insights.median), number(insights.valid_price_deals) + " עסקאות עם מדד מחיר תקין"],
      ["טווח 50% האמצעיים", number(insights.p25) + " – " + number(insights.p75), unit + " · רבעון תחתון עד עליון"],
      ["כיסוי מדד המחיר", number(100 * insights.valid_price_deals / insights.matching_deals) + "%", number(insights.missing_price_deals) + " ללא ערך תקין למדד"]
    ];
    target.innerHTML = cards.map(function (card) {
      return '<div class="insight-card"><span>' + escape(card[0]) + '</span><strong dir="auto">' + escape(card[1]) + '</strong><small>' + escape(card[2]) + '</small></div>';
    }).join("");
  }

  function description(mode, insights) {
    if (mode === "trend") return "חציון שנתי וטווח 50% האמצעיים. סימון חלול: פחות מ־" + (insights && insights.min_year_prices || 10) + " עסקאות עם מחיר תקין. פער בקו: אין מחירים זמינים. שינוי בתמהיל הנכסים עשוי לשנות את החציון; זו אינה תשואת דירה או רווח לאחר הוצאות.";
    if (mode === "volume") return "כל העסקאות אחרי סינון, כולל עסקאות ללא ערך למדד המחיר. אפס מציין שאין רשומות בבחירה; אין בכך הוכחה שלא היו עסקאות בשוק.";
    if (mode === "adjusted") return "כמה עלתה דירה דומה? מודל שמנטרל שינויים בשטח, חדרים, קומה, גיל הבניין וסוג הנכס בין השנים. קו מקווקו: חציון מחיר למ\"ר בלי תיקון. השוואה בין השניים מראה כמה מהשינוי נובע מהתמהיל. המדד אינו תלוי במדד המחיר שנבחר ואינו מתואם לאינפלציה.";
    if (mode === "repeat") return "כמה עלה מחירה של אותה דירה? המדד משווה כל דירה שנמכרה פעמיים או יותר למכירה הקודמת שלה, כך ששינוי בסוג הדירות הנמכרות לא משפיע עליו. נכללות רק מכירות מלאות בהפרש של חצי שנה לפחות, כששטח, חדרים ושנת בנייה לא השתנו. קו מקווקו: המדד המתוקן לתמהיל, באותה שנת בסיס. המדד אינו מתואם לאינפלציה ואינו מנטרל שיפוצים.";
    if (mode === "segments") return "מחיר למ\"ר: בכמה אחוזים דירות מכל קבוצה יקרות או זולות מעסקה טיפוסית באותה שנה. ההשוואה בתוך כל שנה מונעת ממועד המכירה להיראות כמו השפעה של המאפיין. תכונות אחרות לא מנוטרלות: למשל, קומות גבוהות נמצאות לרוב בבניינים חדשים.";
    if (mode === "distribution") return "כמה עסקאות נמצאות בכל טווח מחיר? כל הערכים התקינים בכל השנים שנבחרו, ללא דגימה וללא התאמה לאינפלציה. כל עמודה כוללת את הגבול התחתון; האחרונה כוללת גם את העליון.";
    return "כל נקודה היא עסקה. לחצו עליה לפתיחת הפרטים וההיסטוריה. צבע, צורה, גודל, פיצול וקווי השוואה חלים על תצוגה זו.";
  }

  var SEGMENT_TITLES = {rooms: "חדרים", floor: "קומה", age: "גיל הבניין בעת העסקה", area: "שטח (מ\"ר)", type: "סוג נכס", socio: "אשכול חברתי־כלכלי של האזור"};

  function signedPercent(value) {
    return value == null ? "—" : (value > 0 ? "+" : "") + number(value) + "%";
  }

  function changeText(pct) {
    var rounded = Math.round(Math.abs(pct) * 10) / 10;
    return (pct >= 0 ? "עלייה של " : "ירידה של ") + number(rounded) + "%";
  }

  function baseLayout(title, xTitle, yTitle) {
    return {
      title: {text: title, font: {size: 18}},
      margin: {t: 55, r: 24, b: 85, l: 72},
      font: {family: '"Noto Sans Hebrew", "Segoe UI", Arial, sans-serif', size: 12, color: "#34494e"},
      paper_bgcolor: "#fff", plot_bgcolor: "#fff",
      xaxis: {title: xTitle, automargin: true},
      yaxis: {title: yTitle, automargin: true, gridcolor: "#edf1f1"},
      legend: {orientation: "h", y: -0.22}, hovermode: "closest"
    };
  }

  function segmentSpec(insights, options) {
    var dim = options.segmentDim || "rooms";
    var rows = ((insights.segments || {}).dimensions || {})[dim] || [];
    var charted = rows.filter(function (r) { return !r.unknown; });
    var hover = charted.map(function (r) {
      return escape(r.label) + "<br>" + signedPercent(r.premium_pct) + " לעומת עסקה טיפוסית באותה שנה" +
        "<br>" + number(r.valid_prices) + " עסקאות עם מדד מחיר" + (r.low_sample ? " · מעט מדי להשוואה" : "") +
        "<br>חציון: " + number(r.median) + " " + escape(unit);
    });
    var unit = "אלפי ₪ למ\"ר";
    var layout = baseLayout("פער מחיר למ\"ר לפי " + SEGMENT_TITLES[dim], SEGMENT_TITLES[dim], "% לעומת חציון אותה שנה");
    layout.xaxis.type = "category";
    layout.yaxis.zeroline = true;
    layout.yaxis.zerolinecolor = "#8aa0a3";
    layout.yaxis.ticksuffix = "%";
    layout.showlegend = false;
    return {
      traces: [{type: "bar", x: charted.map(function (r) { return r.label; }), y: charted.map(function (r) { return r.premium_pct; }),
        text: hover, textposition: "none", hovertemplate: "%{text}<extra></extra>",
        marker: {color: charted.map(function (r) { return r.premium_pct == null ? "#c9d3d4" : r.premium_pct >= 0 ? "#186c72" : "#b7791f"; })}}],
      layout: layout,
      headers: [SEGMENT_TITLES[dim], "עסקאות", "עם מחיר למ\"ר", "פער מחציון השנה", "חציון (" + unit + ")", "רבעון תחתון", "רבעון עליון"],
      rows: rows.map(function (r) {
        return [r.label, number(r.deals), number(r.valid_prices), r.premium_pct == null ? "מעט מדי עסקאות" : signedPercent(r.premium_pct), number(r.median), number(r.p25), number(r.p75)];
      }),
      partial: false,
      hasData: charted.some(function (r) { return r.premium_pct != null; }),
      note: rows.some(function (r) { return r.unknown; }) ? "עסקאות ללא ערך ידוע מופיעות בטבלה ולא בגרף. " : ""
    };
  }

  function adjustedSpec(insights, options) {
    var index = insights.adjusted_index || {};
    var known = index.years || [];
    var byYear = {};
    known.forEach(function (r) { byYear[r.year] = r; });
    var rows = [];
    // A full year range keeps gaps visible where a year had too few deals for the model.
    if (known.length) for (var y = known[0].year; y <= known[known.length - 1].year; y += 1) rows.push(byYear[y] || {year: y});
    var years = rows.map(function (r) { return r.year; });
    var partial = function (r) { return r.year >= options.partialYear; };
    var layout = baseLayout("מדד מחיר מתוקן לתמהיל (" + (index.base_year || "") + " = 100)", "שנת עסקה", "מדד (" + (index.base_year || "בסיס") + " = 100)");
    layout.xaxis.tickformat = "d";
    var hover = rows.map(function (r) {
      if (r.adjusted == null) return r.year + "<br>מעט מדי עסקאות למודל";
      return r.year + (partial(r) ? " · שנה חלקית" : "") + "<br>מתוקן: " + number(r.adjusted) +
        (r.adjusted_low != null ? " (95%: " + number(r.adjusted_low) + "–" + number(r.adjusted_high) + ")" : " · שנת בסיס") +
        "<br>חציון למ\"ר בלי תיקון: " + number(r.raw) + "<br>" + number(r.observations) + " עסקאות במודל";
    });
    var band = rows.filter(function (r) { return r.adjusted != null; });
    var lowBand = band.map(function (r) { return r.adjusted_low == null ? r.adjusted : r.adjusted_low; });
    var highBand = band.map(function (r) { return r.adjusted_high == null ? r.adjusted : r.adjusted_high; });
    var traces = [
      {type: "scatter", mode: "lines", name: "טווח סביר (95%)", x: band.map(function (r) { return r.year; }).concat(band.map(function (r) { return r.year; }).reverse()),
        y: lowBand.concat(highBand.reverse()), fill: "toself", fillcolor: "rgba(24,108,114,0.14)", line: {width: 0}, hoverinfo: "skip", legendrank: 3},
      {type: "scatter", mode: "lines", name: "חציון למ\"ר, בלי תיקון", x: years, y: rows.map(function (r) { return r.raw == null ? null : r.raw; }),
        line: {color: "#8a8f98", width: 2, dash: "dash"}, connectgaps: false, hoverinfo: "skip", legendrank: 2},
      {type: "scatter", mode: "lines+markers", name: "מדד מתוקן לתמהיל", x: years, y: rows.map(function (r) { return r.adjusted == null ? null : r.adjusted; }),
        text: hover, hovertemplate: "%{text}<extra></extra>", connectgaps: false, legendrank: 1,
        line: {color: "#186c72", width: 3}, marker: {size: 8, color: rows.map(function (r) { return partial(r) ? "#b7791f" : "#186c72"; })}}
    ];
    var complete = band.filter(function (r) { return !partial(r); });
    var first = complete[0];
    var last = complete[complete.length - 1];
    var note = "";
    if (first && last && last.year > first.year) {
      var span = last.year - first.year;
      var cagr = function (v) { return 100 * (Math.pow(v / first.adjusted, 1 / span) - 1); };
      note = "בין " + first.year + " ל־" + last.year + " מחיר דירה דומה: " + changeText(last.adjusted - first.adjusted) +
        " (" + changeText(cagr(last.adjusted)) + " בממוצע לשנה). בלי תיקון לתמהיל: " + changeText(last.raw - first.raw) + ". ";
    }
    if (index.excluded_outliers) note += number(index.excluded_outliers) + " עסקאות חריגות מאוד הוצאו מהמודל. ";
    return {
      traces: traces, layout: layout,
      headers: ["שנה", "עסקאות במודל", "מדד מתוקן", "טווח 95%", "חציון למ\"ר (מדד)"],
      rows: rows.map(function (r) {
        return [String(r.year) + (partial(r) ? "*" : ""), number(r.observations), r.adjusted == null ? "מעט מדי עסקאות" : number(r.adjusted),
          r.adjusted_low == null ? (r.adjusted == null ? "—" : "בסיס") : number(r.adjusted_low) + " – " + number(r.adjusted_high), number(r.raw)];
      }),
      partial: rows.some(partial),
      hasData: band.length > 1,
      note: note
    };
  }

  function repeatSpec(insights, options) {
    var index = insights.repeat_sales_index || {};
    var known = index.years || [];
    var byYear = {};
    known.forEach(function (r) { byYear[r.year] = r; });
    var rows = [];
    if (known.length) for (var y = known[0].year; y <= known[known.length - 1].year; y += 1) rows.push(byYear[y] || {year: y});
    var years = rows.map(function (r) { return r.year; });
    var partial = function (r) { return r.year >= options.partialYear; };
    // The mix-adjusted index, rebased to the same base year, for comparison.
    var hedonic = {};
    ((insights.adjusted_index || {}).years || []).forEach(function (r) { hedonic[r.year] = r.adjusted; });
    var rebase = hedonic[index.base_year];
    var compare = rows.map(function (r) { return rebase && hedonic[r.year] != null ? Math.round(1000 * hedonic[r.year] / rebase) / 10 : null; });
    var layout = baseLayout("מדד מכירות חוזרות של אותה דירה (" + (index.base_year || "") + " = 100)", "שנת עסקה", "מדד (" + (index.base_year || "בסיס") + " = 100)");
    layout.xaxis.tickformat = "d";
    var hover = rows.map(function (r, i) {
      if (r.index == null) return r.year + "<br>מעט מדי מכירות חוזרות";
      return r.year + (partial(r) ? " · שנה חלקית" : "") + "<br>מדד: " + number(r.index) +
        (r.low != null ? " (95%: " + number(r.low) + "–" + number(r.high) + ")" : " · שנת בסיס") +
        (compare[i] != null ? "<br>מתוקן לתמהיל: " + number(compare[i]) : "") + "<br>" + number(r.pairs) + " זוגות מכירה";
    });
    var band = rows.filter(function (r) { return r.index != null; });
    var traces = [
      {type: "scatter", mode: "lines", name: "טווח סביר (95%)", x: band.map(function (r) { return r.year; }).concat(band.map(function (r) { return r.year; }).reverse()),
        y: band.map(function (r) { return r.low == null ? r.index : r.low; }).concat(band.map(function (r) { return r.high == null ? r.index : r.high; }).reverse()),
        fill: "toself", fillcolor: "rgba(24,108,114,0.14)", line: {width: 0}, hoverinfo: "skip", legendrank: 3},
      {type: "scatter", mode: "lines", name: "מתוקן לתמהיל", x: years, y: compare,
        line: {color: "#8a8f98", width: 2, dash: "dash"}, connectgaps: false, hoverinfo: "skip", legendrank: 2},
      {type: "scatter", mode: "lines+markers", name: "מכירות חוזרות", x: years, y: rows.map(function (r) { return r.index == null ? null : r.index; }),
        text: hover, hovertemplate: "%{text}<extra></extra>", connectgaps: false, legendrank: 1,
        line: {color: "#186c72", width: 3}, marker: {size: 8, color: rows.map(function (r) { return partial(r) ? "#b7791f" : "#186c72"; })}}
    ];
    var complete = band.filter(function (r) { return !partial(r); });
    var first = complete[0];
    var last = complete[complete.length - 1];
    var note = "";
    if (index.pairs) {
      note = number(index.pairs) + " זוגות מכירה של " + number(index.apartments) + " דירות; זמן החזקה חציוני " + number(index.median_hold_years) + " שנים. ";
    }
    if (first && last && last.year > first.year) {
      var span = last.year - first.year;
      note += "בין " + first.year + " ל־" + last.year + ": " + changeText(last.index - first.index) +
        " (" + changeText(100 * (Math.pow(last.index / first.index, 1 / span) - 1)) + " בממוצע לשנה). ";
    }
    var left = (index.busy_units || 0) + (index.attribute_mismatch || 0) + (index.short_hold || 0) + (index.excluded_outliers || 0);
    if (left) note += "לא נכללו: " + number(index.busy_units) + " מזהי נכס עם יותר מדי מכירות, " + number(index.attribute_mismatch) +
      " זוגות שמאפייני הדירה בהם השתנו, " + number(index.short_hold) + " מכירות חוזרות תוך פחות מחצי שנה ו־" + number(index.excluded_outliers) + " זוגות חריגים מאוד. ";
    return {
      traces: traces, layout: layout,
      headers: ["שנה", "זוגות מכירה", "מדד", "טווח 95%", "מתוקן לתמהיל"],
      rows: rows.map(function (r, i) {
        return [String(r.year) + (partial(r) ? "*" : ""), number(r.pairs), r.index == null ? "מעט מדי מכירות" : number(r.index),
          r.low == null ? (r.index == null ? "—" : "בסיס") : number(r.low) + " – " + number(r.high), number(compare[i])];
      }),
      partial: rows.some(partial),
      hasData: band.length > 1,
      note: note
    };
  }

  function chartSpec(data, mode, options) {
    var insights = data.insights;
    if (mode === "repeat") return repeatSpec(insights, options);
    if (mode === "segments") return segmentSpec(insights, options);
    if (mode === "adjusted") return adjustedSpec(insights, options);
    var unit = options.unit;
    var annual = insights.annual || [];
    var years = annual.map(function (row) { return row.year; });
    var partial = function (row) { return row.year >= options.partialYear; };
    var title = mode === "volume" ? "היקף העסקאות בבחירה" : mode === "distribution" ? "התפלגות המחירים בבחירה" : "מגמת המחירים בבחירה";
    var layout = {
      title: {text: title, font: {size: 18}},
      margin: {t: 55, r: 24, b: 85, l: 72},
      font: {family: '"Noto Sans Hebrew", "Segoe UI", Arial, sans-serif', size: 12, color: "#34494e"},
      paper_bgcolor: "#fff", plot_bgcolor: "#fff",
      xaxis: {title: "שנת עסקה", type: "linear", tickformat: "d", automargin: true},
      yaxis: {title: mode === "volume" ? "עסקאות" : unit, automargin: true, gridcolor: "#edf1f1"},
      legend: {orientation: "h", y: -0.22}, hovermode: "closest", bargap: 0.12
    };
    // Keep endpoint years visible on narrow screens as well as wide charts.
    var ticks = years.filter(function (_, i) { return i === 0 || i === years.length - 1 || i % Math.max(1, Math.ceil(years.length / 6)) === 0; });
    layout.xaxis.tickmode = "array";
    layout.xaxis.tickvals = ticks;
    layout.xaxis.ticktext = ticks.map(function (year) { return String(year) + (year >= options.partialYear ? "*" : ""); });
    var traces;
    var table;
    var headers;
    if (mode === "distribution") {
      var bins = insights.distribution || [];
      traces = [{type: "bar", name: "עסקאות", x: bins.map(function (b) { return (b.low + b.high) / 2; }),
        width: bins.map(function (b) { return (b.high - b.low) * 0.94; }), y: bins.map(function (b) { return b.count; }),
        marker: {color: "#186c72"}, textposition: "none", text: bins.map(function (b) { return number(b.low) + " – " + number(b.high) + "<br>" + escape(unit); }),
        hovertemplate: "%{text}<br>%{y:,} עסקאות<extra></extra>"}];
      layout.xaxis = {title: unit, type: "linear", automargin: true};
      layout.yaxis.title = "עסקאות";
      layout.yaxis.rangemode = "tozero";
      headers = ["מ־ (" + unit + ")", "עד", "עסקאות"];
      table = bins.map(function (b) { return [number(b.low), number(b.high), number(b.count)]; });
    } else {
      var hover = annual.map(function (row) {
        return row.year + (partial(row) ? " · שנה חלקית / כיסוי לא מלא" : "") + "<br>" + number(row.deals) + " עסקאות" +
          "<br>" + number(row.valid_prices) + " עם מדד מחיר תקין" +
          (mode === "trend" ? "<br>חציון: " + number(row.median) + " · " + escape(unit) + "<br>50% האמצעיים: " + number(row.p25) + " – " + number(row.p75) : "");
      });
      if (mode === "volume") {
        traces = [{type: "bar", name: "עסקאות", x: years, y: annual.map(function (r) { return r.deals; }), text: hover, textposition: "none",
          marker: {color: annual.map(function (r) { return partial(r) ? "#b7791f" : "#186c72"; })}, hovertemplate: "%{text}<extra></extra>"}];
        layout.yaxis.rangemode = "tozero";
      } else {
        // Separate closed ribbons prevent Plotly from filling across missing years.
        var segments = [];
        var segment = [];
        annual.forEach(function (row) {
          if (row.median == null) {
            if (segment.length) segments.push(segment);
            segment = [];
          } else segment.push(row);
        });
        if (segment.length) segments.push(segment);
        traces = segments.map(function (rows, index) {
          var reverse = rows.slice().reverse();
          return {type: "scatter", mode: "lines", name: "50% האמצעיים", legendgroup: "spread", legendrank: 2,
            x: rows.map(function (r) { return r.year; }).concat(reverse.map(function (r) { return r.year; })),
            y: rows.map(function (r) { return r.p25; }).concat(reverse.map(function (r) { return r.p75; })),
            line: {width: 0}, fill: "toself", fillcolor: "rgba(24,108,114,0.14)", showlegend: index === 0, hoverinfo: "skip"};
        });
        traces.push(
          {type: "scatter", mode: "lines+markers", name: "חציון", legendrank: 1, x: years, y: annual.map(function (r) { return r.median; }), text: hover,
            line: {color: "#186c72", width: 3}, connectgaps: false,
            marker: {size: 9, symbol: annual.map(function (r) { return r.low_sample ? "circle-open" : "circle"; }),
              color: annual.map(function (r) { return partial(r) ? "#b7791f" : "#186c72"; }), line: {width: 2}},
            hovertemplate: "%{text}<extra></extra>"}
        );
      }
      headers = ["שנה", "עסקאות", "עם מדד מחיר", "חציון (" + unit + ")", "רבעון תחתון", "רבעון עליון"];
      table = annual.map(function (r) { return [String(r.year) + (partial(r) ? "*" : ""), number(r.deals), number(r.valid_prices), number(r.median), number(r.p25), number(r.p75)]; });
    }
    return {traces: traces, layout: layout, headers: headers, rows: table,
      partial: mode !== "distribution" && annual.some(partial),
      hasData: mode === "distribution" ? insights.valid_price_deals > 0 : annual.some(function (r) { return mode === "volume" ? r.deals > 0 : r.valid_prices > 0; })};
  }

  function renderTable(spec, target) {
    target.innerHTML = '<table><thead><tr>' + spec.headers.map(function (h) { return '<th scope="col">' + escape(h) + '</th>'; }).join("") +
      '</tr></thead><tbody>' + spec.rows.map(function (row) { return '<tr>' + row.map(function (v) { return '<td>' + escape(v) + '</td>'; }).join("") + '</tr>'; }).join("") + '</tbody></table>';
  }

  window.NadlanInsights = {renderSummary: renderSummary, description: description, chartSpec: chartSpec, renderTable: renderTable};
})();
