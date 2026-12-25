"use strict";

// Same order as budget_points.facts. Keep the packed buffer, and create row objects
// only on demand for the viewport, cluster tooltips and paged previews.
window.budgetFacts=function(rows) {
  const total=rows.reduce((n,r)=>n+r.count,0);
  const city=new Uint16Array(total), offset=new Uint32Array(total);
  let count=0;
  const views=rows.map((row,c)=>{
    if(!row.facts) return null;
    if(typeof row.facts==="string") {
      const raw=atob(row.facts), bytes=new Uint8Array(raw.length);
      for(let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i);
      row.facts=new DataView(bytes.buffer);
    }
    const view=row.facts;
    row.mapped=0;
    for(let p=0;p<view.byteLength;p+=24) if(view.getInt32(p+4,true)) {
      city[count]=c;offset[count++]=p;row.mapped++;
    }
    return view;
  });
  function read(c,p) {
    const v=views[c], price=v.getUint32(p+12,true)+4294967296*v.getUint8(p+20);
    const area=v.getFloat32(p+16,true)||null;
    const day=v.getUint16(p+22,true);
    const id=v.getUint32(p,true), partial=rows[c].partial_sales?.[id];
    const correction=rows[c].corrected_sales?.[id];
    return {city:rows[c].city,cityIndex:c,id,lat:v.getInt32(p+4,true)/1e5,
      price_ils:correction?.[0]??partial?.[0]??price,sale_portion:partial?.[1]??1,
      price_corrected:!!correction,price_review_note:correction?.[1],
      lon:v.getInt32(p+8,true)/1e5,price,area,sqm:area?price/area:null,rooms:v.getUint8(p+21)/2||null,day};
  }
  return {count,total,get:i=>read(city[i],offset[i]),lookup(name) {
    const target=rows.findIndex(r=>r.city===name), positions=new Map();
    for(let i=0;i<count;i++) if(city[i]===target) positions.set(views[target].getUint32(offset[i],true),i);
    return positions;
  },each(fn) {
    views.forEach((v,c)=>{if(v) for(let p=0;p<v.byteLength;p+=24) fn(read(c,p));});
  }};
};

