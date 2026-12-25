"use strict";

window.openBudget = async function ({getJson, postJson, escapeHtml: esc}) {
  const el = id => document.getElementById("budget-" + id);
  const form = el("form"), state = el("state"), detail = el("detail");
  if (form.dataset.loaded) {
    requestAnimationFrame(()=>window.dispatchEvent(new Event("resize")));
    return;
  }
  form.dataset.loaded = "1";
  state.textContent = "טוען יישובים…";
  let meta;
  try {
    ({data: meta} = await getJson("api/budget"));
  } catch (error) {
    delete form.dataset.loaded;
    state.textContent = error.message + " אפשר לחזור ללשונית כדי לנסות שוב.";
    return;
  }
  const fmt = n => n == null ? "—" : typeof n === "number" ? n.toLocaleString("he-IL") : esc(String(n));
  const displayValue = (key,v) => fmt(key==="sqm" && v!=null ? Math.round(v) : v);
  const date = s => s.split("-").reverse().join(".");
  const extra = ["authority","council","metro"];
  const geo = ["district","region","zone","kind",...extra];
  const labels = {district:"מחוז",region:"נפה",zone:"אזור טבעי",kind:"צורת יישוב",types:"סוג הנכס",
    authority:"סוג רשות",council:"מועצה אזורית",metro:"מטרופולין",
    include:"בחירת יישובים",exclude:"למעט יישובים"};
  const names = meta.cities.map(c => c.name);
  const selected = {};
  let query, result, original, rows, revision = 0, sort = "count", direction = -1;
  const ranges = [["rooms","חדרים",0.5,0.5],["area","שטח במ״ר",0,"any"],
    ["sqm","מחיר למ״ר (₪)",0,1],["floor","קומה",-10,1],["age","גיל בניין בעת המכירה",0,1]];
  el("ranges").innerHTML += ranges.map(([name,label,min,step]) =>
    '<fieldset><legend>'+label+'</legend><div>'+["min","max"].map((key,i) =>
      '<input type="number" name="'+name+'_'+key+'" min="'+min+'" step="'+step+'" placeholder="'+
      (i ? "עד" : "מ־")+'" aria-label="'+label+(i ? " עד" : " מ־")+'">').join("")+'</div></fieldset>').join("") +
    '<label>'+(meta.full_only ? "מצב הבניין במכירה" : "סיווג העסקה")+
    '<select name="project"><option value="">הכול</option>'+(meta.full_only ?
      '<option value="future">שנת בנייה עתידית</option><option value="new">גיל 0–2</option>'+
      '<option value="recent">גיל 3–10</option><option value="veteran">מעל 10 שנים</option>'+
      '<option value="old">כל הבניינים מעל שנתיים</option><option value="unknown">שנת בנייה לא ידועה</option>' :
      '<option value="new">פרויקט חדש</option><option value="old">יד שנייה</option>')+'</select></label>'+
    '<label>איכות העסקאות<select name="quality"><option value="market">בדיקת מחיר ושטח</option>'+
    '<option value="all">ללא בדיקת מחיר ושטח</option></select></label>';
  const unknown = meta.cities.filter(c=>c.kind==="לא מסווג").length;
  el("coverage").textContent = "עסקאות שבוצעו עד "+date(meta.latest)+" · ייתכן דיווח חלקי בחודשים האחרונים. אין כאן מודעות למכירה.";
  const partial = el("include-partial");
  el("sales-default").hidden = !meta.full_only;
  if(!meta.full_only) el("sales-options").querySelector("summary").textContent="איך מסננים עסקאות?";
  partial.disabled = partial.parentElement.hidden = !meta.full_only;
  const corrected = el("include-corrected");
  corrected.disabled = corrected.parentElement.hidden = !meta.full_only;
  el("method").textContent = (meta.full_only ? "ברירת המחדל היא מכירות מלאות בלבד. כשכוללים מכירות חלקיות, התקציב וכל מדדי המחיר מתייחסים לסכום העסקה מחולק בחלק שנמכר. עסקאות עם חלק לא ידוע או לא תקין נשארות מחוץ לחיפוש. כך גם מכירות חלקיות עם שווי מחושב מעל 250,000 ₪ למ״ר, או מעל 50 מיליון ₪ כשאין שטח אמין. אם בוחרים לכלול מחירים מתוקנים, משתמשים בסכום המדווח ללא חלוקה במכירה חלקית שתוקנה ובסכום המוצהר במכירה מלאה שתוקנה. בשני המקרים נדרשת התאמה לעסקאות דומות באזור. שנת הבנייה אינה מעידה בהכרח על רכישה מקבלן. " :
    "אין נתוני חלק נמכר במאגר זה. ")+"סיווג יישובים לפי הלמ״ס 2023. "+
    (unknown ? "ל־"+unknown+" שמות אין התאמה. אפשר לבחור בהם תחת ״לא מסווג״." : "");
  el("localities").innerHTML='<fieldset><legend>מספר תושבים ביישוב</legend><div>'+
    '<input name="population_min" min="0" type="number" placeholder="מ־" aria-label="מינימום תושבים">'+
    '<input name="population_max" min="0" type="number" placeholder="עד" aria-label="מקסימום תושבים"></div></fieldset>';
  el("socio").hidden=!meta.clusters;
  const low=form.elements.cluster_min, high=form.elements.cluster_max;
  low.disabled=high.disabled=!meta.clusters;
  el("high").onclick=()=>{low.value=8;high.value="";invalidate();};
  el("ranked").onclick=()=>{low.value=1;high.value=10;invalidate();};
  const maxPrice=form.elements.price_max;
  const priceValue=()=>Number(maxPrice.value.replaceAll(",",""));
  const formatPrice=n=>n.toLocaleString("en-US");
  maxPrice.oninput=()=>{
    const valid=/^[0-9,]+$/.test(maxPrice.value) && priceValue()>0 && priceValue()<=1e10;
    maxPrice.setCustomValidity(valid?"":"הזינו תקציב חיובי עד 10 מיליארד ₪");
    if(valid) {
      const offset=maxPrice.value.slice(maxPrice.selectionStart).replaceAll(",","").length;
      maxPrice.value=formatPrice(priceValue());
      let i=maxPrice.value.length, left=offset;
      while(left && i>0) if(maxPrice.value[--i]!==",") left--;
      maxPrice.setSelectionRange(i,i);
    }
  };
  for(const b of form.querySelectorAll("[data-add]")) b.onclick=()=>{
    maxPrice.value=formatPrice(Math.max(1,Math.min(1e10,(priceValue()||0)+Number(b.dataset.add))));
    maxPrice.setCustomValidity("");invalidate();
  };
  el("primary").append(...Array.from(el("ranges").querySelectorAll("fieldset")).slice(0,2));
  const resultsView=window.budgetView({el,fmt});
  const geography=window.budgetGeography({resultsView,meta,form,el,fmt,getJson,postJson,invalidate,
    singleCity:()=>selected.include.size===1?[...selected.include][0]:null,
    drill:(row,link,area)=>showCity(row.city,1,row.count?"hits":"eligible",null,link,area)});
  const matches = c => geography.matches(c) && geo.every(k => !selected[k].size || selected[k].has(c[k]));
  const inScope = c => matches(c) && (!selected.include.size || selected.include.has(c.name)) && !selected.exclude.has(c.name);
  function priceLabel() {
    const max = priceValue(), min = +form.elements.price_min.value;
    if(!max) return "יש להזין תקציב";
    return (min ? "\u2066"+fmt(min)+" – "+fmt(max)+"\u2069" : "עד "+fmt(max))+" ₪"+(max>=1e6?" · "+fmt(max/1e6)+" מיליון":"");
  }
  function updateScope(count) {
    el("scope").textContent=geography.spatial()?"לפי המפה":count===1?"יישוב אחד":fmt(count)+" יישובים";
  }
  function invalidate() {
    el("validation").hidden=true;
    el("area-message").textContent="";
    original = null;
    revision++;
    el("results").hidden = detail.hidden = true;
    state.textContent = "";
    updateScope(meta.cities.filter(inScope).length);
    el("price").textContent = priceLabel();
    const skipAge=["future","unknown"].includes(form.elements.project.value);
    for(const input of [form.elements.age_min,form.elements.age_max]) input.disabled=skipAge;
    for (const box of form.querySelectorAll("details[data-key]")) {
      const key = box.dataset.key;
      const values = [...selected[key]];
      box.querySelector("summary").textContent = labels[key]+" · "+(values.length ? values.join(", ") : key==="exclude" ? "ללא" : "הכול");
      if (box.open && !box.contains(document.activeElement)) box.refresh();
    }
    geography.refresh();
    library.chips();
  }
  for (const key of Object.keys(labels)) {
    selected[key] = new Set();
    const options = [...new Set(key==="types" ? meta.types : geo.includes(key) ? meta.cities.map(c=>c[key]) : names)]
      .filter(v=>key!=="council" || v!=="לא מסווג").sort((a,b)=>a.localeCompare(b,"he"));
    const box = document.createElement("details");
    box.dataset.key = key;
    box.innerHTML = '<summary></summary><input type="search" placeholder="חיפוש" aria-label="חיפוש '+labels[key]+'"><div></div>';
    const input = box.querySelector("input"), list = box.querySelector("div");
    if(key==="include") {
      input.placeholder="הקלידו שם וסמנו יישוב אחד או יותר";
      input.enterKeyHint="done";
      const done=document.createElement("button");
      done.type="button";done.className="secondary";done.textContent="סיום בחירה";
      done.onclick=()=>{
        const text=input.value.trim();
        if(text && !list.querySelector("input:checked")) {
          const choices=[...list.querySelectorAll("input")];
          const choice=choices.find(c=>c.value===text) || (choices.length===1 && choices[0]);
          if(!choice) {
            input.setCustomValidity("סמנו יישוב מהרשימה או שנו את החיפוש.");
            input.reportValidity();
            return;
          }
          choice.click();
        }
        box.open=false;
        box.querySelector("summary").focus();
      };
      box.append(done);
      input.onkeydown=e=>{
        if(e.key==="Enter" && !e.isComposing) {e.preventDefault();done.click();}
      };
    }
    input.oninput = event => {event.stopPropagation(); input.setCustomValidity(""); box.refresh();};
    box.refresh = function () {
      const allowed = geo.includes(key) || key==="types" ? null : new Set(meta.cities.filter(matches).map(c=>c.name));
      list.innerHTML = options.filter(v => (!allowed || allowed.has(v) || selected[key].has(v)) && v.includes(input.value.trim()))
        .map(v => '<label><input type="checkbox" value="'+esc(v)+'" '+(selected[key].has(v)?"checked":"")+'>'+esc(v)+'</label>').join("");
      if(!list.childElementCount) list.innerHTML='<p role="status">אין התאמות. נסו שם אחר או בדקו את מסנני המיקום.</p>';
    };
    box.ontoggle = () => {
      if (box.open) box.refresh();
      else {list.replaceChildren(); input.value="";input.setCustomValidity("");}
    };
    list.oninput = event => {
      input.setCustomValidity("");
      const {value,checked} = event.target;
      selected[key][checked?"add":"delete"](value);
      if(key==="include" && !checked && input.value) {
        input.value="";
        box.refresh();
      }
      if (checked && ["include","exclude"].includes(key)) selected[key==="include"?"exclude":"include"].delete(value);
    };
    el(key==="include"?"primary":extra.includes(key)?"localities":"pickers").append(box);
  }
  el("clear-geo").onclick=()=>{
    for(const key of extra) selected[key].clear();
    for(const input of el("geo").querySelectorAll("input:not([type=checkbox])")) input.value="";
    geography.reset();
    invalidate();
  };
  el("area-name").oninput=e=>e.stopPropagation();
  el("area-name").onkeydown=e=>{
    if(e.key==="Enter") {e.preventDefault();el("save-area").click();}
  };
  form.oninput = invalidate;
  form.addEventListener("invalid",e=>{
    for(let p=e.target.parentElement;p && p!==form;p=p.parentElement) if(p.tagName==="DETAILS") p.open=true;
  },true);
  form.addEventListener("keydown", event => {
    if (event.target.type === "search" && event.key === "Enter") event.preventDefault();
  });
  form.onreset = () => {
    maxPrice.setCustomValidity("");
    form.querySelectorAll("details[data-key] input[type=search]").forEach(i=>i.setCustomValidity(""));
    geography.reset();
    Object.values(selected).forEach(s=>s.clear());
    form.querySelectorAll("details").forEach(d=>{d.open=false;});
    el("mode").value="summary";
    el("metric").value="area";
    el("target").value="25%";
    el("cell-min").value="5";
    el("shade").checked=true;
    el("others").checked=el("hide-small").checked=false;
    queueMicrotask(invalidate);
  };
  form.querySelectorAll("[data-ratio]").forEach(button=>button.onclick=()=>{
    form.elements.price_min.value = Math.round(+button.dataset.ratio * priceValue()) || "";
    invalidate();
  });
  const mode = el("mode"), metric = el("metric"), target = el("target");
  const others = el("others"), cellMin = el("cell-min"), hideSmall = el("hide-small"), shade = el("shade");
  const sum = items => items.reduce((n,r)=>n+r.count,0);
  const deals = n => n===1 ? "עסקה אחת" : fmt(n)+" עסקאות";
  const money = n => `<bdi>${fmt(n)} ₪</bdi>`;
  const share = r => Math.round(1000*r.count/r.total)/10;
  const summary = {city:"יישוב", count:"בטווח", total:"לפני סינון מחיר", share:"בטווח (%)", price:"מחיר (₪)",
    area:"מ״ר", rooms:"חדרים", sqm:"₪ למ״ר", age:"גיל בניין", future:"בנייה עתידית"};
  const threshold = () => cellMin.validity.valid ? Number(cellMin.value) : 5;
  const coverage = () => parseInt(target.value,10);
  function columns() {
    if (mode.value==="summary") return {city:"יישוב",...(query.origin?{distance:"ק״מ"}:{}),
      ...summary,...(query.include_partial?{price:"שווי חציוני לנכס שלם (₪)",partial_count:"מכירות חלקיות בטווח"}:{}),
      ...(query.include_corrected?{corrected_count:"מחירים מתוקנים בטווח"}:{}),
      ...(query.areas.length?{estimated:"שיוך לפי גוש"}:{}),
      ...(query.pin || query.polygon ? {parcel_only:"מיקום לפי חלקה בלבד"} : {})};
    if (mode.value==="targets") return {
      city:"יישוב", total:"לפני סינון מחיר", count:"בטווח", share:"בטווח (%)",
      required:"תקרה לכיסוי "+target.value+" (₪)", gap:"תוספת נדרשת (₪)",
      ...Object.fromEntries([10,25,50,75].filter(p=>p!==coverage()).map(p=>["p"+p,p+"% (₪)"]))
    };
    const keys = [...new Set(rows.flatMap(r=>Object.keys(r.groups)))].sort((a,b)=>a-b);
    return {city:"יישוב", count:"בטווח", ...Object.fromEntries(keys.map(k=>["r"+k,k+" חד׳"]))};
  }
  function cell(row,k) {
    const group = row.groups[k.slice(1)];
    if(!group) return {};
    const key=metric.value;
    const sample = key==="target" || key==="share" ? group.total :
      group[(key==="sqm" ? "area" : key)+"_n"] ?? group.count;
    const small = sample < threshold();
    const raw = key==="share" ? share(group) : group[key];
    return {group,sample,small,value: small && hideSmall.checked ? null : raw};
  }
  const roomColumn = k => /^r\d/.test(k);
  function value(row,k) {
    if(roomColumn(k)) return cell(row,k).value;
    if(k==="share") return share(row);
    if(k==="required") return row.targets[coverage()];
    if(k==="gap") return Math.max(0,row.targets[coverage()]-query.price_max);
    if(/^p\d/.test(k)) return row.targets[k.slice(1)];
    return row[k];
  }
  function describeView() {
    const matrix=mode.value==="rooms", budgets=mode.value==="targets";
    for(const input of [metric,cellMin,hideSmall,shade]) input.parentElement.hidden=!matrix;
    target.parentElement.hidden=!budgets;
    const hints = {
      summary:"החציונים מבוססים על הערכים הידועים בטווח המחיר. בנייה עתידית נספרת בנפרד מגיל הבניין. לחצו על יישוב לפירוט.",
      targets:"התקרה היא המחיר הנמוך ביותר שכיסה לפחות את השיעור הנבחר מכל העסקאות ביישוב, ללא שני גבולות המחיר. התוספת מחושבת ביחס לתקציב המרבי. לחצו על יישוב לכל עסקאות ההשוואה.",
      rooms:"לחצו על תא לפירוט. מתחת לערך מופיע גודל המדגם ששימש לחישוב. קו מקווקו וסימון △ מציינים מדגם קטן. מקף מציין ערך חסר או מוסתר."
    };
    const extra = metric.value==="target" ? " התקציב לתא מחושב לפני סינון המחיר." :
      metric.value==="share" ? " השיעור מחושב מתוך העסקאות באותו מספר חדרים לפני סינון המחיר." :
      " החישוב כולל עסקאות בטווח בלבד.";
    el("hint").textContent = (query.include_partial ? "המחירים מחושבים לנכס שלם. כל דיווח חלקי נספר בנפרד. " : "")+hints[mode.value]+(matrix ? extra+
      (shade.checked ? " רקע כחול כהה יותר מציין ערך גבוה יותר בטבלה." : "") :
      " השיעור בטווח מחושב מתוך העסקאות שעומדות בכל שאר המסננים.");
  }
  function roomCell(row,k,index,range) {
    const {group,sample,small,value:v}=cell(row,k);
    if(!group) return "<td>—</td>";
    const level = range && v!=null && range.max>range.min ?
      Math.round(3*(v-range.min)/(range.max-range.min)) : 0;
    const shareMode=metric.value==="share";
    const support=shareMode ? fmt(group.count)+" מתוך "+fmt(group.total) :
      sample===0 && group.count>0 ? "אין נתון" : deals(sample);
    const shown=displayValue(metric.value,v);
    const label=`${fmt(row.city)}, ${k.slice(1)} חדרים, ${fmt(metric.selectedOptions[0].textContent)}, ${shown}, ${support}`;
    return `<td class="budget-room shade-${level}${small?" small-sample":""}">
      <button data-row="${index}" data-room="${k.slice(1)}" aria-label="${label}${small?", מדגם קטן":""}">
        ${shown}<small>${small?"△ ":""}${support}</small>
      </button></td>`;
  }
  function rankZones(page=0) {
    const box=el("zones"), coverage=result.cluster_coverage;
    box.hidden=!coverage;
    if(!coverage) return;
    const all=rows.flatMap(row=>(row.zones||[]).map(z=>({...z,city:row.city})));
    const key=el("zone-sort").value;
    const ranked=all.filter(z=>z.count>=5 || el("zone-small").checked)
      .sort((a,b)=>(a[key]==null)-(b[key]==null)||(key==="price"?1:-1)*(a[key]-b[key])||b.count-a.count||b.cluster-a.cluster);
    const headers=["יישוב","אזור 2011","אשכול","עסקאות","חציון ₪","חציון מ״ר","חדרים","חציון ₪ למ״ר","לפי חלקה בלבד"];
    const cells=z=>[z.city,z.zone%10000,z.cluster,z.count,z.price,z.area,z.rooms,z.unit==null?null:Math.round(z.unit),z.parcel];
    const start=page*10, visible=ranked.slice(start,start+10);
    box.querySelector("p").textContent=fmt(ranked.length)+" מתוך "+fmt(all.length)+" אזורים ביישובים המוצגים. "+
      "לפני סינון לפי אשכול וסף יישובי, ל־"+fmt(coverage.missing)+" מתוך "+deals(coverage.total)+" לא נמצא שיוך. "+
      "לחצו על יישוב לפירוט העסקאות באזור. △ מדגם קטן. האשכול לפי מדד 2021 וגבולות 2011.";
    const table=box.querySelector(".table-wrap");
    table.innerHTML=visible.length?"<table><thead><tr>"+headers.map(h=>"<th scope='col'>"+h+"</th>").join("")+"</tr></thead><tbody>"+
      visible.map((z,i)=>"<tr>"+cells(z).map((v,j)=>"<td>"+(j?fmt(v)+(j===3&&z.count<5?" △":""):
        '<button class="secondary" data-zone="'+i+'">'+fmt(v)+'</button>')+"</td>").join("")+"</tr>").join("")+"</tbody></table>":
        (all.length?"כל האזורים במדגם קטן. סמנו הצגת אזורים עם פחות מ־5 עסקאות.":"אין אזורים להצגה בבחירה הנוכחית.");
    table.onclick=e=>{
      const b=e.target.closest("[data-zone]");
      if(b) {const z=visible[b.dataset.zone];showCity(z.city,1,"hits",null,b,null,z.zone);}
    };
    const prev=el("zone-prev"),next=el("zone-next");
    prev.parentElement.hidden=ranked.length<=10;
    prev.disabled=!page;next.disabled=start+10>=ranked.length;
    prev.nextElementSibling.textContent="עמוד "+(page+1)+" מתוך "+Math.ceil(ranked.length/10);
    prev.onclick=()=>rankZones(page-1);next.onclick=()=>rankZones(page+1);
    el("zone-export").disabled=!ranked.length;
    el("zone-export").onclick=()=>exportSheet([headers,...ranked.map(cells)],"budget-areas.xml");
  }
  el("zone-sort").onchange=el("zone-small").onchange=()=>rankZones();
  function render() {
    rows=others.checked ? result.rows.concat(result.others) : result.rows.slice();
    el("analyze").hidden=!query.map_facts || !sum(rows);
    const single=rows.filter(r=>r.count);
    const open=el("open-city");
    open.hidden=single.length!==1;
    if(!open.hidden) {
      open.textContent="עסקאות ב"+single[0].city;
      open.onclick=()=>showCity(single[0].city,1,"hits",null,open);
    }
    geography.display(rows,query,others.checked);
    rankZones();
    describeView();
    const cols=Object.entries(columns());
    if(!cols.some(([k])=>k===sort)) {sort="count"; direction=-1;}
    rows.sort((a,b)=>{
      const x=value(a,sort), y=value(b,sort);
      if (x==null || y==null) return (x==null)-(y==null);
      return direction*(typeof x==="string" ? x.localeCompare(y,"he") : x-y);
    });
    el("export").disabled=!rows.length;
    const table=el("table");
    if(!rows.length) {
      table.innerHTML='<p>אין יישובים שעוברים את הסף. אפשר להציג גם יישובים מתחת לסף או לשנות את החיפוש.</p>';
      return;
    }
    let range;
    if(mode.value==="rooms" && shade.checked) {
      range={min:Infinity,max:-Infinity};
      for(const row of rows) for(const k of Object.keys(row.groups)) {
        const v=cell(row,"r"+k).value;
        if(v!=null) {range.min=Math.min(range.min,v); range.max=Math.max(range.max,v);}
      }
    }
    const header=cols.map(([k,label])=>`<th scope="col"${sort===k?' aria-sort="'+(direction>0?"ascending":"descending")+'"':""}>
      <button data-sort="${k}">${label}${sort===k?(direction>0?" ↑":" ↓"):""}</button></th>`).join("");
    const body=rows.map((row,i)=>'<tr data-city-index="'+i+'">'+cols.map(([k])=>{
      if(k==="city") {
        const tag=row.count===0 ? "אין בטווח" : row.count<query.minimum ? "מתחת לסף" : "";
        return `<td><button data-row="${i}">${fmt(row.city)}</button>${row.mapped?'<button type="button" class="focus-city" data-zoom="'+i+'" aria-label="מיקוד המפה ב'+fmt(row.city)+'">◎</button>':""}${tag?'<small class="budget-tag">'+tag+'</small>':""}</td>`;
      }
      if(roomColumn(k)) return roomCell(row,k,i,range);
      const v=value(row,k);
      const smallBase=k==="required" && row.total<query.minimum;
      const note=smallBase ? '<small class="budget-tag">△ מדגם קטן</small>' : "";
      return "<td>"+(k==="gap" && v===0 ? "אין צורך בתוספת" : displayValue(k,v))+note+"</td>";
    }).join("")+"</tr>").join("");
    table.innerHTML=`<table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table>`;
    table.scrollTop=0;
  }
  function clearDetail() {
    revision++;
    detail.hidden=true;
    detail.replaceChildren();
  }
  for(const name of ["pointerover","focusin","pointerleave","focusout"]) el("table").addEventListener(name,e=>{
    const index=e.target.closest("[data-city-index]")?.dataset.cityIndex;
    resultsView.highlight(["pointerleave","focusout"].includes(name)?null:rows?.[index]?.city);
  });
  el("table").onclick = event => {
    const button=event.target.closest("button");
    if(!button) return;
    const {sort:key,row,room,zoom}=button.dataset;
    if(zoom!=null) return resultsView.focusCity(rows[zoom].city);
    if(key) {
      direction=key===sort?-direction:key==="city"?1:-1;
      sort=key;
      render();
      el("table").querySelector('[data-sort="'+key+'"]').focus({preventScroll:true});
    }
    if(row!=null) {
      const current=rows[row];
      const eligible=mode.value==="targets" || (room && ["share","target"].includes(metric.value)) ||
        !(room ? current.groups[room] : current).count;
      showCity(current.city,1,eligible?"eligible":"hits",room,button);
    }
  };
  for(const control of [mode,metric,target,others,cellMin,hideSmall,shade]) {
    control.onchange=()=>{
      if(control===cellMin && !cellMin.reportValidity()) return;
      if(control===mode || control===metric) {
        sort=mode.value==="targets" ? "total" : "count";
        direction=-1;
        if(mode.value==="targets") others.checked=true;
      }
      clearDetail();
      render();
    };
  }

  async function showCity(city,page,scope,room,trigger,area,zone) {
    const token=++revision;
    const filters={...query,detail:city,page,scope};
    if(room!=null) filters.detail_rooms=Number(room);
    if(area!=null) filters.detail_area=area;
    if(zone!=null) filters.detail_zone=zone;
    detail.hidden=false;
    detail.textContent="טוען עסקאות…";
    jumpTo(detail);
    try {
      const {data}=await postJson("api/budget",filters);
      if(token!==revision) return;
      const prices=query.include_partial || query.include_corrected ? {price_ils:"סכום העסקה (₪)",sale_portion:"חלק נמכר",price:"שווי מחושב לנכס שלם (₪)"} : {price:"מחיר (₪)"};
      if(query.include_corrected) prices.price_review_note="בסיס התיקון";
      const fields={date:"תאריך",address:"כתובת",type:"סוג נכס",...prices,rooms:"חדרים",area:"מ״ר",floor:"קומה",age:"גיל בניין"};
      if(data.rows.some(r=>!r.address_status && r.inferred_location)) fields.inferred_location="שיוך כתובת או קומה";
      if(query.areas.length) fields.stat_area="אזור סטטיסטי";
      if(result.cluster_coverage) {
        fields.zone11="אזור 2011";fields.cluster="אשכול";
      }
      if(query.pin || query.polygon || result.cluster_coverage) fields.basis="מקור המיקום";
      if(query.pin) fields.meters="מטרים ממוצא 1";
      if(scope==="flagged" || query.quality==="all") fields.reason="סיבת סימון";
      const title={hits:"בטווח המחיר",eligible:"לפני סינון מחיר",flagged:"עסקאות שסומנו בטווח המחיר"}[scope];
      if(scope==="eligible") fields.inRange="בטווח המחיר";
      const format=(r,k)=>k==="date" ? date(r.date) : k==="age" && r.future ? "בנייה עתידית" :
        k==="sale_portion" ? (r.sale_portion*100).toLocaleString("he-IL",{maximumFractionDigits:6})+"%" :
        k==="floor" ? fmt(r.floor ?? r.floor_text) :
        k==="inferred_location" ? (r.inferred_location?fmt(r.location_note || "שיוך משוער"):"—") :
        k==="basis" ? ["—","התאמה לעסקה","תת־חלקה","חלקה בלבד"][r.basis] :
        k==="zone11" ? r.zone11%10000 :
        k==="stat_area" ? (r.stat_area%10000)+(r.stat_area_basis==="gush_majority"?" (משוער לפי גוש)":"") :
        k==="inRange" ? (r.price>query.price_max?"מעל התקרה":r.price<(query.price_min||0)?"מתחת למינימום":"כן") :
        k==="reason" && !r.reason ? "—" : fmt(r[k]);
      const pages=Math.ceil(data.total/50);
      detail.innerHTML=`<div class="budget-bar"><h3>${fmt(city)}${zone?" · אזור 2011 מס׳ "+zone%10000:""}${room?" · "+room+" חדרים":""}${area?" · אזור "+area%10000:""} · ${title} · ${deals(data.total)}</h3>
        <button class="secondary" data-close>חזרה לתוצאות</button></div>
        ${pages>1?'<div class="budget-bar"><button data-step="-1" '+(page===1?"disabled":"")+'>הקודם</button> עמוד '+page+' מתוך '+pages+
        ' <button data-step="1" '+(page===pages?"disabled":"")+'>הבא</button></div>':""}
        <div class="table-wrap budget-sale-list" tabindex="0" aria-label="פירוט עסקאות"><table><thead><tr>
        ${Object.values(fields).map(h=>'<th scope="col">'+h+'</th>').join("")}${data.rows[0]?.map_id!=null?'<th scope="col">פעולות</th>':""}</tr></thead><tbody>
        ${data.rows.map(r=>'<tr>'+Object.keys(fields).map(k=>'<td data-field="'+k+'" data-label="'+fields[k]+'">'+format(r,k)+window.NadlanLocation.badge(r,k)+'</td>').join("")+'</tr>').join("")}
        </tbody></table></div>`;
      if(data.rows[0]?.map_id!=null) resultsView.linkDetails(detail,city,data.rows);
      detail.querySelector("[data-close]").onclick=()=>{
        clearDetail();
        (trigger.isConnected?trigger:el("table")).focus();
      };
      detail.querySelectorAll("[data-step]").forEach(b=>b.onclick=()=>showCity(city,page+Number(b.dataset.step),scope,room,trigger,area,zone));
      detail.scrollIntoView({block:"start"});
    } catch(error) {if(token===revision) detail.textContent=error.message;}
  }
  function showResults() {
    const {rows:matches,others:below,scenarios,flagged,start,end}=result;
    const hits=sum(matches);
    state.textContent="תוצאות מ־"+date(start)+" עד "+date(end)+" · "+(matches.length===1?matches[0].city:fmt(matches.length)+" יישובים")+
      " · לפחות "+deals(query.minimum)+" ליישוב"+(!query.map_facts?" · "+deals(hits):"")+
      (query.include_partial ? " · "+fmt(matches.reduce((n,r)=>n+r.partial_count,0))+" מכירות חלקיות לפי שווי נכס שלם" : "")+
      (query.include_corrected ? " · מחירים מתוקנים "+fmt(matches.reduce((n,r)=>n+r.corrected_count,0)) : "");
    const audit=el("audit");
    audit.hidden=!flagged.length;
    audit.open=false;
    audit.querySelector("summary").textContent=(query.quality==="market" ? "הושמטו בבדיקת המחיר והשטח" : "סומנו ונשארו בחיפוש")+
      " · "+deals(sum(flagged))+" בטווח המחיר בכל היישובים שנבדקו";
    audit.querySelector("div").innerHTML=flagged.map((f,i)=>
      `<p><button class="secondary" data-audit="${i}">${fmt(f.city)} · ${fmt(f.count)}</button>
      ${Object.entries(f.reasons).map(([reason,n])=>fmt(reason)+" ("+fmt(n)+")").join(" · ")}</p>`).join("");
    const alternative=s=>s.field?({
      rooms_min:"מ־"+s.value+" חדרים",area_min:"מ־"+s.value+" מ״ר",age_max:"גיל עד "+s.value+" שנים",
      radius_max:(query.origins?.length?"מוצא 1 · ":"")+"עד "+s.value+" ק״מ"
    })[s.field]:money(s.ceiling);
    el("restore").hidden=!original;
    el("scenarios").innerHTML=`<div class="budget-bar"><h3>מה ישתנה אם אגמיש תנאי אחד?</h3>
      <button class="secondary" id="budget-jump">חזרה לטבלת ההשוואה</button></div>
      <div class="budget-options"><article><span>התקציב הנוכחי</span><strong>${money(query.price_max)}</strong>
      <span>${fmt(matches.length)} יישובים · ${deals(hits)}</span>
      <span>${query.price_min?"המחיר המזערי נשאר "+money(query.price_min):"ללא מחיר מינימלי"}</span></article>
      ${scenarios.map((s,i)=>`<article><span>${s.field?"באותו תקציב":"תוספת של "+s.percent+"% · "+money(s.ceiling-query.price_max)}</span>
        <strong>${alternative(s)}</strong><span>${fmt(s.count)} יישובים · ${deals(s.deals)}</span>
        <span>${s.deals===hits?"אין עסקאות נוספות":deals(Math.abs(s.deals-hits))+(s.deals>hits?" יותר":" פחות")+" ביישובים שעוברים את הסף"}</span>
        ${s.cities.length ? '<details><summary>יישובים שנוספו ('+fmt(s.cities.length)+')</summary>'+s.cities.map(fmt).join(" · ")+'</details>' :
        '<span>אין יישובים נוספים</span>'}
        <button class="secondary" data-apply="${i}">חיפוש לפי התנאי הזה</button></article>`).join("")}</div>`;
    const empty=!matches.length && !below.length;
    el("result-options").hidden=el("result-map").hidden=el("workspace").hidden=empty;
    el("tools").hidden=el("table").hidden=empty;
    el("scenarios").hidden=(!scenarios.length || (empty && !scenarios.some(s=>s.deals))) && !original;
    el("jump").hidden=empty;
    el("flex").hidden=el("scenarios").hidden;
    el("to-zones").hidden=empty || !result.cluster_coverage;
    if(empty) state.textContent+=". אין עסקאות להשוואה. נסו להרחיב את התקופה או לשנות את מסנני הנכס.";
    others.parentElement.hidden=!below.length;
    others.parentElement.querySelector("span").textContent="הצגת עוד "+fmt(below.length)+
      " יישובים מתחת לסף, כולל "+fmt(below.filter(r=>!r.count).length)+" ללא עסקאות בטווח";
    el("results").hidden=false;
    if(!empty) render();
    else {
      el("cards").replaceChildren();rows=[];
      el("zones").hidden=el("analyze").hidden=el("open-city").hidden=true;
    }
    el("distribution").hidden=empty || !query.map_facts;
    if(!hits && sum(below)) state.textContent+=" · "+deals(sum(below))+" מתחת לסף. סמנו ״הצגת עוד״ כדי לראות אותן.";
    if(!hits && !sum(below) && below.length) state.textContent+=" · יש עסקאות להשוואה מחוץ לטווח המחיר. נסו להרחיב את התקציב.";
    jumpTo(state);
  }
  function jumpTo(target) {
    target.focus({preventScroll:true});
    target.scrollIntoView({block:"start"});
  }
  el("edit").onclick=()=>jumpTo(maxPrice);
  el("flex").onclick=()=>jumpTo(el("scenarios"));
  el("to-zones").onclick=()=>jumpTo(el("zones"));
  el("audit").onclick=event=>{
    const b=event.target.closest("[data-audit]");
    if(b) showCity(result.flagged[b.dataset.audit].city,1,"flagged",null,b);
  };
  el("analyze").onclick=()=>window.budgetTrend({rows,query,start:result.start,end:result.end,fmt,postJson,below:others.checked});
  el("restore").onclick=()=>{
    if(!original) return;
    clearDetail();
    ({query,result}=original);
    original=null;
    syncScenario();
    showResults();
  };
  el("scenarios").onclick=event=>{
    const b=event.target.closest("button");
    if(!b) return;
    if(b.id==="budget-jump") {
      resultsView.table();
      mode.focus();
      el("tools").scrollIntoView({block:"start"});
    } else {
      const next=result.scenarios[b.dataset.apply];
      runSearch({...query,[next.field||"price_max"]:next.value??next.ceiling},true);
    }
  };
  function syncScenario() {
    for(const field of ["area_min","age_max","rooms_min","radius_max"]) form.elements[field].value=query[field]??"";
    maxPrice.value=formatPrice(query.price_max);
    el("price").textContent=priceLabel();
    geography.refresh();
    updateScope(meta.cities.filter(inScope).length);
    library.chips();
  }
  async function runSearch(filters,scenario=false) {
    clearDetail();
    const token=revision;
    const button=form.querySelector('[type="submit"]');
    button.disabled=true;
    el("results").hidden=true;
    state.textContent="מחפש עסקאות…";
    jumpTo(state);
    try {
      filters.map_points=filters.map_facts=Boolean(meta.points);
      const {data}=await postJson("api/budget",filters);
      if(token!==revision) return;
      if(!data.scenarios) throw new Error("הגרסה הפעילה אינה תומכת בהשוואת תקציבים. יש להפעיל מחדש את השרת המקומי המעודכן.");
      if(scenario && !original) original={query,result};
      query=filters;
      result=data;
      syncScenario();
      showResults();
    } catch(error) {
      if(token===revision) {
        state.textContent=error.message;
        jumpTo(state);
        if(scenario) el("results").hidden=false;
      }
    } finally {button.disabled=false;}
  }
  function warn(text) {
    const warning=el("validation");
    warning.hidden=false;warning.textContent=text;
    warning.scrollIntoView({block:"center"});
  }
  form.onsubmit = event => {
    event.preventDefault();
    invalidate();
    const cityBox=el("primary").querySelector("details");
    const typed=cityBox.querySelector("input[type=search]");
    if(cityBox.open && typed.value.trim() && !cityBox.querySelector("input:checked")) {
      typed.setCustomValidity("סמנו יישוב מהרשימה או מחקו את הטקסט לחיפוש ללא בחירת יישוב.");
      typed.reportValidity();
      return;
    }
    const filters=Object.fromEntries(Object.entries(selected).map(([key,set])=>[key,[...set]]));
    for(const [key,v] of new FormData(form)) {
      if(key==="include_partial" || key==="include_corrected") filters[key]=true;
      else if(v) filters[key]=["project","quality"].includes(key)?v:Number(v);
    }
    filters.price_max=priceValue();
    try {Object.assign(filters,geography.filters());}
    catch(error) {
      el("geo").open=true;
      warn(error.message);
      return;
    }
    for(const [field,label] of [["price","מחיר"],["radius","מרחק"],["population","אוכלוסייה"],["cluster","אשכול"],...ranges]) {
      if(filters[field+"_min"]>filters[field+"_max"]) {
        const fieldMin=form.elements[field+"_min"];
        const box=fieldMin.closest("details");
        if(box) box.open=true;
        fieldMin.setCustomValidity(label+" — ערך המינימום גבוה מהמקסימום.");
        fieldMin.reportValidity();
        fieldMin.setCustomValidity("");
        return;
      }
    }
    if(!meta.cities.some(inScope)) {
      warn("אין יישובים בבחירה. בדקו את מסנני המיקום ואת האזורים שנבחרו במפה.");
      return;
    }
    runSearch(filters);
  };
  el("export").onclick = () => {
    const cols=Object.entries(columns());
    const label=metric.selectedOptions[0].textContent;
    const headers=cols.flatMap(([k,h])=>roomColumn(k)?[h+" · "+label,h+" · גודל מדגם",h+" · עסקאות בטווח"]:[h]);
    const values=[headers,...rows.map(r=>cols.flatMap(([k])=>{
      if(!roomColumn(k)) return [value(r,k)];
      const c=cell(r,k);
      return [c.value,c.sample,c.group?.count];
    }))];
    exportSheet(values,"budget.xml");
  };
  function exportSheet(values,file) {
    const xml='<?xml version="1.0" encoding="UTF-8"?><?mso-application progid="Excel.Sheet"?>'+
      '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">'+
      '<Worksheet ss:Name="עסקאות"><Table>'+values.map(row=>'<Row>'+row.map(v=>v==null?'<Cell/>':
        '<Cell><Data ss:Type="'+(typeof v==="number"?"Number":"String")+'">'+esc(String(v))+'</Data></Cell>').join("")+
        '</Row>').join("")+'</Table></Worksheet></Workbook>';
    const link=document.createElement("a");
    link.href=URL.createObjectURL(new Blob([xml],{type:"application/vnd.ms-excel"}));
    link.download=file;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  };
  const library=window.budgetLibrary({el,form,meta,selected,labels,geography,invalidate,postJson,resultsView,fmt,priceValue,formatPrice});
  form.hidden=el("library").hidden=false;
  invalidate();
  window.addEventListener("hashchange", library.restoreLink);
  await library.restoreLink();
  document.dispatchEvent(new Event("budget-ready"));
};
