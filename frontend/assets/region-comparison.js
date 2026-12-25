"use strict";
window.initRegionCompare=function({getJson,postJson,escapeHtml:esc,draw}) {
  const el=k=>document.getElementById("region-"+k);
  const box=el("compare"), choices=el("choices"), status=el("status"), output=el("output");
  const colors=["#165884","#9a4f11","#634495","#006559"],dashes=["solid","dash","dot","dashdot"];
  const symbols=["circle","square","diamond","triangle-up"];
  let items=[],map,layer,groups=[],revision=0;
  const fmt=n=>n==null?"—":n.toLocaleString("he-IL",{maximumFractionDigits:1});
  function refresh() {
    let saved=[];
    try {saved=JSON.parse(localStorage.getItem("nadlan:budget:1"))?.items||[];} catch {}
    items=saved.filter(({q})=>q.pin||q.polygon||q.areas?.length);
    choices.innerHTML=items.map(({name,q},i)=>'<label><input type="checkbox" value="'+i+'">'+esc(name)+
      ' · '+(q.pin?"רדיוס":q.polygon?"מצולע":"אזורים")+'</label>').join("");
    el("run").disabled=items.length<2;
    status.textContent=items.length<2?"שמרו לפחות שני שטחים בעמוד ״מה אפשר לקנות?״.":"";
    output.hidden=true;
    revision++;
  }
  box.ontoggle=()=>{if(box.open) refresh();};
  document.addEventListener("budget-saved",()=>{if(box.open) refresh();});
  el("draw").onclick=draw;
  box.addEventListener("input",e=>{
    if(e.target!==el("metric")) {revision++;output.hidden=true;status.textContent="";}
  });
  function median(a) {
    if(!a.length) return null;
    a.sort((x,y)=>x-y);
    return (a[a.length>>1]+a[(a.length-1)>>1])/2;
  }
  function stats(source) {
    const prices=[],areas=[],rooms=[],sqm=[],periods=new Map();
    source.each(r=>{
      const d=new Date(r.day*86400000),q=d.getUTCFullYear()+"-Q"+(1+Math.floor(d.getUTCMonth()/3));
      if(!periods.has(q)) periods.set(q,{price:[],area:[],sqm:[]});
      const bucket=periods.get(q);
      prices.push(r.price);bucket.price.push(r.price);
      if(r.rooms) rooms.push(r.rooms);
      if(r.area){areas.push(r.area);sqm.push(r.sqm);bucket.area.push(r.area);bucket.sqm.push(r.sqm);}
    });
    for(const [key,b] of periods) periods.set(key,{price:median(b.price),count:b.price.length,area:median(b.area),sqm:median(b.sqm)});
    return {periods,values:[prices.length,median(prices),median(areas),median(rooms),median(sqm)]};
  }
  function chart() {
    if(!window.Plotly) return;
    const metric=el("metric").value;
    const all=[...new Set(groups.flatMap(g=>[...g.periods.keys()]))].sort();
    const periods=[];
    if(all.length) {
      let [y,t]=all[0].split("-Q").map(Number);
      while(y+"-Q"+t<=all.at(-1)) {periods.push(y+"-Q"+t);if(++t>4){t=1;y++;}}
    }
    Plotly.react(el("chart"),groups.map((g,i)=>({
      name:(i+1)+" · "+esc(g.name),mode:"lines+markers",x:periods,
      y:periods.map(p=>g.periods.get(p)?.[metric]??(metric==="count"?0:null)),
      line:{color:colors[i],dash:dashes[i]},marker:{symbol:symbols[i],size:9},connectgaps:false
    })),{height:330,margin:{t:18,b:60,l:70,r:24},legend:{orientation:"h"},xaxis:{type:"category"},yaxis:{rangemode:"tozero"}},{responsive:true,displaylogo:false});
  }
  el("metric").onchange=chart;
  el("run").onclick=async()=>{
    const selected=[...choices.querySelectorAll(":checked")].map(b=>items[b.value]);
    if(selected.length<2||selected.length>4) {status.textContent="בחרו 2–4 שטחים.";return;}
    for(const f of box.querySelectorAll('input[type="number"]')) if(!f.reportValidity()) return;
    const base={price_max:+el("budget").value,months:+el("months").value,minimum:1,include_partial:el("partial").checked,include_corrected:el("include-corrected").checked,map_points:true,map_facts:true};
    if(el("area").value) base.area_min=+el("area").value;
    if(el("rooms").value) base.rooms_min=+el("rooms").value;
    const token=++revision;
    el("run").disabled=true;output.hidden=true;
    try {
      const results=[];
      for(const {name,q} of selected) {
        status.textContent="מחשב את "+name+"…";
        const {data}=await postJson("api/budget",{...base,pin:q.pin,polygon:q.polygon,areas:q.areas,strict_points:q.strict_points,
          origins:q.origins,join:q.join,holes:q.holes,origin:q.origin,radius_min:q.radius_min,radius_max:q.radius_max});
        if(token!==revision) return;
        if(data.rows.some(r=>!r.facts)) throw Error("נתוני המפה אינם זמינים למאגר הזה.");
        results.push({name,q,...stats(window.budgetFacts(data.rows))});
      }
      const boundaries=selected.some(s=>s.q.areas.length)?await getJson("api/budget/areas"):{};
      if(token!==revision) return;
      groups=results;
      el("summary").innerHTML="<table><thead><tr><th>שטח חיפוש</th><th>עסקאות</th><th>מחיר חציוני (₪)</th><th>מ״ר</th><th>חדרים</th><th>₪ למ״ר</th></tr></thead><tbody>"+
        groups.map((g,i)=>'<tr><th scope="row">'+(i+1)+" · "+esc(g.name)+(g.q.origins?.length?(g.q.join==="all"?" · כל המוצאים":" · אחד המוצאים"):"")+"</th>"+g.values.map((v,j)=>"<td>"+fmt(j===4&&v!=null?Math.round(v):v)+"</td>").join("")+"</tr>").join("")+"</tbody></table>";
      output.hidden=false;
      status.textContent=(base.include_partial?"כולל מכירות חלקיות בשווי מחושב לנכס שלם. ":"מכירות מלאות בלבד. ")+(base.include_corrected?"כולל מחירים מתוקנים. ":"")+"חציונים בטווח לאחר בדיקת מחיר ושטח. רבעוני הקצה עשויים להיות חלקיים. רמת הדיוק וההחרגות נקבעות לפי כל שטח שמור.";
      chart();
      if(!window.L) return;
      if(!map) {
        map=L.map(el("map"),{scrollWheelZoom:false}).setView([32,35],9);
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(map);
      }
      map.invalidateSize();layer?.remove();layer=L.featureGroup().addTo(map);
      groups.forEach(({q,name},i)=>{
        for(const h of q.holes||[]) L.polygon(h,{color:"#873f00",dashArray:"5 5",weight:3}).addTo(layer).bindTooltip("− החרגה");
        const style={color:colors[i],dashArray:[null,"10 6","2 5","12 5 3 5"][i],weight:3,fillOpacity:.15};
        const add=shape=>shape.addTo(layer).bindTooltip((i+1)+" · "+esc(name),{permanent:true});
        if(q.pin) {
          for(const o of q.origins||[]) add(L.circle(o.pin,{...style,radius:o.radius_max*1000}));
          add(L.circle(q.pin,{...style,radius:q.radius_max*1000}));
          if(q.radius_min) L.circle(q.pin,{...style,radius:q.radius_min*1000,fill:false}).addTo(layer);
        } else if(q.polygon) add(L.polygon(q.polygon,style));
        else add(L.polygon(q.areas.map(n=>boundaries[n]).filter(Boolean),style));
      });
      if(layer.getBounds().isValid()) map.fitBounds(layer.getBounds(),{padding:[32,32],maxZoom:17});
    } catch(e) {if(token===revision) status.textContent=e.message;}
    finally {el("run").disabled=items.length<2;}
  };
};