window.budgetView=function({el,fmt}) {
  const root=el("workspace"), box=el("result-map"), side=el("side"), list=el("visible-deals");
  let layout=window.matchMedia?.("(max-width: 900px)").matches?"map":"split";
  let map, sales, source, subset=[], page=0, selected=-1, mode="cities", pinned=false;
  let submitMap, returnFocus, includePartial=false;
  const date=d=>new Date(d*86400000).toISOString().slice(0,10);
  const median=a=>{
    if(!a.length) return null;
    a.sort((x,y)=>x-y);
    return (a[(a.length-1)>>1]+a[a.length>>1])/2;
  };
  function describe(each,distribution=false) {
    const prices=[], areas=[], sqm=[], rooms=[], cities=new Set(), sizes=new Map(), periods=new Map();
    each(r=>{
      cities.add(r.city);prices.push(r.price);
      if(r.area) {areas.push(r.area);sqm.push(r.sqm);}
      if(r.rooms) {
        rooms.push(r.rooms);
        if(distribution && r.area) {if(!sizes.has(r.rooms)) sizes.set(r.rooms,[]);sizes.get(r.rooms).push(r.area);}
      }
      if(distribution) {
        const period=date(r.day).slice(0,7);
        periods.set(period,(periods.get(period)||0)+1);
      }
    });
    const price=median(prices);
    return {price,n:prices.length,cities:cities.size,area:median(areas),rooms:median(rooms),sqm:median(sqm),prices,sizes,periods};
  }
  const value=(n,unit="")=>n==null?"—":fmt(Math.round(n*10)/10)+unit;
  function present(s) {
    const cards=[["עסקאות בטווח",fmt(s.n)],["יישובים",fmt(s.cities)],["מחיר חציוני",value(s.price," ₪")],
      ["שטח חציוני",value(s.area," מ״ר")],["חציון למ״ר",value(s.sqm==null?null:Math.round(s.sqm)," ₪")]];
    el("cards").innerHTML=cards.map(([label,v])=>'<div><span>'+label+'</span><strong><bdi>'+v+'</bdi></strong></div>').join("");
    const groups=el("distribution").querySelector("div");
    groups.replaceChildren();
    if(!s.n) return;
    const band=Math.max(1,Math.ceil((s.prices.at(-1)-s.prices[0]+1)/8)), buckets=[];
    for(const p of s.prices) {
      const i=Math.floor((p-s.prices[0])/band);
      buckets[i]=(buckets[i]||0)+1;
    }
    function bars(heading,items) {
      const high=Math.max(...items.map(pair=>pair[1]),1);
      groups.insertAdjacentHTML("beforeend",'<section><h3>'+heading+'</h3>'+items.map(([k,v,t])=>
        '<div class="budget-bin"><bdi>'+k+'</bdi><strong>'+fmt(v)+(t||"")+'</strong><i style="width:'+100*v/high+'%"></i></div>').join("")+'</section>');
    }
    bars("עסקאות לפי מחיר (₪)",buckets.map((n,i)=>[fmt(s.prices[0]+i*band)+" – "+fmt(Math.min(s.prices.at(-1),s.prices[0]+(i+1)*band-1)),n]).filter(Boolean));
    bars("שטח חציוני לפי חדרים",[...s.sizes].sort((a,b)=>a[0]-b[0]).map(([rooms,a])=>[rooms+" חד׳ · "+fmt(a.length)+" עסקאות",median(a)," מ״ר"]));
    bars("עסקאות לפי חודש",[...s.periods].sort().reverse());
  }
  function setLayout(next) {
    layout=next;
    root.dataset.layout=layout;
    box.hidden=layout==="table";side.hidden=layout==="map";
    if(!box.hidden) box.open=true;
    for(const b of el("layout").children) b.setAttribute("aria-pressed",String(b.dataset.layout===layout));
    requestAnimationFrame(()=>map?.invalidateSize());
  }
  function setList(next) {
    mode=next;
    el("city-list").hidden=mode==="deals";
    list.hidden=mode!=="deals";
    for(const b of el("list-mode").children) b.setAttribute("aria-pressed",String(b.dataset.list===mode));
    if(mode==="deals") render();
  }
  function render() {
    const start=page*30;
    list.innerHTML='<div class="budget-bar"><strong>'+fmt(subset.length)+(pinned?" עסקאות בבחירה":" עסקאות בתחום המפה")+
      '</strong><button class="secondary" data-visible>עדכון לפי המפה</button></div>'+
      '<div class="table-wrap"><table><thead><tr><th>יישוב</th><th>תאריך</th>'+
      (includePartial?'<th>סכום העסקה (₪)</th><th>חלק נמכר</th><th>שווי מחושב לנכס שלם (₪)</th>':'<th>מחיר (₪)</th>')+
      '<th>מ״ר</th><th>חדרים</th><th>₪ למ״ר</th></tr></thead><tbody>'+
      subset.slice(start,start+30).map(i=>{
        const r=source.get(i);
        return '<tr data-point="'+i+'" class="'+(selected===i?"sale-active":"")+'"><td><button data-sale="'+i+'">'+fmt(r.city)+'</button></td><td>'+date(r.day).split("-").reverse().join(".")+
          (includePartial?'</td><td>'+fmt(r.price_ils)+'</td><td>'+(r.sale_portion*100).toLocaleString("he-IL",{maximumFractionDigits:6})+'%':'')+
          '</td><td>'+fmt(r.price)+(r.price_corrected?' · ◆ מתוקן · '+fmt(r.price_review_note):'')+'</td><td>'+fmt(r.area)+'</td><td>'+fmt(r.rooms)+'</td><td>'+fmt(r.sqm?Math.round(r.sqm):null)+'</td></tr>';
      }).join("")+'</tbody></table></div>'+
      (subset.length>30?'<div class="budget-bar"><button data-step="-1" '+(!page?"disabled":"")+'>הקודם</button> '+(page+1)+' / '+Math.ceil(subset.length/30)+' <button data-step="1" '+(start+30>=subset.length?"disabled":"")+'>הבא</button></div>':"");
  }
  function visible(indices) {
    if(pinned || !source || box.hidden) return;
    subset=indices;page=0;
    if(mode==="deals") render();
  }
  function viewGroup(group,i) {
    if(box.classList.contains("budget-expanded")) expand(false);
    pinned=true;subset=group;selected=i;
    page=Math.max(0,Math.floor(group.indexOf(i)/30));
    if(layout==="map") setLayout("split");
    setList("deals");
    side.scrollIntoView({block:"start"});
  }
  function expand(active) {
    if(active) returnFocus=document.activeElement;
    box.classList.toggle("budget-expanded",active);
    document.body.classList.toggle("budget-locked",active);
    el("expand").textContent=active?"יציאה ממסך מלא":"מסך מלא";
    if(active) {box.open=true;el("expand").focus();}
    else returnFocus?.focus();
    map?.invalidateSize();
  }
  el("expand").onclick=()=>expand(!box.classList.contains("budget-expanded"));
  document.addEventListener("keydown",e=>{
    if(!box.classList.contains("budget-expanded")) return;
    if(e.key==="Escape") expand(false);
    if(e.key==="Tab") {
      const controls=[...box.querySelectorAll('button:not(:disabled),select,summary,[tabindex="0"],a')].filter(b=>b.getClientRects().length);
      const end=e.shiftKey?controls[0]:controls.at(-1);
      if(end && document.activeElement===end) {e.preventDefault();(e.shiftKey?controls.at(-1):controls[0]).focus();}
    }
  });
  for(const b of el("layout").children) b.onclick=()=>{
    setLayout(b.dataset.layout);
    if(layout==="table") setList("cities");
    el("result-options").scrollIntoView({block:"start"});
  };
  for(const b of el("list-mode").children) b.onclick=()=>{if(b.dataset.list==="deals"){pinned=false;sales?.draw();}setList(b.dataset.list);};
  list.onclick=e=>{
    const b=e.target.closest("button");
    if(!b) return;
    if(b.dataset.sale!=null) {
      const i=+b.dataset.sale;
      pinned=true;selected=i;render();
      if(layout==="table" || !box.open) setLayout("split");
      requestAnimationFrame(()=>{map?.invalidateSize();sales?.focus(i);});
    } else if(b.dataset.step) {page+=+b.dataset.step;render();}
    else {pinned=false;sales?.draw();}
  };
  el("label").onchange=()=>sales?.draw();
  el("viewport").onclick=()=>{
    if(!map) return;
    const b=map.getBounds(), south=Math.max(28,b.getSouth()),north=Math.min(35,b.getNorth()),
      west=Math.max(33,b.getWest()),east=Math.min(37,b.getEast());
    if(south>=north || west>=east) {el("legend").textContent="חזרו לשטח ישראל כדי לחפש באזור המוצג.";return;}
    if(box.classList.contains("budget-expanded")) expand(false);
    submitMap([[south,west],[north,west],[north,east],[south,east]]);
  };
  el("viewport").title="מחליף את בחירת השטח הקודמת ושומר על יתר המסננים";
  setLayout(layout);setList(mode);
  return {
    prepare(rows,q) {
      includePartial=!!(q.include_partial || q.include_corrected);
      pinned=false;selected=-1;subset=[];setLayout(layout);
      source=q.map_facts?window.budgetFacts(rows):null;
      const stats=source?describe(source.each,true):null;
      if(stats) present(stats);else el("cards").replaceChildren();
      el("list-mode").hidden=!source || !window.L;
      if(!source || !window.L) {setList("cities");setLayout("table");}
      if(mode==="deals") render();
      return source;
    },
    attach(m,layer,search) {
      map=m;sales=layer;submitMap=search;
      el("cluster-info").hidden=true;el("cluster-info").replaceChildren();
    },
    table(){if(layout==="map") setLayout("table");setList("cities");},
    focusCity(city) {
      if(layout==="table" || !box.open) setLayout("split");
      el("sales-layer").click();
      requestAnimationFrame(()=>{map?.invalidateSize();sales?.city(city);box.scrollIntoView({block:"nearest"});});
    },
    highlight:city=>sales?.highlight(city),
    linkDetails(table,city,rows) {
      const positions=source?.lookup(city);
      for(const [i,tr] of [...table.querySelectorAll("tbody tr")].entries()) {
        const r=rows[i],cell=tr.insertCell();
        cell.className="budget-deal-actions";
        this.favorite(cell,city,r.map_id,r);
        const j=positions?.get(r.map_id);
        if(j!=null && window.L) {
          const b=document.createElement("button");
          b.type="button";b.textContent="במפה";
          b.onclick=()=>{
            if(layout==="table" || !box.open) setLayout("split");
            el("sales-layer").click();
            requestAnimationFrame(()=>{
              box.scrollIntoView({block:"center"});
              map?.invalidateSize();sales?.focus(j);
            });
          };
          cell.append(b);
        }
      }
    },
    cluster(group) {
      const panel=el("cluster-info");
      panel.hidden=false;
      panel.textContent=this.summary(group);
      const b=document.createElement("button");
      b.type="button";b.className="secondary";b.textContent="הקבוצה בטבלה";
      b.onclick=()=>viewGroup(group,group[0]);
      const close=document.createElement("button");
      close.type="button";close.className="secondary";close.textContent="סגירה";
      close.onclick=()=>{panel.hidden=true;panel.replaceChildren();};
      panel.append(b,close);
    },
    visible,viewGroup,expand,describe,
    wide:()=>!!el("label").value,
    mark(i) {
      selected=i;
      if(mode!=="deals") return;
      const pos=subset.indexOf(i);
      if(pos!==-1) {page=Math.floor(pos/30);render();}
    },
    summary(group) {
      const s=describe(fn=>group.forEach(i=>fn(source.get(i))));
      return fmt(s.n)+" עסקאות · חציון "+value(s.price," ₪")+" · "+value(s.area," מ״ר")+" · "+value(s.rooms," חד׳")+
        " · "+value(s.sqm===null?null:Math.round(s.sqm)," ₪ למ״ר")+" · "+fmt(s.prices[0])+"–"+fmt(s.prices.at(-1))+" ₪";
    },
    label(i) {
      const key=el("label").value;
      if(!key) return "";
      const r=source.get(i);
      return key==="year"?date(r.day).slice(0,4):key==="price"?fmt(Math.round(r.price/10000)/100)+" מ׳":
        key==="sqm"?value(r.sqm==null?null:Math.round(r.sqm)," ₪"):value(r[key],key==="area"?" מ״ר":" חד׳");
    }
  };
};
