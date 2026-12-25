"use strict";

// Historical displays use their existing table rows. Only parcel identifiers
// are sent to the offline lookup, and only when the disclosure is opened.
window.marketMaps=(()=>{
  const active=new Map(), id=k=>document.getElementById(k);
  const number=n=>n==null?"—":Number(n).toLocaleString("he-IL",{maximumFractionDigits:2});
  function clear(key) {
    const old=active.get(key);
    if(old) {old.controller.abort();old.layer?.remove();old.map?.remove();active.delete(key);}
    id(key+"-spatial")?.replaceChildren();
  }
  function mount(key,title,build) {
    const host=id(key+"-spatial");
    if(!host) return;
    const opened=!!host.querySelector("details[open]");
    clear(key);
    host.innerHTML='<details class="ui-disclosure market-spatial"><summary></summary><div class="market-tools"></div>'+
      '<p role="status"></p><div class="market-map"></div></details>';
    const box=host.firstChild, node=box.lastChild;
    box.firstChild.textContent=title;
    node.setAttribute("aria-label",title);
    const ctx={box,node,note:box.querySelector("p"),tools:box.children[1],controller:new AbortController()};
    active.set(key,ctx);
    ctx.signal=ctx.controller.signal;
    ctx.button=(name,click)=>{
      const b=document.createElement("button");b.textContent=name;b.className="secondary";b.type="button";b.onclick=click;
      ctx.tools.append(b);return b;
    };
    box.ontoggle=async()=>{
      if(!box.open||ctx.signal.aborted) return;
      if(ctx.map) {ctx.map.invalidateSize();return;}
      if(!window.L) {ctx.note.textContent="טעינת המפה נכשלה. הנתונים זמינים בטבלה.";return;}
      ctx.map=L.map(node,{scrollWheelZoom:false}).setView([32,34.9],8);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'}).addTo(ctx.map);
      ctx.note.textContent="טוען מיקומים…";
      try {await build(ctx);}
      catch(e) {
        if(ctx.signal.aborted) return;
        ctx.note.textContent=e.message+" סגרו ופתחו את המפה לניסיון חוזר.";
        ctx.layer?.remove();ctx.map.remove();ctx.map=null;ctx.tools.replaceChildren();
      }
    };
    box.open=opened;
    return ctx;
  }
  const titles={analysis:"מפת העסקאות שבטבלה ובגרף הפיזור",valuation:"הנכס ומכירות ההשוואה",address:"מפת תוצאות הכתובת",compare:"מפת העסקאות בתצוגה המקדימה"};
  function transactions(key,rows,options) {
    if(!rows.length) {clear(key);return;}
    const {subject,postJson,chart}=options;
    const sample=rows.slice(0,5000);
    const ctx=mount(key,titles[key],async c=>{
      const keys=sample.map(r=>String(r.gush_code??r.GUSH??r.gush??""));
      const {data:locations}=await postJson("api/history-points",{keys},c);
      if(c.signal.aborted) return;
      let center;
      if(subject?.map_keys?.length) {
        const {data}=await postJson("api/history-points",{keys:subject.map_keys},c);
        if(c.signal.aborted) return;
        if(data[0] && data.every(p=>p && p[0]===data[0][0] && p[1]===data[0][1])) center=L.latLng(data[0][0],data[0][1]);
      }
      const mapped=[];
      locations.forEach((p,i)=>{if(p) mapped.push({lat:p[0],lon:p[1],basis:p[2],row:sample[i],id:i,cityIndex:0});});
      const bounds=L.latLngBounds([]);
      if(center) {
        bounds.extend(center);
        const icon=L.divIcon({className:"market-home",html:"⌂",iconSize:[34,34],iconAnchor:[17,42]});
        L.marker(center,{icon,title:"הנכס להערכה",zIndexOffset:900}).addTo(c.map).bindTooltip("מיקום משוער של הנכס להערכה");
      }
      const total=options.total||rows.length;
      let note="מיקום משוער ל־"+number(mapped.length)+" מתוך "+number(sample.length)+" דיווחים בתצוגה"+
        (total>sample.length?" · מדגם מתוך "+number(total):"")+". ";
      if(subject) note+=(center?"⌂ הנכס להערכה. ":"לא זוהה מיקום יחיד לנכס. ")+
        "עיגול מלא נכלל באומדן, חלול הוצא. גודל הסמל לפי המשקל. המרחק במפה מוצג להתמצאות.";
      if(chart) note+="בחירה בגרף הפיזור מדגישה עסקאות במפה. אפשר להדגיש בגרף את העסקאות שבתחום המפה.";
      const source={count:mapped.length,get:i=>mapped[i]};
      const maxWeight=Math.max(...mapped.map(p=>p.row.weight||0),0.001);
      const adapter={note,style(icon,group) {
        if(group.length===1 && subject) {
          const r=mapped[group[0]].row,size=20+Math.round(14*Math.sqrt((r.weight||0)/maxWeight));
          Object.assign(icon.options,{className:"market-comp"+(r.included?"":" excluded"),html:r.included?"✓":"–",iconSize:[size,size],iconAnchor:[size/2,size/2]});
        }
        if(group.length===1 && key==="compare") {
          const block=String(mapped[group[0]].row.Gush||"").replace(/\D/g,"").slice(0,7);
          Object.assign(icon.options,{className:"market-block",html:block,iconSize:[50,28],iconAnchor:[25,14]});
        }
        if(c.selection?.size&&group.some(i=>c.selection.has(mapped[i].row.id))) icon.options.className+=" sale-highlight";
      },show(body,i) {
        const r=mapped[i].row,price=r.price_ils??r.price??(r.price_millions!=null?r.price_millions*1e6:null);
        const fields=[r.address||r.reference_address||r.FULLADRESS||r.city||subject?.city,
          [r.date,price==null?"מחיר חסר":number(Math.round(price))+" ₪"].join(" · "),
          [number(r.area)+" מ״ר",number(r.rooms)+" חדרים","קומה "+(r.floor??r.floor_text??r.reference_floor??"—")].join(" · "),
          "שיוך לפי "+(mapped[i].basis===3?"חלקה בלבד":"תת־חלקה")];
        if (window.NadlanLocation.label(r,"address")) fields[0]+=" (כתובת משוערת)";
        if (window.NadlanLocation.label(r,"floor")) fields[2]+=" (קומה משוערת)";
        if(r.sale_portion!=null && r.sale_portion>0 && r.sale_portion<=1) {
          fields.push(number(r.sale_portion*100)+"% מהנכס");
          if(r.sale_portion<1 || r.price_exclusion || r.price_corrected) {
            fields[1]=r.date+" · סכום מדווח "+number(r.price_ils)+" ₪";
            if(r.price_corrected) fields.push("◆ מחיר מתוקן "+number(r.full_price_ils)+" ₪ · "+r.price_review_note);
            else if(r.price_exclusion) fields.push("הוחרג מחישובי המחיר עקב "+r.price_exclusion);
            else if(r.full_price_ils!=null) fields.push("שווי מחושב לנכס שלם "+number(Math.round(r.full_price_ils))+" ₪");
          }
        } else if("sale_portion" in r) fields.push("חלק הנכס לא ידוע או לא תקין");
        if(subject) fields.push((r.included?"נכללה":"לא נכללה")+" · משקל "+number(r.weight)+
          (center?" · כ־"+number(Math.round(center.distanceTo([mapped[i].lat,mapped[i].lon])))+" מ׳":""));
        if(key==="compare") fields.push("גוש "+r.Gush);
        body.textContent=fields.filter(Boolean).join("\n");
        if(options.select && !c.focusing) options.select(r.id,null,true);
        if(options.toggle) {
          const b=document.createElement("button");b.type="button";b.textContent=r.included?"הוצאה מהאומדן":"הוספה לאומדן";
          b.onclick=()=>options.toggle(r.id);body.append(b);
        }
        if(options.dealUrl) {
          const a=document.createElement("a");a.href=options.dealUrl(r.city,r.source_id);a.textContent="פרטי העסקה";body.append(a);
        }
        if(options.near) {
          const b=document.createElement("button");
          b.type="button";b.textContent="חיפוש בתקציב עד ק״מ מנקודה זו";
          b.onclick=()=>options.near([mapped[i].lat,mapped[i].lon]);
          body.append(b);
        }
      }};
      c.layer=window.budgetSales({map:c.map,rows:[{count:sample.length,city:"עסקה"}],fmt:number,note:c.note,bounds,source,adapter});
      if(bounds.isValid()) c.map.fitBounds(bounds,{padding:[32,32],maxZoom:17,animate:false});
      c.layer.start();
      c.button("כל המיקומים",()=>{if(bounds.isValid()) c.map.fitBounds(bounds,{padding:[32,32],maxZoom:17});});
      if(chart) {
        c.focus=rowId=>{const i=mapped.findIndex(p=>p.row.id===rowId);if(i>=0) {c.focusing=true;c.layer.focus(i);c.focusing=false;}};
        const brush=ids=>{
          const traces=[],indices=[];
          (chart.data||[]).forEach((t,i)=>{
            if(!t.customdata || !t.mode?.includes("markers")) return;
            traces.push(ids?t.customdata.flatMap((key,j)=>ids.has(key)?[j]:[]):null);indices.push(i);
          });
          if(indices.length) Plotly.restyle(chart,{selectedpoints:traces},indices);
          c.selection=ids;c.layer.draw();
        };
        c.button("הדגשת שטח המפה בגרף",()=>brush(new Set(mapped.filter(p=>c.map.getBounds().contains([p.lat,p.lon])).map(p=>p.row.id))));
        c.button("ניקוי הדגשה",()=>brush(null));
      }
    });
    if(ctx) ctx.selection=new Set();
  }
  function cities(data,{getJson,label}) {
    const table=(data.table||[]).filter(r=>r.y!=null);
    if(!table.length) return clear("city");
    mount("city","מפת השוואת ערים לפי שנה",async c=>{
      const {data:meta}=await getJson("api/budget");
      if(c.signal.aborted) return;
      const points=new Map(meta.cities.map(r=>[r.name,r.point]));
      const select=document.createElement("select");
      select.setAttribute("aria-label","שנת ההשוואה");
      for(const year of [...new Set(table.map(r=>r.deal_year))].sort((a,b)=>b-a)) select.add(new Option(year,year));
      c.tools.append(select);
      const layer=L.layerGroup().addTo(c.map);
      select.onchange=()=>{
        layer.clearLayers();
        const bounds=L.latLngBounds([]),year=table.filter(r=>r.deal_year===+select.value);
        const high=Math.max(1,...year.map(r=>r.y));
        let n=0;
        for(const r of year) {
          const p=points.get(r.city);
          if(!p) continue;
          bounds.extend(p);n++;
          const text=document.createElement("span");
          text.textContent=r.city+" · "+number(r.y)+" · "+number(r.n_valid)+" ערכים";
          L.circleMarker(p,{radius:6+12*Math.sqrt(Math.max(0,r.y)/high),color:"#123f65",fillColor:"#5ca4d1",fillOpacity:.8,weight:2}).addTo(layer).bindTooltip(text).bindPopup(text.cloneNode(true));
        }
        c.note.textContent=label+" · ערכים מוחלטים בטבלה לפני המרה לאינדקס. גודל הסמל לפי הערך. מוצגות "+n+" מתוך "+year.length+" ערים לפי מרכז יישוב.";
        if(n) c.map.fitBounds(bounds,{padding:[30,30],maxZoom:13});
      };
      select.onchange();
    });
  }
  function trends(data,{postJson,city}) {
    const ranked=data.changes?.ranked||[];
    if(!ranked.length) return clear("gush");
    mount("gush","שינוי לפי גוש על המפה",async c=>{
      const result=await postJson("api/gush-map",{city,gushes:[]},c);
      if(c.signal.aborted) return;
      const values=new Map(ranked.map(r=>[String(r.gush),r]));
      const select=document.createElement("select");
      select.setAttribute("aria-label","מדד שינוי");select.add(new Option("שינוי שנתי ממוצע","annualized_change"));select.add(new Option("שינוי מצטבר","price_change"));
      c.tools.append(select);
      let layer;
      select.onchange=()=>{
        layer?.remove();
        let shown=0;
        layer=L.geoJSON(result.data.geojson,{filter:f=>values.has(String(f.properties.gush)),style:f=>{
          const v=values.get(String(f.properties.gush))[select.value];
          return {color:v<0?"#703700":"#06355d",weight:2,dashArray:v<0?"5 4":null,fillColor:v<0?"#eea03b":"#3180b9",fillOpacity:.25+Math.min(.6,Math.abs(v)/25)};
        },onEachFeature:(f,l)=>{
          const r=values.get(String(f.properties.gush)),v=r[select.value];shown++;
          const t=document.createElement("span");t.textContent="גוש "+r.gush+" · "+(v>0?"+":"")+number(v)+"% · "+r.first_year+"–"+r.last_year;
          l.bindTooltip(t).bindPopup(t.cloneNode(true));
        }}).addTo(c.map);
        c.note.textContent=shown+" צורות לגושים שעברו את הסף בשתי שנות הקצה. עלייה בכחול רציף, ירידה בכתום מקווקו.";
        if(layer.getBounds().isValid()) c.map.fitBounds(layer.getBounds(),{padding:[24,24],maxZoom:16});
      };
      select.onchange();
    });
  }
  return {transactions,cities,trends,clear,focus(rowId){const c=active.get("analysis");if(c?.box.open)c.focus?.(rowId);},
    selected(ids){const c=active.get("analysis");if(c){c.selection=new Set(ids);c.layer?.draw();}}};
})();
