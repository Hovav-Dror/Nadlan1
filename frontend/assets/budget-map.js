"use strict";

// Both maps are optional. Radius and locality filters also work without Leaflet.
window.budgetGeography = function({resultsView,meta, form, el, fmt, getJson, postJson, invalidate, drill, singleCity}) {
  const origin=el("origin"), min=form.elements.radius_min, max=form.elements.radius_max;
  const cities=new Map(meta.cities.map(c=>[c.name,c]));
  const located=meta.cities.filter(c=>c.point);
  const byCode=new Map(located.map(c=>[c.code,c]));
  const selected=new Set(), codes=new Set();
  const picker=el("select-map"), results=el("result-map"), visible=el("visible");
  let selectionMap, resultMap, districts, districtLayer, circles, markers, resultRows, query;
  let mode="areas", pin=null, vertices=[], closed=false, addressLabel="", addressToken=0;
  let hints={}, extras=[], holes=[], draft=null, adding=false;
  const exclusions={pin:[],polygon:[],areas:[]};
  const spatial=()=>mode!=="areas";
  const strict=el("strict-points"), address=el("address"), choices=el("address-options");
  const modes=el("map-modes"), metric=el("map-metric");
  const salesButton=el("sales-layer"), summaryButton=el("summary-layer");
  let sales, source, showSales=meta.points, lastBelow;
  el("layers").hidden=!meta.points;
  modes.hidden=!meta.points || !window.L;
  if(!meta.areas) {
    modes.querySelector('[data-mode="areas"]').textContent="מרחק ממרכז יישוב";
    el("area-help").hidden=el("visible-label").hidden=true;
  }
  const normalize=s=>s.replace(/[^א-ת0-9]/g,"").replace(/יי/g,"י");
  const lookup=new Map();
  for(const c of located) {
    const k=normalize(c.name);
    lookup.set(k,lookup.has(k)?null:c);
    el("origins").append(new Option(c.name,c.name));
    if(c.code===5000) lookup.set(normalize("תל אביב"),c);
  }
  const center=()=>cities.get(origin.value.trim()) || lookup.get(normalize(origin.value));
  const info=el("geo-info");
  const summary=el("geo").querySelector("summary"), heading=summary.textContent;
  info.textContent="המרחק האווירי נמדד בין נקודות המרכז של היישובים. כדי לסנן לפי מרחק יש להזין גם מרחק מרבי. "+
    "לפי הלמ״ס 2023 יש נקודת מרכז ל־"+fmt(located.length)+" יישובים ואומדן אוכלוסייה ארעי ל־"+
    fmt(meta.cities.filter(c=>c.population!=null).length)+". מסנן פעיל משמיט יישובים שחסר להם הנתון.";
  function distance(a,b) {
    const rad=Math.PI/180;
    const h=Math.sin((a[0]-b[0])*rad/2)**2+Math.cos(a[0]*rad)*Math.cos(b[0]*rad)*Math.sin((a[1]-b[1])*rad/2)**2;
    return 12742*Math.asin(Math.sqrt(h));
  }
  function matches(c) {
    if(!spatial() && codes.size && !codes.has(c.code)) return false;
    const low=form.elements.population_min.value, high=form.elements.population_max.value;
    if((low || high) && (c.population==null || c.population<+low || (high && c.population>+high))) return false;
    if(spatial() || !max.value) return true;
    const ref=center();
    if(!ref?.point || !c.point) return false;
    const km=distance(ref.point,c.point);
    return km>=+min.value && km<=+max.value;
  }
  function filters() {
    if(draft || adding) throw Error("סיימו את הסימון במפה או בטלו אותו לפני החיפוש.");
    const excluded=holes.length?{holes:structuredClone(holes)}:{};
    if(mode==="polygon") {
      if(!closed) throw new Error("סגרו את המצולע לפני החיפוש או חזרו לבחירת אזורים.");
      return {areas:[],polygon:vertices.slice(),...excluded,strict_points:strict.checked};
    }
    if(mode==="pin") {
      if(!pin) throw new Error("בחרו נקודה במפה או כתובת מהרשימה.");
      if(!max.value) throw new Error("יש להזין מרחק מרבי מנקודת המוצא.");
      return {areas:[],pin,...excluded,...(extras.length?{origins:structuredClone(extras),join:el('join').value}:{}),strict_points:strict.checked};
    }
    if(min.value && !max.value) throw new Error("יש למלא גם מרחק מרבי.");
    if(max.value && !center()?.point) throw new Error("בחרו יישוב מוצא מהרשימה לחיפוש לפי מרחק.");
    return {areas:[...selected],...(max.value ? {origin:center().name} : {})};
  }
  function mapAt(id, point, zoom) {
    const map=L.map(el(id),{scrollWheelZoom:false}).setView(point,zoom);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",{
      maxZoom:19, attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
    }).addTo(map);
    return map;
  }
  function radius(map,point) {
    const layer=L.layerGroup().addTo(map);
    if(!point) return layer;
    L.circleMarker(point,{radius:6,color:"#182f4a",fillColor:"white",fillOpacity:1,interactive:false}).addTo(layer);
    if(!max.value || !max.validity.valid) return layer;
    for(const input of [max,min]) if(+input.value>0 && input.validity.valid) {
      L.circle(point,{radius:+input.value*1000,interactive:false,color:"#213c66",weight:2,
        fill:false,dashArray:input===min?"3 5":"9 5"}).addTo(layer);
    }
    return layer;
  }
  const cityFor=id=>byCode.get(Math.floor(id/10000));
  const areaName=id=>[cityFor(id).name,"אזור "+id%10000,...(hints[id]||[])].filter(Boolean).join(" · ");
  function toggleArea(id) {
    if(selected.has(id)) selected.delete(id); else selected.add(id);
    codes.clear();
    for(const area of selected) codes.add(cityFor(area).code);
    updateTags();
    renderAreas();
    invalidate();
  }
  function updateTags() {
    const tags=el("selected-areas");
    tags.replaceChildren();
    for(const id of selected) {
      const button=document.createElement("button");
      button.type="button";
      button.className="secondary";
      button.textContent="✓ "+areaName(id)+" ×";
      button.setAttribute("aria-label","הסרת "+areaName(id));
      button.onclick=()=>toggleArea(id);
      tags.append(button);
    }
  }
  const note=el("map-note");
  const shapeStyle={color:"#0c447b",weight:3,fillColor:"#58a7df",fillOpacity:0.22,interactive:false};
  let savedRadius=["",""];
  function changeMode(next) {
    origin.setCustomValidity("");
    if(next!==mode && (next==="pin" || mode==="pin")) {
      const current=[min.value,max.value];
      [min.value,max.value]=savedRadius;
      savedRadius=current;
    }
    exclusions[mode]=holes;
    holes=exclusions[next];draft=null;adding=false;
    mode=next;
    if(next==="pin") pinControls();else el("origins-list").replaceChildren();
    for(const b of modes.children) b.setAttribute("aria-pressed",String(b.dataset.mode===mode));
    min.disabled=max.disabled=mode==="polygon";
    if(mode==="pin" && !max.value) max.value="1";
    el("geo-explain").hidden=spatial();
    el("precision").hidden=!spatial();
    el("area-help").hidden=el("selected-areas").hidden=el("visible-label").hidden=spatial() || !meta.areas;
    el("pin-tools").hidden=mode!=="pin";
    el("shape-tools").hidden=!spatial();
    el("undo").hidden=el("finish").hidden=mode!=="polygon";
    if(selectionMap) {
      selectionMap.doubleClickZoom[mode==="polygon"?"disable":"enable"]();
      if(picker.open && !districts && !spatial()) openPicker();
      renderAreas();
    }
    invalidate();
  }
  modes.onclick=event=>{
    const button=event.target.closest("[data-mode]");
    if(button) changeMode(button.dataset.mode);
  };
  const holeStyle={...shapeStyle,color:"#873f00",fillColor:"#efad48",dashArray:"5 5"};
  const pointOf=p=>[+p.lat.toFixed(6),+p.lng.toFixed(6)];
  const valid=p=>p[0]>=28 && p[0]<=35 && p[1]>=33 && p[1]<=37;
  function changed() {renderAreas();invalidate();}
  function handle(point,label,title,move,kind="") {
    const marker=L.marker(point,{draggable:true,autoPan:true,title,alt:title,
      icon:L.divIcon({className:"budget-handle "+kind,html:label,iconSize:[26,26]})}).addTo(districtLayer);
    marker.on("dragend",()=>{
      const target=pointOf(marker.getLatLng());
      if(valid(target) || kind==="distance") move(target);
      changed();
    });
    const node=marker.getElement();
    node.setAttribute("aria-label",title+" · הזזה במקשי החצים");
    node.onkeydown=e=>{
      const delta={ArrowUp:[0,-3],ArrowDown:[0,3],ArrowRight:[3,0],ArrowLeft:[-3,0]}[e.key];
      if(!delta) return;
      e.preventDefault();e.stopPropagation();
      const target=pointOf(selectionMap.layerPointToLatLng(selectionMap.latLngToLayerPoint(point).add(delta)));
      if(valid(target) || kind==="distance") move(target);
      changed();
      [...picker.querySelectorAll(".budget-handle")].find(n=>n.title===title)?.focus();
    };
    return marker;
  }
  function ring(points,done,excluded,index) {
    const style=excluded?holeStyle:shapeStyle;
    if(points.length>=2) (done?L.polygon(points,style):L.polyline(points,{...style,dashArray:"6 4"})).addTo(districtLayer);
    points.forEach((p,i)=>{
      const dot=handle(p,(excluded?"−":"")+(i+1),(excluded?"החרגה "+index:"שטח")+" · קודקוד "+(i+1),
        v=>{points[i]=v;},excluded?"excluded":"");
      if(!i && !done) dot.on("click",finish);
    });
  }
  function pinControls() {
    const list=el("origins-list");
    list.replaceChildren();
    extras.forEach((o,i)=>{
      const label=document.createElement("label"),field=document.createElement("input"),remove=document.createElement("button");
      label.textContent="מוצא "+(i+2)+" · עד ק״מ";
      Object.assign(field,{type:"number",min:0.1,max:500,step:"any",required:true,value:o.radius_max});
      field.oninput=()=>{o.radius_max=+field.value;renderAreas();};
      remove.type="button";remove.className="secondary";remove.textContent="הסרת מוצא "+(i+2);
      remove.onclick=()=>{extras.splice(i,1);pinControls();changed();};
      label.append(field);list.append(label,remove);
    });
    el("join").parentElement.hidden=!extras.length;
  }
  function drawPins() {
    if(!pin) return;
    [ {pin,radius_max:+max.value},...extras ].forEach((o,i)=>{
      const n=i+1, km=o.radius_max;
      if(i && km>0) L.circle(o.pin,{...shapeStyle,fill:false,radius:km*1000}).addTo(districtLayer);
      handle(o.pin,n,"מוצא "+n,v=>{if(i) o.pin=v;else {pin=v;resetAddress();}});
      if(km>0 && km<=500) {
        const edge=[o.pin[0],o.pin[1]+km/(111.195*Math.cos(o.pin[0]*Math.PI/180))];
        handle(edge,"↔","רדיוס מוצא "+n,v=>{
          const r=Math.max(.1,Math.min(500,+distance(v,o.pin).toFixed(2)));
          if(i){o.radius_max=r;pinControls();} else max.value=r;
        },"distance");
      }
    });
  }
  function renderDrawing() {
    const isPin=mode==="pin", ready=isPin?!!pin:closed;
    el("add-pin").disabled=!pin||extras.length>=4||!!draft;
    el("add-pin").setAttribute("aria-pressed",String(adding));
    el("add-pin").textContent=adding?"ביטול הוספת מוצא":"הוספת מוצא בלחיצה";
    el("hole").disabled=!ready||holes.length>=4||adding;
    el("hole").textContent=draft?"ביטול ציור החרגה":"ציור שטח להחרגה";
    el("pop-hole").hidden=!holes.length||!!draft;
    el("undo").hidden=el("finish").hidden=isPin&&!draft;
    el("undo").disabled=!(draft||vertices).length || (!draft && holes.length>0);
    el("finish").disabled=(draft||vertices).length<3||(!draft&&ready);
    el("use-center").disabled=!isPin&&closed&&!draft;
    if(isPin) drawPins();else ring(vertices,closed,false);
    holes.forEach((h,i)=>ring(h,true,true,i+1));
    if(draft) ring(draft,false,true,holes.length+1);
    note.textContent=draft?"החרגה · סמנו לפחות 3 קודקודים וסגרו מצולע. השטח המקווקו יוסר מהחיפוש.":
      adding?"לחצו במקום הרצוי או בחרו כתובת להוספת נקודה. אפשר לקבוע מרחק נפרד לכל מוצא.":
      !ready?(isPin?"בחרו כתובת או לחצו על המפה לקביעת מוצא.":"לחצו להוספת קודקודים. לסיום לחצו על הנקודה הראשונה או על סגירת מצולע. קודקודים · "+vertices.length):
      (isPin?"גררו מספר להזזת מוצא או ↔ לשינוי רדיוס. המרחק המזערי חל על מוצא 1 בלבד. "+addressLabel:
        "מצולע סגור · אפשר להזיז קודקוד בגרירה או במקשי החצים.")+" · החרגות בקו מקווקו עם סימן מינוס · "+holes.length;
  }
  function place(latlng) {
    if(!spatial()) return;
    const point=pointOf(latlng);
    if(!valid(point)) {note.textContent="בחרו נקודה באזור ישראל.";return;}
    if(mode==="pin" && !draft) {
      if(adding) {
        extras.push({pin:point,radius_max:+max.value||1});adding=false;pinControls();
      } else {resetAddress();pin=point;}
    } else {
      if(!draft && closed) return;
      const target=draft||vertices;
      if(target.length===100) {note.textContent="ניתן לסמן עד 100 קודקודים.";return;}
      if(target.some(v=>v[0]===point[0] && v[1]===point[1])) return;
      target.push(point);
    }
    changed();
  }
  function finish() {
    if((draft||vertices).length<3) return;
    if(draft) {holes.push(draft);draft=null;} else closed=true;
    changed();
  }
  el("add-pin").onclick=()=>{adding=!adding;changed();};
  el("hole").onclick=()=>{draft=draft?null:[];changed();};
  el("pop-hole").onclick=()=>{holes.pop();changed();};
  el("finish").onclick=finish;
  el("use-center").onclick=()=>place(selectionMap.getCenter());
  el("undo").onclick=()=>{
    if(!draft) closed=false;
    (draft||vertices).pop();
    changed();
  };
  el("clear-shape").onclick=()=>{
    holes=[];draft=null;adding=false;
    if(mode==="pin") {resetAddress();pin=null;extras=[];pinControls();}
    else {vertices=[];closed=false;}
    changed();
  };
  function resetAddress() {
    addressToken++;
    addressLabel="";
    choices.replaceChildren();
    address.value="";
  }
  address.oninput=()=>{
    addressToken++;
    choices.replaceChildren();
    if(pin && !adding) {pin=null;addressLabel="";renderAreas();}
  };
  address.onkeydown=event=>{
    if(event.key==="Enter") {event.preventDefault();el("find-address").click();}
  };
  el("find-address").onclick=async()=>{
    const city=center(), text=address.value.trim();
    if(!city?.point) {
      choices.textContent="בחרו יישוב מוצא בשדה שמעל המפה.";
      origin.focus();
      return;
    }
    if(meta.address_codes && !meta.address_codes.includes(city.code)) {
      choices.textContent="אין כתובות ממופות ביישוב הזה. אפשר לבחור נקודה במפה.";
      return;
    }
    if(text.length<2) {choices.textContent="הקלידו רחוב ומספר בית.";return;}
    const token=++addressToken;
    choices.textContent="מחפש כתובות ב"+city.name+"…";
    try {
      const {data}=await postJson("api/budget/addresses",{city:city.name,address:text});
      if(token!==addressToken) return;
      choices.textContent=data.length?"בחרו נקודת מוצא":"לא נמצאה כתובת עם מיקום יחיד. נסו איות אחר או לחצו על המפה.";
      for(const option of data) {
        const b=document.createElement("button");
        b.type="button";
        b.className="secondary";
        b.textContent=option.address+", "+city.name;
        b.onclick=()=>{
          if(adding) {
            extras.push({pin:option.point,radius_max:+max.value||1});
            adding=false;pinControls();resetAddress();
          } else {
            pin=option.point;
            address.value=option.address;
            addressLabel=b.textContent;
            choices.replaceChildren();
          }
          locate();
          renderAreas();
          invalidate();
        };
        choices.append(b);
      }
    } catch(error) {if(token===addressToken) choices.textContent=error.message;}
  };
  function renderAreas() {
    if(!selectionMap || !picker.open) return;
    districtLayer.clearLayers();
    if(spatial()) {renderDrawing(); return;}
    if(!meta.areas) {note.textContent="בחרו יישוב מוצא ומרחק מרבי מעל המפה.";return;}
    if(!districts) return;
    const zoom=selectionMap.getZoom();
    visible.replaceChildren(new Option("בחירת אזור להוספה או הסרה",""));
    el("visible-label").hidden=zoom<12;
    const note=el("map-note");
    if(zoom<12) {
      note.textContent="התקרבו למפה באמצעות כפתור הפלוס או בחרו יישוב ולחצו על הצגה במפה.";
      return;
    }
    const bounds=selectionMap.getBounds();
    const shown=districts.filter(d=>bounds.intersects(d.bounds));
    for(const {id,polygon} of shown) {
      const active=selected.has(id);
      const label=(active?"✓ ":"")+areaName(id);
      L.polygon(polygon,{color:active?"#073f74":"#475664",weight:active?3:1,
        dashArray:active?null:"5 3", fillColor:active?"#166eae":"#ffffff",fillOpacity:active ? 0.42 : 0.08})
        .bindTooltip(fmt(label),{sticky:true}).on("click",()=>toggleArea(id)).addTo(districtLayer);
      visible.append(new Option(label,String(id)));
    }
    note.textContent=shown.length ? "מסגרת רציפה ומילוי כחול מציינים אזור שנבחר. אזורים שנבחרו בחיפוש · "+selected.size :
      "אין אזורים זמינים בתצוגה זו.";
  }
  visible.oninput=event=>event.stopPropagation();
  visible.onchange=()=>{if(visible.value) toggleArea(Number(visible.value));};
  function locate() {
    const point=mode==="pin" && pin ? pin : center()?.point;
    if(!point || !selectionMap) return;
    if(mode!=="polygon" && +max.value>0 && max.validity.valid) {
      const bounds=L.latLng(point).toBounds(+max.value*2200);
      if(mode==="pin") for(const o of extras) bounds.extend(L.latLng(o.pin).toBounds(o.radius_max*2200));
      selectionMap.fitBounds(bounds,{maxZoom:15});
    } else selectionMap.setView(point,14);
  }
  let loading=false;
  async function openPicker() {
    if(!picker.open || loading) return;
    const note=el("map-note");
    if(!window.L) {note.textContent="המפה לא נטענה. מסנני היישוב והמרחק זמינים.";return;}
    if(!selectionMap) {
      selectionMap=mapAt("picker-map",center()?.point || [32.12,34.818],center()?.point?14:13);
      districtLayer=L.layerGroup().addTo(selectionMap);
      selectionMap.on("click",event=>place(event.latlng));
      selectionMap.on("moveend",()=>{if(!spatial()) renderAreas();});
      if(mode==="polygon") selectionMap.doubleClickZoom.disable();
      if(vertices.length && mode==="polygon") selectionMap.fitBounds(vertices);
      else locate();
      refresh();
    }
    selectionMap.invalidateSize();
    if(meta.areas && !districts && !spatial()) {
      loading=true;
      note.textContent="טוען גבולות מהלמ״ס…";
      try {
        const [layer,names]=await Promise.all([getJson("api/budget/areas"),
          meta.labels ? getJson("api/budget/labels").catch(()=>({})) : {}]);
        hints=names;
        districts=[];
        for(const [key,polygon] of Object.entries(layer)) {
          const id=Number(key);
          if(cityFor(id)) districts.push({id,polygon,bounds:L.latLngBounds(polygon)});
        }
      } catch {
        districts=null;
        note.textContent="טעינת האזורים נכשלה. סגרו ופתחו את המפה כדי לנסות שוב.";
      } finally {loading=false;}
    }
    renderAreas();
  }
  picker.ontoggle=openPicker;
  picker.hidden=el("locate").hidden=!meta.areas && !meta.points;
  el("locate").onclick=()=>{
    if(origin.value && !center()?.point) {
      origin.setCustomValidity("בחרו יישוב מהרשימה.");
      origin.reportValidity();
      return;
    }
    picker.open=true;
    locate();
    picker.scrollIntoView({block:"start"});
  };
  origin.oninput=()=>{
    origin.setCustomValidity("");
    resetAddress();
    if(!adding && mode==="pin") pin=null;
    if(mode==="pin") renderAreas();
  };
  function refresh() {
    const tags=[];
    const ready=mode==="polygon"?closed:mode==="pin"?!!pin:selected.size>0;
    el("area-actions").hidden=!ready || !!draft || adding;
    if(mode==="polygon") tags.push(closed?"מצולע · "+vertices.length+" קודקודים":"מצולע פתוח");
    else if(mode==="pin") tags.push(pin?"עד "+max.value+" ק״מ · "+(addressLabel||"נקודה במפה"):"בחירת נקודה");
    else {
      if(max.value) tags.push("עד "+max.value+" ק״מ מ"+origin.value);
      if(selected.size) tags.push(selected.size+" אזורים");
    }
    if(mode==="pin" && extras.length) tags.push((extras.length+1)+" מוצאים · "+(el("join").value==="all"?"כולם":"לפחות אחד"));
    if(spatial() && holes.length) tags.push("החרגות · "+holes.length);
    if(spatial() && strict.checked) tags.push("ללא שיוך לפי חלקה בלבד");
    if(form.elements.population_min.value || form.elements.population_max.value) tags.push("טווח אוכלוסייה");
    for(const box of el("localities").querySelectorAll("details")) {
      if(box.querySelector("summary").textContent.endsWith(" · הכול")) continue;
      tags.push(box.querySelector("summary").textContent);
    }
    summary.textContent=heading+(tags.length?" · "+tags.join(" · "):"");
    if(selectionMap) {
      if(spatial()) renderAreas();
      if(circles) circles.remove();
      circles=radius(selectionMap,mode==="pin"?pin:mode==="polygon"?null:center()?.point);
    }
  }
  function reset() {
    showSales=meta.points;
    exclusions.pin=[];exclusions.polygon=[];holes=[];extras=[];el("join").value="any";
    pin=null;
    vertices=[];
    closed=false;
    strict.checked=false;
    metric.value="share";
    resetAddress();
    changeMode("areas");
    min.value=max.value="";
    savedRadius=["",""];
    el("use-center").disabled=false;
    selected.clear();
    codes.clear();
    origin.setCustomValidity("");
    updateTags();
    renderAreas();
  }
  function restore(q) {
    reset();
    origin.value=q.origin||"";
    if(q.polygon || q.pin) {
      pin=q.pin||null;
      vertices=q.polygon?.slice()||[];
      closed=vertices.length>2;
      strict.checked=!!q.strict_points;
      extras=structuredClone(q.origins||[]);
      el("join").value=q.join||"any";
      changeMode(pin?"pin":"polygon");
      holes=structuredClone(q.holes||[]);
    } else for(const id of q.areas||[]) {
      selected.add(id);codes.add(cityFor(id).code);
    }
    min.value=q.radius_min??"";max.value=q.radius_max??"";
    updateTags();renderAreas();refresh();
    if(selectionMap && vertices.length) selectionMap.fitBounds(vertices);
    else locate();
  }
  function newViewport(polygon) {
    restore({polygon,strict_points:strict.checked});
    invalidate();form.requestSubmit();
  }
  document.addEventListener("budget-near",e=>{
    if(!meta.points) return;
    restore({pin:e.detail,radius_max:1});
    invalidate();
  });
  el("draw").onclick=()=>{
    el("geo").open=picker.open=true;
    // Center on the chosen locality without adding a radius filter.
    const city=cities.get(singleCity());
    if(city?.point && !spatial() && !selected.size && !max.value) {
      origin.value=city.name;
      origin.setCustomValidity("");
      locate();
    }
    el("spatial").focus({preventScroll:true});
    el("spatial").scrollIntoView({block:"start"});
  };
  function showResults(fit=true) {
    sales?.remove();
    sales=null;
    resultsView.attach(resultMap,null,newViewport);
    if(!results.open || !resultRows) return;
    const note=el("legend");
    if(!window.L) {
      el("results-map").hidden=el("layers").parentElement.hidden=true;
      note.textContent="המפה לא נטענה. כל התוצאות זמינות בטבלה.";
      return;
    }
    summaryButton.textContent=query.areas.length?"השוואת אזורים":"השוואת יישובים";
    salesButton.setAttribute("aria-pressed",String(showSales));
    summaryButton.setAttribute("aria-pressed",String(!showSales));
    metric.parentElement.hidden=showSales;
    el("label").parentElement.hidden=!showSales || !source;
    el("viewport").hidden=!meta.points;
    el("list-mode").hidden=!source || !showSales;
    if(!showSales) el("list-mode").firstElementChild.click();
    if(!resultMap) resultMap=mapAt("results-map",[31.6,34.95],8);
    resultsView.attach(resultMap,null,newViewport);
    resultMap.closePopup();
    resultMap.invalidateSize();
    if(markers) markers.remove();
    markers=radius(resultMap,query.pin || (query.origin?cities.get(query.origin).point:null));
    const bounds=L.latLngBounds([]);
    if(query.polygon) {
      const shape=L.polygon(query.polygon,shapeStyle).addTo(markers);
      bounds.extend(shape.getBounds());
    }
    for(const h of query.holes||[]) L.polygon(h,holeStyle).addTo(markers);
    for(const o of query.origins||[]) bounds.extend(L.circle(o.pin,{...shapeStyle,fill:false,radius:o.radius_max*1000}).addTo(markers).getBounds());
    if(query.pin) bounds.extend(L.latLng(query.pin).toBounds(query.radius_max*2200));
    const byArea=query.areas.length>0;
    const shapes=new Map(byArea ? (districts||[]).map(d=>[d.id,d.polygon]) : []);
    if(showSales) {
      for(const id of query.areas) {
        const polygon=shapes.get(id);
        if(polygon) bounds.extend(L.polygon(polygon,{...shapeStyle,fillOpacity:0.07}).addTo(markers).getBounds());
      }
      sales=window.budgetSales({map:resultMap,rows:resultRows,query,fmt,postJson,note,bounds,source,view:source?resultsView:null});
      resultsView.attach(resultMap,sales,newViewport);
      el("fit").disabled=!bounds.isValid();
      if(fit && bounds.isValid()) resultMap.fitBounds(bounds,{padding:[32,32],maxZoom:17,animate:false});
      sales.start();
      return;
    }
    const entries=byArea ? resultRows.flatMap(row=>Object.entries(row.areas).map(([id,stats])=>
      ({...stats,city:row.city,areaId:Number(id)}))) : resultRows;
    const key=metric.value, title=metric.selectedOptions[0].textContent;
    const value=row=>key==="share"?Math.round(row.count*1000/row.total)/10:row[key];
    const display=n=>fmt(key==="sqm" && n!=null?Math.round(n):n)+(key==="share" && n!=null?"%":"");
    const numbers=entries.map(value).filter(n=>n!=null).sort((a,b)=>a-b);
    const low=key==="share"?10:numbers[Math.floor(numbers.length/3)];
    const high=key==="share"?50:numbers[Math.floor(2*numbers.length/3)];
    let shown=0;
    for(const row of entries) {
      const city=cities.get(row.city);
      const polygon=shapes.get(row.areaId);
      const point=row.marker || city.point;
      if(byArea ? !polygon : !point) continue;
      shown++;
      const n=value(row), small=row.count<query.minimum;
      const color=n==null?"#ccc":n>=high?"#083e72":n>=low?"#418ac4":"#d0e6fa";
      const style={color:"#102e48",weight:2,dashArray:small?"3 3":null,fillColor:color,fillOpacity:byArea ? 0.72 : 1};
      const marker=byArea ? L.polygon(polygon,style) : L.circleMarker(point,{...style,radius:8});
      marker.addTo(markers);
      bounds.extend(byArea ? marker.getBounds() : point);
      const label=fmt(byArea ? areaName(row.areaId) : row.city)+" · "+title+" · "+display(n);
      const popup=document.createElement("div");
      popup.dir="rtl";
      popup.innerHTML="<strong>"+label+"</strong><br>"+(small?"מתחת לסף העסקאות<br>":"")+
        "בטווח · "+fmt(row.count)+" מתוך "+fmt(row.total)+"<br>"+
        (key==="price"?"":"מחיר חציוני בטווח · "+fmt(row.price)+" ₪<br>")+"אוכלוסיית היישוב · "+fmt(city.population)+
        (row.distance!=null?"<br>מרחק · "+fmt(row.distance)+" ק״מ":"")+"<br>";
      const link=document.createElement("button");
      link.textContent=row.count?"עסקאות בטווח":"עסקאות להשוואה";
      link.onclick=()=>drill(row,link,row.areaId);
      popup.append(link);
      marker.bindTooltip(label).bindPopup(popup);
    }
    const scale=!numbers.length?"אין ערכים למדד זה. ":low===high?"כחול כהה מערך "+display(high)+" ומעלה. ":
      "כחול בהיר מתחת ל־"+display(low)+", בינוני מ־"+display(low)+" וכהה מ־"+display(high)+". ";
    note.textContent=(byArea ? "מוצגים "+shown+" אזורים עם עסקאות להשוואה ביישובים שבטבלה. " :
      query.polygon || query.pin ? "נקודה מייצגת אחת לכל יישוב בתוך הבחירה. " :
      "מוצגים "+shown+" מתוך "+resultRows.length+" יישובים לפי נקודת המרכז. ")+
      scale+"אפור מציין נתון חסר. קו מקווקו מציין מדגם מתחת לסף. לחצו לפירוט.";
    el("fit").disabled=!bounds.isValid();
    if(fit && bounds.isValid()) resultMap.fitBounds(bounds,{padding:[24,24],maxZoom:byArea || query.pin || query.polygon?17:13});
  }
  salesButton.onclick=()=>{if(!showSales) {showSales=true;showResults();}};
  summaryButton.onclick=()=>{if(showSales) {showSales=false;showResults();}};
  el("fit").onclick=()=>showResults();
  metric.onchange=()=>showResults(false);
  results.ontoggle=()=>showResults();
  return {matches,filters,reset,restore,refresh,spatial,clearShape() {restore({});invalidate();},
    geometry(){return mode==="polygon"?{polygon:vertices}:mode==="pin"?{pin}: {areas:[...selected]};},
    async loadAreas(ids){
      if(!districts) {
        const layer=await getJson("api/budget/areas");
        districts=Object.entries(layer).filter(([k])=>cityFor(+k)).map(([k,polygon])=>({id:+k,polygon,bounds:L.latLngBounds(polygon)}));
        if(meta.labels) hints=await getJson("api/budget/labels").catch(()=>({}));
      }
      const known=new Set(districts.map(d=>d.id));
      if(ids?.some(id=>!known.has(id))) throw Error("אחד האזורים השמורים חסר במפה הנוכחית. בחרו מחדש את השטח.");
    },display(rows,filters,below) {
    if(query===filters && lastBelow===below) return;
    lastBelow=below;
    resultRows=rows.slice();
    source=resultsView.prepare(resultRows,filters);
    query=filters;
    showResults();
  }};
};
