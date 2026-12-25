"use strict";

// Rows carry only packed locations. Keep the full set in typed arrays and put
// just the visible symbols on Leaflet, even for a 36-month nationwide search.
window.budgetSales = function({map, rows, query, fmt, postJson, note, bounds, source, view, adapter}) {
  const total=rows.reduce((n,row)=>n+row.count,0);
  const count=source?.count ?? rows.reduce((n,row)=>n+(row.points||"").length/16,0);
  const x=new Float64Array(count), y=new Float64Array(count);
  const ids=new Uint32Array(count), cities=new Uint16Array(count);
  const markers=L.layerGroup().addTo(map);
  let cursor=0, popup, pending;
  if(source) {
    for(let i=0;i<count;i++) {
      const r=source.get(i), point=map.project([r.lat,r.lon],0);
      x[i]=point.x;y[i]=point.y;ids[i]=r.id;cities[i]=r.cityIndex;
      bounds.extend([r.lat,r.lon]);
    }
  } else rows.forEach((row,city)=>{
    if(!row.points) return;
    const bytes=Uint8Array.from(atob(row.points),ch=>ch.charCodeAt(0));
    const view=new DataView(bytes.buffer);
    for(let offset=0;offset<bytes.length;offset+=12) {
      const lat=view.getInt32(offset+4,true)/1e5, lon=view.getInt32(offset+8,true)/1e5;
      const point=map.project([lat,lon],0);
      x[cursor]=point.x;
      y[cursor]=point.y;
      ids[cursor]=view.getUint32(offset,true);
      cities[cursor++]=city;
      bounds.extend([lat,lon]);
    }
  });
  const location=i=>map.unproject([x[i],y[i]],0);
  note.textContent=total ? "מיקום זמין ל־"+fmt(count)+" מתוך "+fmt(total)+" עסקאות בטווח המחיר. "+
    (count<total?"עסקאות ללא מיקום מופיעות בטבלה בלבד. ":"")+
    (count?"לחצו על מספר להגדלה ועל סיכה לפרטי העסקה. המיקומים משוערים.":"") :
    "אין עסקאות בטווח המחיר ביישובים המוצגים. אפשר לשנות את המסננים או לכלול יישובים מתחת לסף.";

  if(adapter) note.textContent=adapter.note;
  function card(city,r) {
    const fields=[
      ["סוג נכס",r.type],["חדרים",r.rooms],["שטח",r.area==null?null:fmt(r.area)+" מ״ר"],
      ["קומה",r.floor??r.floor_text],["גיל במכירה",r.future?"בנייה עתידית":r.age],
      ["מחיר למ״ר",r.area?fmt(Math.round(r.price/r.area))+" ₪":null],
      ["מרחק",r.meters==null?null:fmt(r.meters)+" מ׳"]
    ];
    if(r.cluster) fields.unshift(["אשכול",r.cluster],["אזור 2011",r.zone11%10000]);
    const basis=["","התאמה לעסקה","תת־חלקה","חלקה בלבד"][r.basis];
    const partial=r.sale_portion>0 && r.sale_portion<1;
    if(partial || r.price_corrected) fields.unshift(["סכום העסקה",fmt(r.price_ils)+" ₪"],["חלק נמכר",(r.sale_portion*100).toLocaleString("he-IL",{maximumFractionDigits:6})+"%"]);
    if(r.price_corrected) fields.unshift(["◆ מחיר מתוקן",r.price_review_note]);
    return '<strong>'+(partial?"שווי מחושב לנכס שלם ":"")+fmt(r.price)+' ₪</strong> · '+fmt(r.date.split("-").reverse().join("."))+
      '<div class="sale-address">'+fmt(r.address||city)+window.NadlanLocation.badge(r,'address')+(r.address && !r.address.includes(city)?" · "+fmt(city):"")+'</div>'+
      '<dl>'+fields.map(([label,v])=>'<div><dt>'+label+'</dt><dd>'+fmt(v)+(label==='קומה'?window.NadlanLocation.badge(r,'floor'):'')+'</dd></div>').join("")+'</dl>'+
      '<small>מקור המיקום · '+basis+(!r.address_status && r.inferred_location?" · "+fmt(r.location_note || "שיוך משוער"):"")+
      (r.reason?" · "+fmt(r.reason):"")+'</small>';
  }
  function show(group) {
    const panel=document.createElement("div");
    panel.className="budget-sale";
    panel.dir="rtl";
    const body=document.createElement("div");
    body.setAttribute("role","status");
    panel.append(body);
    let current=0;
    const nav=document.createElement("div");
    if(group.length>1) {
      nav.className="sale-pages";
      nav.innerHTML='<button type="button" class="secondary">הקודמת</button><span></span>'+
        '<button type="button" class="secondary">הבאה</button>';
      nav.firstChild.onclick=()=>load(current-1);
      nav.lastChild.onclick=()=>load(current+1);
      panel.append(nav);
    }
    if(popup) popup.remove();
    popup=L.popup({maxWidth:Math.min(300,map.getSize().x-64),autoPanPadding:[12,12],offset:[0,-12]})
      .setLatLng(location(group[0])).setContent(panel).openOn(map);
    popup.on("remove",()=>pending?.abort());
    async function load(index) {
      current=index;
      const i=group[index], city=rows[cities[i]].city;
      if(group.length>1) {
        nav.children[1].textContent=fmt(index+1)+" מתוך "+fmt(group.length);
        nav.firstChild.disabled=index===0;
        nav.lastChild.disabled=index===group.length-1;
      }
      pending?.abort();
      const controller=pending=new AbortController();
      body.textContent="טוען פרטי עסקה…";
      popup.setLatLng(location(i)).update();
      try {
        if(adapter) {
          adapter.show(body,i);
          popup.update();
          return;
        }
        const {data}=await postJson("api/budget",{...query,detail:city,map_id:ids[i]}, {signal:controller.signal});
        if(controller.signal.aborted) return;
        if(data.total===1) {
          body.innerHTML=card(city,data.rows[0]);
          if(view) {
            view.favorite?.(body,city,ids[i],data.rows[0]);
            const open=document.createElement("button");
            open.type="button";open.className="secondary";open.textContent="הצגה בטבלה";
            open.onclick=()=>view.viewGroup(group,i);
            body.append(open);
            view.mark?.(i);
          }
        }
        else body.textContent="העסקה אינה זמינה עוד. הפעילו את החיפוש מחדש.";
      } catch(error) {
        if(controller.signal.aborted) return;
        body.textContent=error.message+" ";
        const again=document.createElement("button");
        again.type="button";
        again.textContent="ניסיון חוזר";
        again.onclick=()=>load(index);
        body.append(again);
      }
      popup.update();
    }
    load(0);
  }
  function activate(group) {
    if(group.length>1) view?.cluster(group);
    if(group.length===1 || map.getZoom()>=map.getMaxZoom()) return show(group);
    const area=L.latLngBounds([]);
    for(const i of group) area.extend(location(i));
    if(area.getSouthWest().equals(area.getNorthEast())) return show(group);
    const zoom=map.getBoundsZoom(area,false,[76,76]);
    map.setView(area.getCenter(),Math.max(zoom,map.getZoom()+1));
  }
  function symbol(group) {
    const single=group.length===1, n=fmt(group.length);
    const title=single?"פרטי עסקה · "+rows[cities[group[0]]].city:n+" עסקאות · הגדלה או מעבר בין עסקאות";
    const text=single && view?view.label(group[0]):"";
    const size=single?32:group.length<10?34:group.length<100?40:group.length<1000?46:56;
    const icon=L.divIcon({className:single?"sale-pin":"sale-cluster",html:single?"":n,
      iconSize:[size,size],iconAnchor:single?[16,28]:[size/2,size/2]});
    if(text) Object.assign(icon.options,{className:"sale-value",html:text,iconSize:[86,28],iconAnchor:[43,14]});
    adapter?.style?.(icon,group);
    const marker=L.marker(location(group[0]),{icon,title,riseOnHover:true}).addTo(markers);
    marker.members=group;
    if(view && !single) {
      marker.bindTooltip(()=>view.summary(group),{direction:"top"});
      marker.on("contextmenu",e=>{L.DomEvent.stop(e.originalEvent);view.viewGroup(group,group[0]);});
    }
    marker.getElement().setAttribute("aria-label",title);
    marker.on("click",()=>activate(group));
    marker.on("keydown",event=>{
      if(["Enter"," "].includes(event.originalEvent.key)) {
        L.DomEvent.stop(event.originalEvent);
        activate(group);
      }
    });
  }
  function draw() {
    markers.clearLayers();
    const scale=map.getZoomScale(map.getZoom(),0), {min,max}=map.getPixelBounds();
    const cells=window.budgetSales.cluster(x,y,scale,min,max,view?.wide()?92:56);
    const visible=[];
    for(const bucket of cells) for(const group of bucket) {
      symbol(group);
      if(view) for(const i of group) visible.push(i);
    }
    view?.visible(visible);
  }
  return {draw, focus(i) {
    if(i<0 || i>=count) return;
    map.setView(location(i),Math.min(map.getMaxZoom(),18),{animate:false});
    show([i]);
  },city(city) {
    const b=L.latLngBounds([]);
    for(let i=0;i<count;i++) if(rows[cities[i]].city===city) b.extend(location(i));
    if(b.isValid()) map.fitBounds(b,{padding:[32,32],maxZoom:17,animate:false});
  },highlight(city) {
    markers.eachLayer(m=>m.getElement()?.classList.toggle("sale-highlight",!!city && m.members.some(i=>rows[cities[i]].city===city)));
  },start() {
    draw();
    map.on("moveend",draw);
  },remove() {
    map.off("moveend",draw);
    pending?.abort();
    popup?.remove();
    markers.remove();
  }};
};

window.budgetSales.cluster = function(x,y,scale,min,max,step=56) {
  // Search neighboring cells too, so close points across a grid edge merge.
  // Each anchor is an actual hit, including for concave polygon searches.
  const grid=new Map();
  for(let i=0;i<x.length;i++) {
    const px=x[i]*scale, py=y[i]*scale;
    if(px<min.x || px>max.x || py<min.y || py>max.y) continue;
    const a=Math.floor(px/step), b=Math.floor(py/step);
    let best=step*step, match;
    for(let u=a-1;u<=a+1;u++) for(let v=b-1;v<=b+1;v++) {
      const bucket=grid.get(u*10000000+v);
      if(!bucket) continue;
      for(const group of bucket) {
        const j=group[0];
        const d=(px-x[j]*scale)**2+(py-y[j]*scale)**2;
        if(d<best) {best=d;match=group;}
      }
    }
    if(match) match.push(i);
    else {
      const key=a*10000000+b;
      if(!grid.has(key)) grid.set(key,[]);
      grid.get(key).push([i]);
    }
  }
  return grid.values();
};
