// Offline rendering and event tests for our own bundled report. Node standard library only.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "PowerFlex-Go.html"), "utf8");
const payload = html.match(/<script id="measured" type="application\/json">([\s\S]*?)<\/script>/)[1];
const D = JSON.parse(payload);
const src = html.match(/<script>([\s\S]*?)<\/script>/)[1];
assert.equal(src,fs.readFileSync(path.join(__dirname,"main.js"),"utf8"));
const handlers = {};
const nodes = {};
for(const [,id] of html.split("<script")[0].matchAll(/ id="([^"]+)"/g)){
  assert(!nodes[id]);
  nodes[id] = {id,innerHTML:"",textContent:"",scrollIntoView(){},getBoundingClientRect(){return {top:0}},
    addEventListener(k,f){handlers[id+":"+k]=f},
    insertAdjacentHTML(k,s){this.innerHTML+=s}};
}
nodes.measured={textContent:payload};
const document={getElementById:id=>{assert(nodes[id],id);return nodes[id]},
  querySelectorAll:()=>[],querySelector:()=>({focus(){}}),addEventListener:(k,f)=>handlers[k]=f};
vm.runInNewContext(src,{document},{timeout:5000});
const click=dataset=>handlers.click({target:{closest:()=>({dataset})}});
const select=(id,value)=>handlers[id+":change"]({target:{value}});
const check=id=>assert(!/\b(?:NaN|undefined)\b/.test(nodes[id].innerHTML),id);
const modes=["guarded","late_gate","churn","pool_fault","exact_slots"];
let count=0, faultCount=0;
for(const m of modes) {
  select("mode",m);
  click({pane:"agent"});
  for(let i=0;i<10;i++){
    click({step:String(i)});
    check("deepDetail");
    assert(nodes.deepDetail.innerHTML.includes(D.deep[m].trials[i].edit));
    click({trial:String(i)});
    check("trialDetail");
  }
  const tag=m==="exact_slots"?"original":m;
  click({pane:"code"});check("patch");
  if(tag!=="original")assert.equal(D.patch[m],fs.readFileSync(path.join(root,"patches",m+".patch"),"utf8"));
  for (const p of ["sdc","nvme"]){
    click({pane:"cost"});click({p});
    for(const site of D.lower.churn[p].baseline){click({site});check("siteDetail")}
    check("bound");check("hero");
    click({pane:"matrix"});
    const n=D.matrix[p].length;
    let passing=0,best=Infinity;
    for(let mask=0;mask<n;mask++){
      click({mask:String(mask)});check("outcome");count++;
      const item=nodes.outcome.innerHTML;
      assert(item.includes('class="num">'+D.matrix[p][mask][0]+" "));
      const good=!item.includes(">拒绝<");
      if(good){passing++;best=Math.min(best,D.matrix[p][mask][0])}
    }
    assert.equal(passing,m==="exact_slots"?1:m==="pool_fault"?D.feedback[p].survivors.length:D.plans[m][p].passing);
    assert.equal(best,D.wire[tag][p].calls);
    click({preset:"0"});handlers["bits:change"]({target:{dataset:{index:"0"}}});
    assert(nodes.outcome.innerHTML.includes("mask 1<"));
    click({pane:"speed"});
    for(const delay of ["0","2000","5000"]){
      click({delay}); check("latency");check("scale");check("stream");
      assert(nodes.latency.innerHTML.includes(D.summary.repeat[tag][p][delay].median_ms.toFixed(2)));
    }
    click({pane:"fault"});
    for (const rule of ["named","ordered"]){
      click({rule});
      const all=(rule==="named"?D.calls:D.orderedCalls)[tag][p];
      const diff=rule==="named"?D.rpc[tag][p].differences:D.ordinalDiff[tag][p];
      for(const key of Object.keys(all)){
        assert(nodes.faultChoice.innerHTML.includes('value="'+key+'"'));
        select("faultChoice",key);check("compare");faultCount++;
        assert.equal(nodes.compare.innerHTML.includes("严格比较发现差异"),!!diff[key]);
      }
    }
  }
}
click({pick:"1"});assert(nodes.patch.innerHTML.includes("pool_fault"));
console.log("PASS",count,"matrix selections,",faultCount,"gRPC comparisons, 50 deep proposals, 10 initial proposals");

