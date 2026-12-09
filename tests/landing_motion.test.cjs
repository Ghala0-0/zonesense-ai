const assert=require("assert"),fs=require("fs"),vm=require("vm");
const template=fs.readFileSync("zonesense/presentation/templates/index.html","utf8");
const script=fs.readFileSync("zonesense/presentation/static/landing.js","utf8");
const elements=[],ids={},docEvents={},winEvents={},frames=[],observers=[];
function create(attrs={}){
  const set=new Set((attrs.class||"").split(/\s+/).filter(Boolean)),events={};
  const e={id:attrs.id||"",dataset:{},style:{values:{},setProperty(k,v){this.values[k]=v}},attrs:{...attrs},rect:{top:1000,bottom:2000,height:1000},offsetWidth:400,textContent:"",innerHTML:"",
    classList:{add:k=>set.add(k),remove:k=>set.delete(k),contains:k=>set.has(k),toggle(k,b){const on=b===undefined?!set.has(k):b;if(on)set.add(k);else set.delete(k);return on}},
    setAttribute(k,v){this.attrs[k]=String(v)},addEventListener(k,f){(events[k]??=[]).push(f)},emit(k,obj={}){(events[k]||[]).forEach(fn=>fn({preventDefault(){},...obj}))},click(){this.emit("click")},focus(){},getBoundingClientRect(){return this.rect}};
  for(const [k,v] of Object.entries(attrs))if(k.startsWith("data-"))e.dataset[k.slice(5).replace(/-([a-z])/g,(_,c)=>c.toUpperCase())]=v;
  if(e.id)ids[e.id]=e;elements.push(e);return e;
}
for(const m of template.matchAll(/<[a-z][\w-]*\b([^>]*?)>/gi)){
 const attrs=Object.fromEntries([...m[1].matchAll(/([\w:-]+)="([^"]*)"/g)].map(a=>[a[1],a[2]]));if(attrs.id||attrs.class||Object.keys(attrs).some(k=>k.startsWith("data-")))create(attrs);
}
const qsAll=sel=>{
 if(sel==="#living-links a")return [];
 if(sel.startsWith("#"))return ids[sel.slice(1)]?[ids[sel.slice(1)]]:[];
 if(sel.startsWith("."))return elements.filter(e=>e.classList.contains(sel.slice(1)));
 if(sel.startsWith("[")){let k=sel.slice(1,-1).replace(/^data-/,"").replace(/-([a-z])/g,(_,c)=>c.toUpperCase());return elements.filter(e=>k in e.dataset);}
 return [];
};
const qs=sel=>qsAll(sel)[0]||null;
const reduced={matches:false,events:{},addEventListener(k,v){this.events[k]=v}},wide={matches:true,events:{},addEventListener(k,v){this.events[k]=v}};
let time=0;
const doc={querySelector:qs,querySelectorAll:qsAll,documentElement:create(),addEventListener(k,v){docEvents[k]=v}};
const ctx=vm.createContext({document:doc,window:{innerHeight:900,matchMedia(q){return q.includes("reduced-motion")?reduced:wide},addEventListener(k,v){winEvents[k]=v}},performance:{now:()=>time},requestAnimationFrame:f=>{frames.push(f);return frames.length},IntersectionObserver:class{constructor(cb){this.cb=cb;this.targets=[];observers.push(this)}observe(x){this.targets.push(x)}unobserve(x){this.targets=this.targets.filter(e=>e!==x)}disconnect(){this.targets=[]}},console});
function flush(){let count=0;while(frames.length&&count++<100){time+=100;frames.shift()(time)}assert(!frames.length)}
qs(".living-hero").rect={top:0,bottom:800,height:800};qs(".twin-chapter").rect={top:2300,bottom:3650,height:1350};qs(".twin-sticky").rect={top:2300,bottom:3000,height:700};
vm.runInContext(script,ctx);flush();
assert(doc.documentElement.classList.contains("motion-enabled"));
ids["nav-toggle"].click();assert(ids["living-links"].classList.contains("open"));docEvents.keydown({key:"Escape"});assert(!ids["living-links"].classList.contains("open"));
qsAll("[data-sensor]").find(e=>e.dataset.sensor==="co2").click();
assert.equal(ids["sensor-photo-value"].textContent,"680 ppm");assert(ids["sensor-photo-laboratory"].classList.contains("active"));
qs(".twin-chapter").rect={top:-400,bottom:950,height:1350};winEvents.scroll();flush();
assert.equal(ids["floor-info-title"].textContent,"Ground floor");
assert.equal(qsAll(".floor-layer").find(e=>e.dataset.floor==="ground").style.values["--shift"],"120.8px");
qsAll("[data-floor-select]").find(e=>e.dataset.floorSelect==="first").click();
assert.equal(ids["floor-info-title"].textContent,"Floor 01");
qsAll(".floor-layer").find(e=>e.dataset.floor==="second").emit("keydown",{key:"Enter"});
assert.equal(ids["floor-info-title"].textContent,"Floor 02");
qsAll("[data-step]").find(e=>e.dataset.step==="approve").click();assert(ids["control-visual"].innerHTML.includes("Awaiting approval"));assert.equal(ids["control-title"].textContent,"The resident makes the decision.");
qsAll("[data-step]").find(e=>e.dataset.step==="approve").emit("keydown",{key:"ArrowRight"});assert(ids["control-visual"].innerHTML.includes("Decision history"));
for(const observer of observers)observer.cb([...observer.targets].map(target=>({isIntersecting:true,target})));flush();
assert(qs(".analytics-grid").classList.contains("is-visible"));
assert(qsAll("[data-count]").find(e=>e.dataset.count==="100").textContent==="100%");
reduced.matches=true;reduced.events.change();flush();assert(!doc.documentElement.classList.contains("motion-enabled"));
assert.equal(qsAll(".floor-layer").find(e=>e.dataset.floor==="ground").style.values["--shift"],"120px");
console.log("Landing interactions, scroll separation, counter reveals, keyboard controls and reduced motion passed.");
