(()=>{
"use strict";
const $=id=>document.getElementById(id);
const D=JSON.parse($("measured").textContent);
const labels={original:"上游原版",guarded:"稳定，省尾读",late_gate:"稳定，保留尾读",churn:"指定时点可变",pool_fault:"保留池名故障",exact_slots:"逐次故障等价"};
const profiles=Object.keys(labels).slice(1), modes=profiles.slice(0,3);
const facts={
guarded:"相关信息在一次 RPC 内稳定。新建卷的首次详情读取足以确认可读。若末次检查必须保留，请切换到下一档。",
late_gate:"回执组装后必须重新读到卷。失败最多再试 100 次，间隔 3 ms。池、主机与门户在单个 RPC 内稳定。",
churn:"池绑定、最终主机 ID 和门户可在指定时点变化。仍要求池名反查可靠，首次 GUID 与名称匹配可共享一个有效列表。",
pool_fault:"保留池名反查失败或改名时的返回字段。只让早期 GUID 和名称筛选使用同一份列表，映射前仍重新解析主机。",
exact_slots:"要求读故障发生在相同观察位置时，回执、错误码和写入行为都与原版一致。当前规则下只能使用原版。"
};
const site={
 "C.resolve":["解析池名","创建前按名称确定存储池 ID 和保护域。"],
 "C.commit":["创建卷","提交第一次必要写入，请求体包含池 ID、名称、容量与卷类型。"],
 "C.receipt":["读取卷详情","确认实际卷、容量、创建时间与池 ID，形成回执。"],
 "C.poolName":["复用池名","仅当 SDK 解析的池 ID 与新建卷详情吻合，才可复用唯一且可靠的规范名称。遇到反查失败或改名，回执会变化。"],
 "C.install":["读安装 ID","构造 CSI 回执。旧的缓存值可能与网关值不同。"],
 "C.check":["复核池 ID","组装回执后核对池名是否仍对应实际池 ID，防止误把冲突当成成功。"],
 "C.tail":["末次可读性检查","回执组装完成后再读一次。首次失败可继续重试 100 次。"],
 "A.guid":["按 GUID 找主机","拉取完整主机列表，优先匹配转大写后的 GUID。"],
 "A.byName":["合并名称筛选","当 GUID 未匹配时，用同一列表按顺序查找精确名称。首次读取失败或未命中时，仍执行原名称查询。"],
 "A.status":["查询映射状态","确认卷存在并检查现有映射。盲写会破坏已有映射的幂等或冲突语义。"],
 "A.publisher":["重新解析主机","读映射状态后确认主机 ID。提前复用旧 ID，可能向旧主机提交映射。"],
 "A.map":["映射给主机","第二次必要写入。目标主机 ID 和多重映射参数都参与核对。"],
 "S.discovery":["发现目标门户","读取 SDT 列表，作为发现与登录的输入。"],
 "S.exists":["检查卷存在","控制器成功后，节点侧仍可能观察到卷消失。"],
 "S.registry":["检查系统登记","节点连接前，系统登记状态可能已变化。"],
 "S.connect":["更新门户列表","从发现到连接之间门户可能轮换。复用旧地址会改变连接结果。"]
};
const changes={pool:"创建目标池",install:"安装标识",stamp:"卷创建时间",match:"池绑定变化",readable:"尾读耗尽",host:"主机可解析性",finalHost:"最终主机 ID",mapped:"已有卷映射",targets:"发现门户",exists:"卷仍存在",finalTargets:"连接门户",registered:"系统登记"};
const edits={"C.poolName":"复用已确认的池名","C.check":"省去后续池 ID 复核","C.tail":"省去末次可读性检查","A.publisher":"复用早期主机 ID","C.install":"使用缓存中的安装 ID","A.status":"假设卷尚未映射","A.byName":"合并主机列表查询","S.connect":"复用发现时的门户","S.exists":"跳过节点侧卷检查","S.registry":"信任旧的系统登记"};
const explanation={
 "A.publisher":"读取映射状态后，模拟后端更换了主机 ID。复用早期 ID 会把映射发给旧主机。",
 "C.install":"服务缓存保留旧安装 ID。回执应包含当前网关返回的值。",
 "A.byName":"在同一个有序列表里先匹配 GUID，再按名称匹配。保留映射前的最终主机查询。节省来自 NVMe 路径。",
 "S.registry":"系统已注销。复用已探测的系统会误报 Stage 成功。",
 "C.poolName":"SDK 已将解析出的池 ID 写入创建参数。ID 与新建卷详情吻合时复用规范名称，保留后面的池 ID 校验。此项在加入池名故障后被撤销。",
 "C.check":"指定时点后，原池名已指向另一池。省略复核后把 AlreadyExists 错当成成功。",
 "S.connect":"发现与连接之间更换了门户。复用过期列表使应失败的连接继续成功。",
 "C.tail":"当前契约要求回执之后的最终读取。即使在正常路径，直接返回也少了必要的验证。",
 "A.status":"映射前未读卷状态。即使后端会拒绝冲突，盲写尝试本身也违反契约。",
 "S.exists":"卷在控制器发布之后、节点 Stage 之前消失。省略读取后未按期望返回 NotFound。"
};
const esc=v=>String(v).replace(/[&<>"]/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
const int=v=>Number(v).toLocaleString("en-US"), fixed=(v,n=2)=>Number(v).toFixed(n), pct=(a,b)=>fixed(100*(1-b/a),2)+"%";
const badge=(s,c="")=>`<span class="status ${c}">${esc(s)}</span>`;
const factsBox=(name,number,msg="")=>`<div class="fact"><b>${esc(name)}</b><code>${esc(number)}</code>${msg?`<small>${esc(msg)}</small>`:""}</div>`;
const bar=(v,n)=>`<span class="trackbar"><i style="width:${Math.max(0,Math.min(100,v/n*100))}%"></i></span>`;
const grid=(head,rows)=>`<table><thead><tr>${head.map(k=>`<th>${k}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table>`;
const row=(items,cls="")=>`<tr class="${cls}">${items.map(s=>`<td>${s}</td>`).join("")}</tr>`;
const pairs=(n)=>`<b>${n[0]}</b> → <b>${n[1]}</b>`;
const fmtint=x=>`[${x.map(y=>fixed(y,2)+"%").join(", ")}]`;
const buttonState=(sel,d,x)=>document.querySelectorAll(sel).forEach(el=>el.setAttribute("aria-pressed",String(el.dataset[d]===String(x))));
let p="nvme", m="churn", pane="cost", trial=0, mask=65, focus="A.byName", fault="A.byName", delay="5000", rule="named";
const proto=()=>p==="nvme"?"NVMe/TCP":"SDC";
const tag=()=>m==="exact_slots"?"original":m;
const base=()=>D.wire.original[p];
const actual=()=>D.wire[tag()][p];
const floor=()=>modes.includes(m)?D.lower[m][p].lower:D["feedback-bound"][m][p].requests;
const kept=()=>modes.includes(m)?D.lower[m][p].wire:D["feedback-bound"][m][p].sites;
const orig=()=>D.lower.churn[p].baseline;
const best=()=>modes.includes(m)?D.plans[m][p].mask:m==="pool_fault"?D.feedback[p].winner:0;
function download(name,content){
 const a=document.createElement("a");a.download=name;
 const url=URL.createObjectURL(new Blob([content],{type:"text/plain;charset=utf-8"}));
 a.href=url;document.body.appendChild(a);a.click();a.remove();
 setTimeout(()=>URL.revokeObjectURL(url),1500);
}
function diff(raw){
 return '<pre class="asDiff">'+raw.trimEnd().split("\n").map(x=>`<span class="${x.startsWith("@@")?"hunk":x.startsWith("+")?"plus":x.startsWith("-")?"minus":""}">${esc(x)||" "}</span>`).join("")+'</pre>';
}
function cost(){
 const a=base(), b=actual(), w=D.warm[tag()][p], cold=a.calls-b.calls;
 $("hero").innerHTML=`<div><span class="cap">冷启动 · 网关请求</span><div class="big">${a.calls}<span>→</span><em>${b.calls}</em></div>
 <div class="mini">${cold?"减少 "+pct(a.calls,b.calls):"请求数未变"}　下界 ${floor()} 次</div></div>
 <div><span class="cap">同一控制器 · 连续 64 卷</span><div class="big">${w.base_calls}<span>→</span><em>${w.calls}</em></div><div class="mini">共省 ${w.base_calls-w.calls} 次　降幅 ${pct(w.base_calls,w.calls)}</div></div>
 <div><div class="overline">${esc(labels[m])}　/　${proto()}</div><p>${facts[m]}</p></div>`;
 $("choice").innerHTML=`<div class="choice headerrow"><span>条件</span><span class="empty"></span><span>首卷</span><span>后续卷</span></div>`+
 Object.keys(labels).map(k=>{
   let w=D.warm[k==="exact_slots"?"original":k][p], n=w.cold.reduce((a,b)=>a+b,0);
   let el=k==="original"?"div":"button";
   return `<${el} class="choice" ${el==="button"?`data-mode="${k}" aria-pressed="${m===k}"`:""}><span>${labels[k]}<span class="mono">${k}</span></span>${bar(n,a.calls)}<b>${n}</b><b>${w.warm_cost}</b></${el}>`;
 }).join("")+`<p class="small">“后续卷”是第 2 至 64 卷中每个卷的请求数。控制器复用同一池名缓存，新卷分别从未映射状态开始。</p>`;
 const phases=["C","A","S","P"], titles=["创建卷","发布映射","节点准备","节点绑定"];
 const names=orig(), now=kept(), actions=base().steps.flatMap(s=>s.http);
 if(!names.includes(focus))focus=names.find(k=>!now.includes(k))||"C.resolve";
 $("track").innerHTML=phases.map((k,i)=>{
   let parts=names.map((x,j)=>[x,j]).filter(([x])=>x.startsWith(k+"."));
   return `<div class="phase"><strong><b>${k}</b>${titles[i]}</strong><div class="slots">${parts.length?parts.map(([x,j])=>{
    let cls=now.includes(x)?actions[j].method==="GET"?"keep":"write":"skip";
    return `<button class="${cls}" data-site="${x}" aria-label="${x} ${site[x][0]}" aria-pressed="${x===focus}">${j+1}</button>`;
   }).join(""):'<span class="small">无网关请求</span>'}</div><span class="score">${a.vector[i]} → ${b.vector[i]}</span></div>`;
 }).join("");
 const pos=names.indexOf(focus),q=actions[pos],preserved=now.includes(focus);
 $("siteDetail").innerHTML=`<div class="row"><strong>${pos+1} · ${site[focus][0]}</strong>${badge(preserved?"保留":"省去",preserved?"":"success")}</div>
 <p><code>${focus} · ${q.method} · ${int(q.bytes)} B</code></p><p>${site[focus][1]}</p><code>${esc(q.path)}</code>`;
 let witnesses=D.lower[modes.includes(m)?m:"churn"][p].witnesses.map(z=>[changes[z.change],z.reads.join(" / "),"决策时点 "+z.deadline]);
 if(!modes.includes(m))witnesses.push(["规范池名或反查失败","C.poolName","回执组装"]);
 if(m==="exact_slots"&&p==="nvme")witnesses.push(["第二次列表独立故障","A.byName","早期名称筛选"]);
 const ordinal=D.ordinal;
 $("bound").innerHTML=`<p>在这组约束下，至少需要 <strong>${floor()-2} 次 GET + 2 次 POST = ${floor()} 次请求</strong>。实际补丁保留的读取满足每一组区分条件。下方每项列出必须及时获得的信息和对应的观测点。</p>
 <div class="details">${witnesses.map(x=>factsBox(...x)).join("")}</div>
 <p class="small">用原版 gRPC 故障轨迹单独推导，单次 503 可推出至少 ${ordinal.one_503[p].lower} 次。再允许连续 101 次失败，可推出 ${ordinal.including_exhaustion[p].lower} 次。后者要求按同一方法内同一路径的请求序号区分故障。</p>`;
}

let step=0;
function deepTrials(){
 const {result:r,trials:ts}=D.deep[m],t=ts[step],v=t.verdict,g=v.grpc;
 $("deepTitle").innerHTML=`<h2>${labels[m]}，10 轮保留 ${r.retained} 项</h2>
 <p>${facts[m]} 从 SDC 11 次、NVMe 16 次起步，本轮最终为 <strong>${r.cost.sdc} / ${r.cost.nvme} 次</strong>。切换上方条件，查看同一改动在不同假设下如何判定。</p>
 <p class="small">按响应字节从大到小尝试。数字表示每一步结束后保留的 SDC / NVMe 请求数。失败时撤回该步，下一步从上次通过的代码开始。</p>`;
 $("deepList").innerHTML=ts.map((x,i)=>`<button class="trial" data-step="${i}" aria-pressed="${i===step}"><small>${String(i+1).padStart(2,"0")}</small><code>${x.edit}</code><b>${x.cost.sdc} / ${x.cost.nvme} 次</b>${badge(x.kept?"保留":"撤回",x.kept?"success":"danger")}</button>`).join("");
 const why=t.kept?`<p class="good">当前条件下通过，保留这次改动。TLC 检查了 ${int(v.tlc.distinct)} 条不同投影。</p>`:
 v.failures?`<div class="warning"><b>${esc(v.violation[0])} · ${esc(v.schedule.id)}</b><br><code>${esc(v.violation[1])}</code><br>期望 <code>${esc(JSON.stringify(v.violation[2]))}</code>　实际 <code>${esc(JSON.stringify(v.violation[3]))}</code></div>`:
 `<div class="warning">DST 通过。按用途注入失败时，原版返回 NotFound，候选继续映射。按网关序号也有 ${g.ordered.differences.length} 条差异。严格条件要求全部一致。</div>`;
 $("deepDetail").innerHTML=`<div class="overline">第 ${step+1} 轮 · ${t.edit}</div><h3>${edits[t.edit]}</h3>
 <div class="details">${factsBox("原版两协议响应量",int(t.weight_bytes)+" B") + factsBox("DST 失败",int(v.failures)+" / "+int(v.tested))}</div>
 ${why}${g?`<p class="small">按用途 ${g.tested} 条，豁免 ${g.waived.length} 条差异，拒绝 ${g.rejected.length} 条。按序号 ${g.ordered.tested} 条，差异 ${g.ordered.differences.length} 条${g.ordered.required?"，要求严格一致。":"，仅作额外诊断。"}</p>`:"<p>本轮没有进入性能打分。</p>"}
 <details><summary>验收输出${t.kept?"":"与失败轨迹"}</summary><pre>${esc(JSON.stringify({verdict:v,replay:t.replay},null,2))}</pre></details>
 <details><summary>查看本轮 Go 差异</summary><p class="small">包含实验用错误版本，请勿部署。</p>${diff(t.patch)}</details>`;
 $("deepAll").innerHTML=grid(["条件","保留改动","DST 次数","gRPC 执行","SDC / NVMe","上游"],profiles.map(k=>{
  const z=D.deep[k].result;
  return row([labels[k],z.retained,int(z.tested),z.grpc+z.ordered,z.cost.sdc+" / "+z.cost.nvme,z.upstream.pass?"通过":"失败"],k===m?"marked":"");
 }));
}
function proposals(){
 deepTrials();
 $("trials").innerHTML=D.online.map((x,i)=>`<button class="trial" data-trial="${i}" aria-pressed="${i===trial}"><small>${String(i+1).padStart(2,"0")}</small>
 <code>${x.edit}</code><b>${x.cost.sdc} / ${x.cost.nvme} 次</b>${badge(x.kept?"保留":"拒绝",x.kept?"success":"danger")}</button>`).join("");
 const t=D.online[trial];
 let counter=t.kept?`<p class="good">本轮全部通过。实测 SDC / NVMe 分别为 ${t.totals.sdc} / ${t.totals.nvme} 次请求。</p>`:
 `<div class="warning"><strong>${esc(t.violation[0])} · ${esc(t.schedule.id)}</strong><br><code>${esc(t.violation[1])}</code>
 <br>期望 <code>${esc(JSON.stringify(t.violation[2]))}</code>　实际 <code>${esc(JSON.stringify(t.violation[3]))}</code></div>
 <p class="small">正确性检查拒绝该版本，未拿它做本轮性能打分。左侧数字为本轮结束时保留的 SDC / NVMe 成本。</p>
 <details><summary>展开失败轨迹和重放命令</summary><pre>python3 lab.py replay --work "$WORK" --trial ${trial+1}\n\n${esc(JSON.stringify(t.replay,null,2))}</pre></details>`;
 $("trialDetail").innerHTML=`<div class="overline">第 ${trial+1} 轮 · ${t.edit}</div><h3>${edits[t.edit]}</h3><p>${explanation[t.edit]}</p>
 <div class="details">${factsBox("原版两协议响应量",int(t.weight_bytes)+" B") + factsBox("失败用例",int(t.failures)+" / "+int(t.tested))}</div>
 ${counter}<details><summary>展开本轮静态 Go 补丁</summary><p class="small">实验提案中包含故意错误的版本，请勿部署。</p>${diff(t.patch)}</details>`;
 $("ablations").innerHTML=grid(["单独改动","上游行为场景","其他服务测试","指定时点验收","首个差异"],D.keys.map(k=>{
    let a=D.upstream[k],unit=a.unit===1?"中止于空指针":a.unit+" 通过";
    return row([`<code>${k}</code>`,a.features+" / 842",unit,a.first?badge("拒绝","danger"):badge("通过","success"),a.first?`<code>${esc(a.first)}</code>`:"—"]);
 }));
}
const reason={normal:"缺少回执组装后的读取",install2:"安装标识发生变化",other:"已有他机映射",self:"重复映射本机",gone:"卷已消失",noHost:"主机不存在",repool:"池名改指其他池",rehost:"发布前主机 ID 改变",deleted:"节点阶段卷消失",unregistered:"系统注销",rotate:"门户轮换",exhaust:"末次读取耗尽",publisherErr:"最终主机解析失败",checkErr:"池复核失败"};
function matrix(){
 const records=D.matrix[p], selected=records[mask];
 const index=2+(modes.includes(m)?modes.indexOf(m):2);
 const failure=modes.includes(m)?selected[index]:(selected[index]||((mask&1)?"outside-reverseErr":(m==="exact_slots" && (mask&64))?"A.byName":""));
 const n=best(),cost=records[n][0];
 $("matrixHead").textContent=proto()+" · "+int(records.length)+" 种组合";
 $("matrixHelp").textContent="勾选一项代表尝试复用或跳过相应读取。正常请求数和首个失败来自 Go 实测。收紧条件时，追加已验证的池名和主机列表反例。";
 $("bits").innerHTML=D.keys.slice(0,p==="nvme"?10:6).map((k,i)=>
   `<label class="bit"><input type="checkbox" data-index="${i}" ${(mask&(1<<i))?"checked":""}><span>${edits[k]}</span><code>${k}</code></label>`
 ).join("");
 let msg=failure?siteMsg(failure):"在这个有限验收集里没有触发拒绝。";
 function siteMsg(k){return reason[k]||({"outside-reverseErr":"池名反查出错时，候选回执与原版不同。","A.byName":"原版能看见第二次主机列表请求失败，候选仍执行映射。"}[k]||k)}
 let winning=!failure&&selected[0]===cost;
 $("outcome").innerHTML=`<div class="row"><code>mask ${mask}</code>${failure?badge("拒绝","danger"):badge(winning?"通过，达到下界":"通过，仍可优化","success")}</div>
 <div class="num">${selected[0]} <span class="small">次请求</span></div>
 <p>四阶段 <code>${esc(selected[1])}</code>　当前下界 ${cost} 次</p>
 <div class="${failure?"warning":"explain"}">${failure?`首个失败 <code>${esc(failure)}</code><br>`:""}${esc(msg)}</div>
 <p class="small">${selected[0]<cost?"低于下界的执行没有完成全部正确性义务。":"目标以冷启动正常路径为准。"}组合测试有意包含会产生错误写入的改动，仅在隔离环境执行。</p>`;
 let plan=D.plans[modes.includes(m)?m:"churn"][p];
 $("cegis").innerHTML=`<p class="small">${modes.includes(m)?labels[m]:"先看指定时点变化模型"}中，${plan.passing} 个组合通过。${plan.cheaper_rejected} 个低于 ${plan.cost} 次的组合全部被反例排除。</p>`+
 plan.rounds.map((v,i)=>`<button class="searchRow" data-mask="${v.mask}" aria-pressed="${v.mask===mask}"><strong>第 ${i+1} 轮</strong>
 <span class="mono">mask ${v.mask}　${v.requests} 次</span><span>${v.case?`<code>${esc(v.case)}</code>　排除 ${v.removed} 个`:badge("通过","success")}</span></button>`).join("")+
 (modes.includes(m)?"":`<p>加入池名反例后剩余 ${D.feedback[p].survivors.length} 个组合。若再保留逐次读取故障，只有 mask 0 通过。</p>`);
}
function faults(){
 const ordered=rule==="ordered", calls=ordered?D.orderedCalls:D.calls;
 const diffMap=ordered?D.ordinalDiff[tag()][p]:D.rpc[tag()][p].differences;
 const rules=D.rules.filter(q=>q.P===p);
 const all=calls.original[p],choices=ordered?rules.map(q=>q.Name):["normal",...orig(),"tail101","C.commit-ack","A.map-ack","replay-all"];
 buttonState("[data-rule]","rule",rule);
 if(!choices.includes(fault))fault="C.poolName";
 const desc={normal:"无故障，冷启动",tail101:"尾读连续失败 101 次","C.commit-ack":"建卷写入后返回 503","A.map-ack":"映射写入后返回 503","replay-all":"四个成功 RPC 分别重放一次"};
 if(ordered)for(const q of rules){
   if(q.Action==="once")desc[q.Name]=q.Stage+" · "+q.Path.split("/").pop().split("::")[0]+" · 第 "+q.Ordinal+" 次 503";
   if(q.Name==="empty2")desc[q.Name]="主机列表第 2 次为空";
   if(q.Name==="withdraw2")desc[q.Name]="主机列表从第 2 次起为空";
 }
 $("faultChoice").innerHTML=choices.map(k=>`<option value="${k}" ${fault===k?"selected":""}>${esc(desc[k]||k+" · 单次 503")}</option>`).join("");
 const a=all[fault],b=calls[tag()][p][fault],detail=diffMap[fault];
 let note="在对应调用点返回一次 HTTP 503。用各版本的正常轨迹定位语义相同的请求，已删掉的调用点不会收到这次故障。";
 if(fault==="normal")note="真实 CSI 客户端走本地 TCP 连接，两个版本都使用原有 Dell 请求处理函数。";
 if(fault==="tail101")note="先读到卷详情，再让回执组装后的尾读连续失败。最多再试 100 次。对外返回错误时，gRPC 客户端不会收到 Go 方法同时返回的回执。";
 if(fault.endsWith("-ack"))note="让 Dell Mock 先处理写入，再把返回值替换成 503。客户端重试同一请求，核对持久化效果。";
 if(fault==="replay-all")note="每个 RPC 首次成功后都再次发起相同请求，保留已创建的卷、映射与模拟设备状态。";
 if(ordered&&fault!=="normal"){
   const q=rules.find(z=>z.Name===fault);
   let effect=q.Action==="once"?"返回一次 HTTP 503":q.Action==="exhaust"?"从本次起连续返回 503":q.Action==="empty"?"仅这一次返回 HTTP 200 和空列表":"从本次起一直返回 HTTP 200 和空列表";
   note=`两版使用完全相同的网关规则。在阶段 ${q.Stage} 对路径 ${q.Path} 的第 ${q.Ordinal} 次 GET，${effect}。若没有发到该序号，注入次数为 0。`;
   if(q.Path.endsWith("/Sdc")&&p==="nvme")note+=" 原版第 2 次是按名称查找，第 3 次是映射前重查。合并版本中，第 2 次可能已经是映射前重查。";
 }
 $("faultNote").textContent=note;
 const render=(r,name)=>`<article class="flow"><div class="row"><h3>${name}</h3>${badge("注入 "+r.injected+" 次")}</div>
 <div class="miniSteps">${r.sequence.map(([k,status,n])=>`<span class="${status==="OK"?"":"fail"}">${k} · ${status} · ${n} 次</span>`).join("<b>→</b>")}</div>
 <div class="row"><span>网关请求</span><b>${r.sdk} 次</b></div><div class="row"><span>映射 / 绑定数</span><b>${r.maps} / ${r.binds}</b></div>
 <div class="row"><span>回执池名</span><code>${esc(r.pool===null?"无回执":r.pool||"空字符串")}</code></div><div class="row"><span>安装 ID</span><code>${esc(r.install===null?"无回执":r.install||"空字符串")}</code></div></article>`;
 $("compare").innerHTML=`<div class="pair">${render(a,"上游原版")+render(b,labels[m])}</div>
 <div class="${detail?"warning":"explain"}">${detail?`<strong>严格比较发现差异</strong>　<code>${esc(detail.first[0])}</code><br>原版 <code>${esc(JSON.stringify(detail.first[1]))}</code> → 候选 <code>${esc(JSON.stringify(detail.first[2]))}</code>`:"此次对外回执、方法状态、写入与本地效果一致。请求次数可以不同。"}</div>`;
 const issues=choices.filter(k=>diffMap[k]);
 $("faultTotals").innerHTML=`<p>${proto()} 按${ordered?"网关序号":"查询用途"}测试了 ${Object.keys(all).length} 条场景。${issues.length?"有 "+issues.length+" 条在严格比较下出现差异，可逐一回放。":"当前版本全部与原版一致。"}</p>
 <div class="row presets">${issues.map(k=>`<button data-fault="${k}" class="outline">${esc(ordered?desc[k]:k)}</button>`).join("")}</div>`;
 const z=D.contention[tag()];
 $("actors").innerHTML=`<p>每个版本都跑了 ${z.total} 种双控制器交错，并重复一遍核对轨迹。加入后端原子冲突检查后，${z.strong} 种调度中有 <strong>${z.strong_extra} 种</strong>重复提交写入。</p>
 <p>把模拟后端换成允许覆盖的实现后，${z.weak} 种调度中有 <strong>${z.weak_extra} 种</strong>发生二次写入，其中 ${z.distinct_double_ok} 种让不同节点同时收到首次成功。此实验用于检查判定器对错误行为是否敏感。</p>`;
 $("checks").innerHTML=`<div class="metrics"><div><b>73,693 对</b><p>原版与静态补丁逐对比较，另与独立 Python 规格及搜索构建核对。含 70,000 对留出随机输入。</p></div>
 <div><b>${int(D.summary.steps)} 步</b><p>提取方法前后状态和效果，按 TLC 实际可见的字段去重，得到 ${int(D.summary.snapshots)} 条记录。</p></div>
 <div><b>9 / 9</b><p>8 个错误 Go 改动和 1 个原版旧设备轨迹都触发了预期的不变量。有效配置的投影通过。</p></div></div>
 <p>另用 TLA+ 探索抽象协议，主配置共 406 个不同状态。Go 轨迹检验只能说明已执行的历史满足抽取的条件。原版和四份静态补丁也运行了 Go 竞态检测，已测调度中未报告数据竞争。</p>`;
}

function speed(){
 buttonState("[data-delay]","delay",delay);
 $("stream").hidden=!D.stream;
 if(D.stream){
   const measured=D.stream.measurements[p];
   const metrics=Object.entries(measured).flatMap(([us,runs])=>["original","churn","pool_fault"].map(k=>{
     let y=runs[k];
     return row([fixed(Number(us)/1000,0)+" ms",labels[k],fixed(y.median_batch_s,3)+" s",fixed(y.median_vol_per_s),fixed(y.p95_ms)+" ms",k==="original"?"—":fixed(y.paired_rate_gain_pct)+"%",k==="original"?"—":fmtint(y.interval)],k===tag()?"marked":"");
   }));
   $("stream").innerHTML=`<div class="overline">真实 CSI gRPC · 同一控制器 · ${proto()}</div><h2>连续上线 64 个卷，实际每秒能完成多少？</h2>
    <p>在一条连接上串行执行 64 条四阶段链路。对比原版、复用池名并合并主机查询、仅合并主机查询。逐卷核对 CSI 回执、HTTP、映射和模拟绑定。</p>
    <div class="scroll">${grid(["附加等待","版本","每批中位数","卷 / 秒","单卷 p95","速率提升","95% 区间"],metrics)}</div>
    <p class="explain">${p==="nvme"?"只合并主机查询就能省下 64 次。再复用池名只多省 1 次。无附加等待的 24 个区组中，两份补丁各快 12 次，未显示额外的稳定收益。":"原版本来就能用 GUID 命中主机。两份补丁相对原版的完成速率区间均跨过零。"}</p>
    <p class="small">无附加等待时每协议 24 个区组。NVMe 另测 5 ms，仅 6 个区组，区间为探索性结果。速率按每批总时间计算，提升率取配对比值的中位数。此处是串行完成速率，未测饱和并发吞吐。</p>`;
 }
 const max=D.latency.original[p][delay].median_ms;
 const current=tag();
 const data=["original","guarded","late_gate","churn","pool_fault"].map(k=>{
  let y=D.latency[k][p][delay];
  return row([labels[k],bar(y.median_ms,max),fixed(y.median_ms)+" ms",fixed(y.p95_ms)+" ms",
     k==="original"?"—":fixed(y.paired_reduction_pct)+"%",k==="original"?"—":fmtint(y.interval)],current===k?"marked":"");
 });
 const z=D.latency[current][p][delay],a=D.latency.original[p][delay];
 $("latency").innerHTML=`<div class="scroll">${grid(["版本","p50","p50 耗时","p95 耗时","配对降幅","95% 区间"],data)}</div>
 <div class="explain">${proto()} · ${labels[m]}，p50 从 ${fixed(a.median_ms)} ms 到 ${fixed(z.median_ms)} ms。${current==="original"?"严格条件下沿用原版。":z.interval[0]<=0?"配对区间包含 0，未显示稳定收益。":"配对区间下限高于 0。"}<p>不含外部 CSI gRPC、Kubernetes 调度或真实设备时间，不能外推到生产吞吐。</p></div>`;
 const repeat=D.summary.repeat,ref=repeat.original[p][delay],next=repeat[current][p][delay];
 $("latency").insertAdjacentHTML("beforeend",`<p><strong>独立复跑</strong>　第二轮 ${proto()} 原版 p50 为 ${fixed(ref.median_ms)} ms。${current==="original"?"本条件保留原版。":`${labels[m]}为 ${fixed(next.median_ms)} ms，配对降幅 ${fixed(next.paired_reduction_pct)}%，95% 区间 ${fmtint(next.interval)}。`}</p>`);
 $("scale").innerHTML=grid(["主机记录","发布阶段 p50","配对降幅","95% 区间","少传字节","分配量 MB / 发布"],[11,128,1024].map(n=>{
  let y=D.scale[n],a=y.original,b=y.pool_fault;
  return row([int(n),fixed(a.median_ms)+" → "+fixed(b.median_ms)+" ms",fixed(y.paired_reduction_pct)+"%",fmtint(y.interval),int(a.list_bytes),fixed(a.alloc_per_publish/1e6)+" → "+fixed(b.alloc_per_publish/1e6)]);
 }));
 const alt=D["direct/scale"]["1024"];
 $("direct").innerHTML=`<div class="row"><h2>再试一次，保留全部 GET，替换反射查找</h2>${badge("未达到预设门槛","danger")}</div>
 <p>在驱动中改成直接比较主机字段，保留原本每一次读取。5,425 条确定性输入、37 条 gRPC 场景、上游服务套件和 TLC 轨迹检验都通过。每次上线仍需 SDC 11 次、NVMe 16 次请求。</p>
 <p>独立运行 40 个平衡交叉区组，每格 320 条样本。1,024 条记录时，发布阶段 p50 从 ${fixed(alt.original.median_ms)} ms 到 ${fixed(alt.direct.median_ms)} ms，配对降幅 <strong>${fixed(alt.paired_reduction_pct)}%</strong>，95% 区间 ${fmtint(alt.interval)}。未达到 5% 门槛，放弃该改动。</p>
 <details><summary>查看淘汰的补丁</summary>${diff(D.patch.direct)}</details>`;
}
function code(){
 let info=modes.includes(m)?D.plans[m]:m==="pool_fault"?D.feedback:null;
 $("patch").innerHTML=`<div class="row"><h2>${labels[m]} · ${esc(m)}</h2>${info?'<button data-download="patch" class="solid">下载当前补丁</button>':badge("保留上游原版")}</div>
 <p>${facts[m]} 补丁同时覆盖两种协议，使用前需复核部署环境是否满足全部假设。所有文件基于同一提交，选用一份即可。</p><div class="explain"><b>审查建议</b>　连续 64 卷时，复用池名只多省一次请求。接受早期两种筛选共享一份列表时，优先评审仅合并主机查询的版本。要求逐次故障等价时保留原版。<p><button class="outline" data-pick="1">查看 pool_fault.patch</button></p></div>`+
 (info?`<div class="sourceLinks">${info.edits.map(k=>badge(k)).join("")}</div><p class="small mono">SHA-256　${info.sha256}</p>${diff(D.patch[m])}`:`<p>严格条件下，4 份读取删减补丁都存在可重现的差异。保留全部请求的直接比较补丁未达到性能门槛，详见性能实测。</p>`);
 $("commands").textContent=[
   "python3 lab.py audit",
   "python3 lab.py extract --work ./../pf-source",
   'export WORK="../pf-scratch"',
   'export TLA_JAR="/path/to/tla2tools.jar"',
   'python3 lab.py prepare --work "$WORK"',
   `python3 lab.py climb --work "$WORK" --mode ${m} --upstream`,
   'python3 lab.py replay --work "$WORK" --trial 1  # 故意触发反例，返回 1',
   info?`python3 lab.py gate --work "$WORK" --patch patches/${m}.patch --mode ${m} --deep --upstream`:'python3 lab.py gate --work "$WORK" --patch patches/pool_fault.patch --mode exact_slots --deep  # 预期拒绝',
   'python3 lab.py experiment --work ../pf-all --race',
   'python3 lab.py ordered --work ../pf-ordered',
   'python3 lab.py stream --work ../pf-stream',
   'python3 lab.py scale --work ../pf-scale',
   'python3 lab.py direct --work ../pf-direct'
 ].join("\n");
 $("sources").innerHTML=[["c","CreateVolume",810],["c","ControllerPublishVolume",1723],["s","主机识别",3400],["p","NVMe 映射",49],["a","SDK 建卷",138],["h","SDK 列表与查找",46],["g","节点准备"],["x","CSI 规范"]].map(([k,title,line])=>
   `<a href="${esc(D.source[k].url)}${line?"#L"+line:""}" target="_blank" rel="noopener">${title} ↗</a>`).join("");
}
function render(){
 ["cost","agent","matrix","fault","speed","code"].forEach(k=>$(k).hidden=k!==pane);
 $("protocols").hidden=pane==="agent";
 $("mode").value=m;
 $("scope").textContent=pane==="agent"?"SDC / NVMe 同时验收":(pane==="matrix"?"实测组合  "+int(D.matrix[p].length)+"  /  ":"")+"C → A → S → P";
 buttonState("[data-pane]","pane",pane);
 buttonState("[data-p]","p",p);
 ({cost,agent:proposals,matrix,fault:faults,speed,code})[pane]();
}
function setMode(next){
 m=next;mask=best();focus=orig().find(k=>!kept().includes(k)&&k.startsWith("A."))||orig().find(k=>!kept().includes(k))||"C.tail";
 render();
}
function jump(k){
 pane=k;render();
 if($("nav").getBoundingClientRect().top<0)$("nav").scrollIntoView({block:"start"});
}
document.addEventListener("click",event=>{
 const b=event.target.closest("button");if(!b)return;const z=b.dataset;
 if(z.pane)jump(z.pane);
 if(z.go)jump(z.go);
 if(z.p){p=z.p;setMode(m)}
 if(z.mode)setMode(z.mode);
 if(z.pick){m="pool_fault";mask=best();jump("code")}
 if(z.site){focus=z.site;cost();document.querySelector('[data-site="'+focus+'"]').focus({preventScroll:true})}
 if(z.trial!==undefined){trial=Number(z.trial);proposals();document.querySelector('[data-trial="'+trial+'"]').focus({preventScroll:true})}
 if(z.delay){delay=z.delay;speed()}
 if(z.step!==undefined){step=Number(z.step);deepTrials();document.querySelector('[data-step="'+step+'"]').focus({preventScroll:true})}
 if(z.rule){rule=z.rule;faults()}
 if(z.preset!==undefined){mask=z.preset==="all"?D.matrix[p].length-1:z.preset==="best"?best():0;matrix()}
 if(z.mask!==undefined){mask=Number(z.mask);matrix();$("outcome").scrollIntoView({block:"nearest"})}
 if(z.fault){fault=z.fault;faults();$("compare").scrollIntoView({block:"nearest"})}
 if(z.download==="patch")download(m+".patch",D.patch[m]);
});
$("mode").addEventListener("change",e=>setMode(e.target.value));
$("bits").addEventListener("change",e=>{
 const index=e.target.dataset.index;
 if(index!==undefined){mask^=1<<Number(index);matrix();document.querySelector('[data-index="'+index+'"]').focus({preventScroll:true})}
});
$("faultChoice").addEventListener("change",e=>{fault=e.target.value;faults()});
render();
})();
