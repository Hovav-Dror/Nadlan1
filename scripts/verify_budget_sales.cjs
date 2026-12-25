// Run with Node. No browser, network or npm packages required.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const window={};
vm.runInNewContext(fs.readFileSync("frontend/assets/budget-sales.js","utf8"),{window});

function groups(x,y,scale=1,min={x:0,y:0},max={x:1000,y:1000}) {
  const cells=window.budgetSales.cluster(x,y,scale,min,max);
  return Array.from(cells).flat().map(g=>Array.from(g));
}

// Neighboring points straddle both cell boundaries. Identical points remain
// accessible as separate sales at every zoom, including at the edge of the map.
const x=[55,57,57,160,250], y=[55,57,57,160,250];
assert.deepEqual(groups(x,y),[[0,1,2],[3],[4]]);
assert.deepEqual(groups(x,y,32),[]);
assert.deepEqual(groups(x,y,32,{x:1760,y:1760},{x:1824,y:1824}),[[0],[1,2]]);
assert.deepEqual(groups(x,y,1,{x:57,y:57},{x:160,y:160}),[[1,2],[3]]);
assert.deepEqual(groups([],[]),[]);
const xs=Float64Array.from({length:180000},(_,i)=>i%900);
const ys=Float64Array.from(xs,(_,i)=>Math.floor(i/900));
const dense=groups(xs,ys);
assert(dense.length<150);
const seen=new Uint8Array(xs.length);
for(const group of dense) for(const i of group) {
  assert.equal(seen[i],0);
  seen[i]=1;
}
assert(seen.every(n=>n===1));
console.log("PASS: cluster edges, zoom, repeated coordinates, viewport clipping and 180,000 distinct sales");

vm.runInNewContext(fs.readFileSync("frontend/assets/budget-view.js","utf8"),{window,atob});
const records=Buffer.alloc(48);
records.writeUInt32LE(4,0);
records.writeUInt32LE(3200000,4);
records.writeUInt32LE(3480000,8);
records.writeUInt32LE(123,12);
records.writeFloatLE(80,16);
records[20]=1;
records[21]=7;
records.writeUInt16LE(20000,22);
records.writeUInt32LE(2000000,24+12);
const rows=[{city:"A",count:2,facts:records.toString("base64")}];
for(let i=0;i<2;i++) {
  const source=window.budgetFacts(rows);
  assert.equal(source.count,1);
  assert.equal(source.get(0).price,4294967419);
  assert.equal(source.get(0).rooms,3.5);
  assert.equal(source.get(0).day,20000);
  const all=[];
  source.each(row=>all.push(row));
  assert.equal(all.length,2);
  assert.equal(all[1].area,null);
}
console.log("PASS: packed price, date and rooms, shared buffers, unmapped sales included in statistics");
rows[0].partial_sales={"4":[1000000,.25]};
records[20]=0;
records.writeUInt32LE(4000000,12);
rows[0].facts=records.toString("base64");
const mixed=window.budgetFacts(rows);
assert.equal(mixed.get(0).price_ils,1000000);
assert.equal(mixed.get(0).sale_portion,.25);
assert.equal(mixed.get(0).price,4000000);
assert.equal(mixed.get(0).sqm,50000);
const deals=[];
mixed.each(r=>deals.push(r));
assert.equal(deals[1].sale_portion,1);
assert.equal(deals[1].price_ils,deals[1].price);
console.log("PASS: budget map distinguishes reported and whole-property prices");