// Read the exact packed sample, including sales without coordinates. No new city loads.
window.budgetTrend=function({rows,query,start,end,fmt,postJson,below}) {
  const panel=document.getElementById("budget-trend");
  panel.innerHTML='<div class="budget-bar"><h2>מגמות בעסקאות שמצאתי</h2><button data-back>חזרה לחיפוש</button><button class="secondary" data-close>לניתוח הרגיל</button></div>'+
    '<p></p><div class="budget-bar"><label>מדד לפי רבעון<select><option value="1">מחיר חציוני (₪)</option><option value="2">חציון למ״ר (₪)</option><option value="0">מספר עסקאות</option></select></label>'+
    '<button class="secondary" data-extend>הרחבת הניתוח ל־36 חודשים</button></div><div role="status"></div><div data-graph></div><div class="table-wrap" tabindex="0"></div>';
  const get=s=>panel.querySelector(s), close=()=>{panel.hidden=true;};
  get("[data-back]").onclick=()=>{close();document.getElementById("tab-budget").click();document.getElementById("budget-analyze").focus();};
  get("[data-close]").onclick=()=>document.getElementById("navigation-home").click();
  document.getElementById("tab-analysis").click();
  panel.hidden=false;panel.focus();panel.scrollIntoView({block:"start"});
  const median=a=>{
    a.sort((a,b)=>a-b);
    return a.length?Math.round((a[a.length>>1]+a[(a.length-1)>>1])/2):null;
  };
  function display(sample,first,last) {
    const groups=new Map();
    const quarter=d=>d.getUTCFullYear()+" Q"+(1+Math.floor(d.getUTCMonth()/3));
    const d=new Date(first);d.setUTCDate(1);d.setUTCMonth(d.getUTCMonth()-d.getUTCMonth()%3);
    for(;d<=new Date(last);d.setUTCMonth(d.getUTCMonth()+3)) groups.set(quarter(d),[[],[]]);
    const source=window.budgetFacts(sample);
    source.each(r=>{
      const [prices,sqm]=groups.get(quarter(new Date(r.day*86400000)));
      prices.push(r.price);if(r.sqm) sqm.push(r.sqm);
    });
    const places = sample.filter(row=>row.count).map(row=>row.city);
    const scope = places.length <= 3 ? places.join(", ") : fmt(places.length)+" יישובים";
    get("p").textContent=(scope ? scope+" · " : "")+first+" – "+last+" · "+fmt(source.total)+" עסקאות עד "+fmt(query.price_max)+" ₪ לפי מסנני החיפוש"+
      (query.include_partial?" כולל מכירות חלקיות בשווי מחושב":" במכירות מלאות")+(query.include_corrected?" ועם מחירים מתוקנים":"")+
      (below?". כולל יישובים מתחת לסף.":". הסף לכל יישוב נבדק על פני כל התקופה.")+" רבעוני הקצה עשויים להיות חלקיים. △ פחות מחמש עסקאות.";
    const data=[...groups].map(([q,[p,s]])=>[q,[p.length,median(p),median(s)],s.length]);
    const columns=["עסקאות","מחיר חציוני (₪)","חציון למ״ר (₪)","עם נתוני שטח"];
    get(".table-wrap").innerHTML="<table><thead><tr><th>רבעון</th>"+columns.map(label=>"<th>"+label+"</th>").join("")+"</tr></thead><tbody>"+
      data.map(([q,v,n])=>"<tr><th scope='row'><bdi>"+q+"</bdi></th>"+[...v,n].map((x,i)=>'<td data-label="'+columns[i]+'">'+fmt(x)+((i===2?n:v[0])<5&&x?" △":"")+"</td>").join("")+"</tr>").join("")+"</tbody></table>";
    const select=get("select");
    select.onchange=()=>window.Plotly?.react(get("[data-graph]"),[{type:"bar",x:data.map(r=>r[0]),y:data.map(r=>r[1][select.value]),marker:{color:"#155686"}}],
      {height:280,margin:{t:18,l:52,r:48,b:66},xaxis:{type:"category",automargin:true},yaxis:{automargin:true}},{responsive:true,displaylogo:false});
    select.onchange();
  }
  display(rows,start,end);
  const extend=get("[data-extend]"),status=get("[role=status]");
  extend.hidden=+query.months===36;
  extend.onclick=async()=>{
    extend.disabled=true;status.textContent="מחשב מחדש על פני שלוש שנים…";
    try {
      const {data}=await postJson("api/budget",{...query,months:36});
      if(!extend.isConnected || panel.hidden) return;
      display(below?data.rows.concat(data.others):data.rows,data.start,data.end);
      status.textContent="משך החיפוש המקורי נשמר.";extend.hidden=true;
    } catch(e) {status.textContent=e.message;extend.disabled=false;}
  };
};
