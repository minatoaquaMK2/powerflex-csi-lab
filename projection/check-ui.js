// Exercise the offline report without a network or browser. This tests the
// event handlers and embedded results, not layout or CSS.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const code=fs.readFileSync('PowerFlex-CSI-Lab.html','utf8').split('<script>')[1].split('</script>')[0];
const data=JSON.parse(fs.readFileSync('results/search.json','utf8'));
class Element{
 constructor(){this.children=[];this.html='';this.classList={toggle(){}}}
 append(x){this.children.push(x)}
 set innerHTML(v){this.html=v;this.children=[];if(v.includes('class="tags"'))this.append(new Element())}
 get innerHTML(){return this.html}
 get lastChild(){return this.children.at(-1)}
 setAttribute(k,v){this[k]=v}
 insertAdjacentHTML(){}
}
let nodes={},tags=()=>nodes.chain.children.flatMap(x=>x.lastChild.children)
const document={getElementById(k){return nodes[k]??=new Element()},createElement(){return new Element()},
 querySelectorAll(k){return k=='.tags button'?tags():nodes.flow.children}}
vm.runInNewContext(code,{document});
let plans=0,sites=0,trials=0,scenarios=0;
for(let [i,p] of ['SDC','NVMe'].entries()){
 nodes.proto.children[i].onclick()
 for(let [j,m] of ['guarded','late_gate','churn'].entries()){
  nodes.mode.children[j].onclick()
  let row=data.find(r=>r.proto===p&&r.profile===m)
  assert(nodes.metrics.html.includes(row.base+' → '+row.calls))
  assert.equal(tags().length,row.base)
  assert.equal(nodes.flow.children.length,row.trials.length)
  plans++;
  for(let e of tags()){e.onclick();assert(nodes.explain.html.includes(e.textContent));sites++}
  for(let e of nodes.flow.children){
   e.onclick();assert(!nodes.trial.html.includes('undefined'));trials++
  }
  for(let k=0;k<3;k++){
   nodes.cases.children[k].onclick();assert(nodes.gap.html.includes(k==1?'成功阻止':'错误绑定'));scenarios++
  }
  for(let e of Object.values(nodes))assert(!e.html.includes('undefined'),e.html)
 }
}
console.log({plans,sites,trials,scenarios})
