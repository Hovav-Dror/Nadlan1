"use strict";
window.budgetLibrary=function({el,form,meta,selected,labels,geography,invalidate,postJson,resultsView,fmt,priceValue,formatPrice}) {
  const message=el("message"), panel=el("bookmarks"), storageKey="nadlan:budget:1";
  const input=k=>form.elements.namedItem(k);
  const fields=[...form.querySelectorAll("[name]")];
  const names={cluster:"אשכול",price:"מחיר",sqm:"מחיר למ״ר",rooms:"חדרים",floor:"קומה",age:"גיל",area:"שטח",population:"תושבים",radius:"מרחק בק״מ"};
  let library;
  try {library=JSON.parse(localStorage.getItem(storageKey));} catch {}
  if(!Array.isArray(library?.items)||!Array.isArray(library?.stars)) library={items:[],stars:[]};
  function persist() {
    try {localStorage.setItem(storageKey,JSON.stringify(library));message.textContent="נשמר בדפדפן הזה.";}
    catch {message.textContent="האחסון המקומי חסום או מלא. השינויים זמניים בלבד.";}
    render();
    document.querySelectorAll("#panel-budget [data-favorite]").forEach(b=>b.syncFavorite());
    document.dispatchEvent(new Event("budget-saved"));
  }
  function capture() {
    if(!form.reportValidity()) throw Error("בדקו את הערכים בטופס.");
    const q={};
    for(const f of fields) {
      if(f.disabled || !f.value) continue;
      if(f.type==="checkbox") {
        if(f.checked) q[f.name]=true;
      } else q[f.name]=f.name==="price_max"?priceValue():f.type==="number"||f.name==="months"?+f.value:f.value;
    }
    for(const [k,s] of Object.entries(selected)) if(s.size) q[k]=[...s];
    return Object.assign(q,geography.filters());
  }
  function validate(q) {
    const invalid=()=>{throw Error("החיפוש אינו תואם לנתונים הנוכחיים.");};
    if(!q || !Number.isFinite(q.price_max) || q.price_max<=0 || q.price_max>1e10) invalid();
    const allowed=new Set([...fields.map(f=>f.name),...Object.keys(selected),...shapeKeys]);
    if(Object.keys(q).some(k=>!allowed.has(k))) invalid();
    for(const f of fields) if(f.name in q) {
      const v=q[f.name];
      if(f.name.startsWith("cluster_") && (!meta.clusters || !Number.isInteger(v)||v<1||v>10)) invalid();
      if(f.type==="checkbox") {
        if(typeof v!=="boolean" || (v && f.disabled)) invalid();
        continue;
      }
      if(f.tagName==="SELECT"?![...f.options].some(o=>o.value===String(v)):!Number.isFinite(v)) invalid();
    }
    for(const k of Object.keys(selected)) if(k in q) {
      const options=new Set(k==="types"?meta.types:meta.cities.map(c=>c[k==="include"||k==="exclude"?"name":k]));
      if(!Array.isArray(q[k])||q[k].some(v=>!options.has(v))) invalid();
    }
    const point=v=>Array.isArray(v)&&v.length===2&&v.every(Number.isFinite)&&v[0]>=28&&v[0]<=35&&v[1]>=33&&v[1]<=37;
    if(q.origin && !meta.cities.some(c=>c.name===q.origin)) invalid();
    if((q.pin||q.polygon)&&!meta.points) invalid();
    if(q.pin && (!point(q.pin)||q.polygon||!(q.radius_max>=.1&&q.radius_max<=500))) invalid();
    if((q.pin || q.polygon) && (q.areas?.length || q.origin)) invalid();
    if(q.strict_points!=null && typeof q.strict_points!=="boolean") invalid();
    if(q.radius_min>q.radius_max || q.cluster_min>q.cluster_max) invalid();
    if(q.origins!=null && (!q.pin || !Array.isArray(q.origins) || q.origins.length>4 ||
        q.origins.some(o=>!point(o?.pin)||!Number.isFinite(o.radius_max)||o.radius_max<.1||o.radius_max>500))) invalid();
    if(q.join!=null&&!["any","all"].includes(q.join)) invalid();
    if(q.holes!=null && (!(q.pin||q.polygon)||!Array.isArray(q.holes)||q.holes.length>4||
        q.holes.some(h=>!Array.isArray(h)||h.length<3||h.length>100||!h.every(point)))) invalid();
    if(q.areas?.length&&!meta.areas) invalid();
    if(q.polygon && (!Array.isArray(q.polygon)||q.polygon.length<3||q.polygon.length>100||!q.polygon.every(point))) invalid();
    if(!Array.isArray(q.areas)||q.areas.length>4000||q.areas.some(n=>!Number.isInteger(n)||!meta.cities.some(c=>c.point && c.code===Math.floor(n/10000)))) invalid();
  }
  async function apply(q) {
    try {
      validate(q);
      if(q.areas.length && window.L) await geography.loadAreas(q.areas);
      form.reset();
      for(const f of fields) if(f.name in q) {
        if(f.type==="checkbox") f.checked=q[f.name];
        else f.value=f.name==="price_max"?formatPrice(q.price_max):q[f.name];
      }
      for(const k of Object.keys(selected)) for(const v of q[k]||[]) selected[k].add(v);
      geography.restore(q);
      await Promise.resolve();
      invalidate();
      panel.hidden=true;el("saved").setAttribute("aria-expanded","false");
      message.textContent="החיפוש נטען.";
      form.requestSubmit();
    } catch(e) {message.textContent=e.message;}
  }
  function chips() {
    const box=el("chips");box.replaceChildren();
    function chip(text,remove) {
      const b=document.createElement("button");
      b.type="button";b.className="secondary";b.textContent=text+" ×";b.setAttribute("aria-label","הסרת "+text);
      b.onclick=()=>{remove();invalidate();};box.append(b);
    }
    for(const [key,s] of Object.entries(selected)) for(const v of s) chip(labels[key]+" · "+v,()=>s.delete(v));
    for(const [key,name] of Object.entries(names)) {
      const low=input(key+"_min"),high=input(key+"_max");
      if(low.disabled || !(low.value || key!=="price" && high.value)) continue;
      const text=key==="price"?"מ־"+fmt(+low.value):low.value&&high.value?low.value+"–"+high.value:low.value?"מ־"+low.value:"עד "+high.value;
      chip(name+" "+text,()=>{low.value="";if(key!=="price") high.value="";});
    }
    for(const k of ["quality","project","minimum","months"]) {
      const f=input(k);
      if(f.value!==({quality:"market",project:"",minimum:"5",months:"12"})[k]) chip(k==="minimum"?"סף "+f.value:f.selectedOptions[0]?.textContent,()=>{
        f.value=({quality:"market",project:"",minimum:"5",months:"12"})[k];
      });
    }
    for(const [id,label] of [["include-partial","מכירות חלקיות"],["include-corrected","מחירים מתוקנים"]]) {
      const checkbox=el(id);
      if(checkbox.checked && !checkbox.disabled) chip(label,()=>{checkbox.checked=false;});
    }
    const g=geography.geometry();
    if(g.polygon || "pin" in g || g.areas?.length) chip(g.polygon?"מצולע":g.areas?.length?g.areas.length+" אזורים":"נקודת מוצא",()=>geography.clearShape());
    el("socio").querySelector("summary").textContent="אשכול חברתי־כלכלי של אזור הנכס"+
      (input("cluster_min").value||input("cluster_max").value?" · "+(input("cluster_min").value||1)+" עד "+(input("cluster_max").value||10):"");
    const active=[...el("more").querySelectorAll("[name]")].filter(f=>!f.disabled && f.value && f.value!==({quality:"market",minimum:"5",months:"12"})[f.name]).length+
      [...el("pickers").querySelectorAll("[data-key]")].filter(b=>selected[b.dataset.key].size).length;
    el("more").querySelector("summary").textContent="תקופה, מחיר מינימלי ומסנני נכס"+(active?" ("+active+")":"");
  }
  const saveName=document.createElement("input");
  saveName.placeholder="שם לחיפוש (רשות)";saveName.maxLength=50;saveName.setAttribute("aria-label",saveName.placeholder);
  el("library").prepend(saveName);
  const shapeKeys=["pin","polygon","areas","origins","join","holes","strict_points","origin","radius_min","radius_max"];
  const areaName=el("area-name"), areaMessage=el("area-message");
  el("save-area").onclick=()=>{
    try {
      const q=geography.filters();
      if(!q.pin && !q.polygon && !q.areas.length) throw Error("בחרו שטח במפה לפני השמירה.");
      if(q.pin || q.origin) for(const key of ["radius_min","radius_max"]) if(input(key).value) q[key]=+input(key).value;
      validate({...q,price_max:1});
      const name=areaName.value.trim()||"שטח "+(library.items.length+1);
      library.items.unshift({name,q,areaOnly:true});areaName.value="";persist();
      areaMessage.textContent=name+" · "+message.textContent;
    } catch(e) {areaMessage.textContent=e.message;}
  };
  async function loadShape(q) {
    try {
      validate({...q,price_max:1});
      if(q.areas.length && window.L) await geography.loadAreas(q.areas);
      geography.restore(q);invalidate();
      panel.hidden=true;el("saved").setAttribute("aria-expanded","false");
      el("geo").open=el("select-map").open=true;
      message.textContent="השטח נטען. התקציב ומסנני הנכס נשמרו.";
      el("select-map").scrollIntoView({block:"start"});
    } catch(e) {message.textContent=e.message;}
  }
  el("save").onclick=()=>{
    try {
      const q=capture();
      const name=saveName.value.trim()||[(q.include||[]).join(", ")||(q.pin?"רדיוס":q.polygon?"מצולע":"חיפוש"),fmt(q.price_max)+" ₪"].join(" · ");
      library.items.unshift({name,q});saveName.value="";persist();
    } catch(e) {message.textContent=e.message;}
  };
  el("share").onclick=async()=>{
    try {
      const url=new URL(location.href);url.search="";
      url.hash="budget?"+new URLSearchParams({search:JSON.stringify(capture())});
      try {await navigator.clipboard.writeText(url.href);message.textContent="הקישור הועתק, כולל אזור החיפוש.";}
      catch {
        const field=document.createElement("input");field.value=url.href;field.readOnly=true;
        field.setAttribute("aria-label","קישור להעתקה");message.replaceChildren(field);field.select();
      }
    } catch(e) {message.textContent=e.message;}
  };
  function render() {
    el("saved").textContent="שמורים והשוואה ("+library.items.length+") · מועדפים ("+library.stars.length+")";
    panel.innerHTML='<h3>חיפושים שמורים בדפדפן הזה</h3><p>בחרו שטח במפה ולחצו על ״שמירת השטח להשוואה״. סמנו כאן 2–4 שטחים להשוואה לפי מסנני המחיר והנכס שבטופס. <a href="#compare" id="budget-compare-link">השוואה במפה ובגרף לפי רבעון</a></p>';
    el("compare-link").onclick=e=>{
      e.preventDefault();
      document.getElementById("tab-compare").click();
      const comparison=document.getElementById("region-compare");
      comparison.open=true;
      comparison.scrollIntoView({block:"start"});
    };
    const picks=[];
    library.items.forEach(({name,q,areaOnly},i)=>{
      const div=document.createElement("div");div.className="budget-bar";
      const spatial=q.pin||q.polygon||q.areas?.length;
      div.innerHTML=(spatial?'<input type="checkbox" aria-label="בחירה להשוואה '+fmt(name)+'">':"")+
        '<button class="secondary">'+fmt(name)+'</button><span>'+(areaOnly?'שטח בלבד':fmt(q.price_max)+' ₪ · '+fmt(q.months)+' חודשים')+
        (q.include_partial?' · כולל מכירות חלקיות':'')+(q.include_corrected?' · כולל מחירים מתוקנים':'')+'</span><button class="secondary">הסרה</button>';
      if(spatial) picks.push([div.firstChild,name,q]);
      div.querySelector("button").onclick=()=>areaOnly?loadShape(q):apply(q);
      div.lastChild.onclick=()=>{library.items.splice(i,1);persist();};
      panel.append(div);
    });
    if(picks.length>1) {
      const b=document.createElement("button"),output=document.createElement("div");
      b.textContent="השוואת אזורים";output.className="table-wrap";output.setAttribute("role","status");
      b.onclick=async()=>{
        const chosen=picks.filter(([c])=>c.checked);
        if(chosen.length<2||chosen.length>4){output.textContent="בחרו 2–4 אזורים.";return;}
        b.disabled=true;
        try {
          const base=capture();
          for(const k of [...Object.keys(selected).filter(k=>k!=="types"),"population_min","population_max",...shapeKeys]) delete base[k];
          const lines=[];
          for(const [,name,q] of chosen) {
            output.textContent="מחשב את "+name+"…";
            const params={...base,months:+base.months,areas:q.areas,minimum:1,map_points:true,map_facts:true};
            for(const key of shapeKeys) if(key in q) params[key]=q[key];
            const {data}=await postJson("api/budget",params);
            const source=window.budgetFacts(data.rows);
            const s=resultsView.describe(source.each);
            lines.push("<tr>"+[name,s.n,s.price,s.area,s.rooms,s.sqm==null?null:Math.round(s.sqm)].map(v=>"<td>"+fmt(v)+"</td>").join("")+"</tr>");
          }
          output.innerHTML="<table><thead><tr><th>אזור</th><th>עסקאות</th><th>חציון ₪</th><th>מ״ר</th><th>חדרים</th><th>₪ למ״ר</th></tr></thead><tbody>"+lines.join("")+"</tbody></table><p>כל אזור מחושב בנפרד, כולל חפיפות וללא סף יישובי. מאפייני יישוב אינם מסוננים.</p>";
        } catch(e) {output.textContent=e.message;}
        finally {b.disabled=false;}
      };
      panel.append(b,output);
    }
    const stars=document.createElement("div");stars.className="table-wrap budget-sale-list";
    const columns=["כתובת","יישוב","תאריך","סכום העסקה (₪)","חלק נמכר","שווי מחושב לנכס שלם (₪)","מ״ר","חדרים","קומה","₪ למ״ר","פעולה"];
    stars.innerHTML="<h3>עסקאות מועדפות</h3>"+(library.stars.length?
      "<table><thead><tr>"+columns.map(label=>'<th scope="col">'+label+'</th>').join("")+"</tr></thead><tbody>"+
      library.stars.map(({city,r},i)=>"<tr>"+[r.address,city,r.date,r.price_ils??r.price,
        r.sale_portion==null?null:(r.sale_portion*100).toLocaleString("he-IL",{maximumFractionDigits:6})+"%",
        r.full_price_ils??r.price,r.area,r.rooms,r.floor??r.floor_text,r.area?Math.round(r.price/r.area):null].map((v,j)=>{
          const key=j===0?"address":j===8?"floor":"";
          const note=key && v!=null && !r[key+"_status"]?" (מקור לא ידוע)":window.NadlanLocation.badge(r,key);
          return '<td data-label="'+columns[j]+'" data-field="'+(j===5?"price":key)+'">'+fmt(v)+note+(j===5 && r.price_corrected?" · ◆ מתוקן · "+fmt(r.price_review_note):"")+"</td>";
        }).join("")+
        '<td class="budget-deal-actions"><button data-remove="'+i+'">הסרה</button></td></tr>').join("")+"</tbody></table>":"סמנו כוכב בפרטי העסקה כדי להשוות אותה כאן.");
    stars.onclick=e=>{if(e.target.dataset.remove!=null) {library.stars.splice(+e.target.dataset.remove,1);persist();}};
    panel.append(stars);
  }
  resultsView.favorite=(body,city,id,r)=>{
    const key=JSON.stringify([city,id,r.date,r.price]);
    const b=document.createElement("button");b.type="button";b.className="secondary";
    b.dataset.favorite="";
    const sync=b.syncFavorite=()=>{const on=library.stars.some(v=>v.key===key);b.textContent=on?"★ במועדפים":"☆ למועדפים";b.setAttribute("aria-pressed",String(on));};
    b.onclick=()=>{
      const i=library.stars.findIndex(v=>v.key===key);
      if(i<0) library.stars.unshift({key,city,r});else library.stars.splice(i,1);
      persist();sync();
    };
    const value=document.createElement("button");
    value.type="button";value.textContent="הערכת שווי";value.className="secondary";
    value.onclick=()=>document.dispatchEvent(new CustomEvent("budget-value",{detail:{city,r,button:value,partial:el("include-partial").checked,corrected:el("include-corrected").checked}}));
    sync();body.append(b,value);
  };
  el("saved").onclick=()=>{
    panel.hidden=!panel.hidden;
    el("saved").setAttribute("aria-expanded",String(!panel.hidden));
    if(!panel.hidden) el("saved").scrollIntoView({block:"start"});
  };
  render();
  // A second shared search can arrive via the hash without a page reload.
  // Avoid resubmitting the same search on both popstate and hashchange.
  let lastSearch;
  return {chips,apply,restoreLink(){
    if(!location.hash.startsWith("#budget?")) {lastSearch=null; return;}
    const raw=new URLSearchParams(location.hash.split("?")[1]).get("search");
    if(!raw || raw===lastSearch) return;
    lastSearch=raw;
    try {return apply(JSON.parse(raw));} catch {message.textContent="קישור חיפוש שגוי.";}
  }};
};
