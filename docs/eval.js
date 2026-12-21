"use strict";
const root = "https://github.com/minatoaquaMK2/powerflex-csi-lab/blob/main/eval/";
const pages = {
 graph:["NetworkX · 邻接表读取","4 个候选站点要覆盖 2 个客户。原实现读取所有站点的邻接表，候选改为维护未覆盖集合，清空就停止。","平均少读 39.45%，最坏仍读 4 次。计时使用另一组 96 个站点与 96 个客户，稠密图一行即可覆盖，稀疏图每行只覆盖一个客户。"],
 files:["Boltons · 类型探测","六个输入各自可能是二进制、文本或读取异常。元数据在这次构造中稳定，必须保留首个异常。","第一轮懒求值发现混合类型便退出，漏报第六个文件的 I/O 错误。第二轮完整探测一次并复用结果。只适合元数据稳定的输入。"],
 volatile:["Boltons · 按时点探测","三个文件的两轮编码可以独立变化。使用与稳定场景散列完全相同的补丁，核对原有的外部行为。","反例为第一轮全部二进制，第二轮最后一项变成文本。按原行为应抛出混合类型错误，补丁却返回了二进制对象。拒绝后保留原版，不进入计时。"],
 stream:["more-itertools · 消费次数","8 个布尔项，判断恰好 3 项符合条件。返回值、已消费的前缀和迭代器位置都属于结果。","遇到第 4 个真值就停止，否则消费完整个输入。原版平均和最坏成本都已达到下界，自动搜索不生成多余改动。"],
 stream_time:["more-itertools · 改换目标","保持迭代器契约不变。把优化目标换为耗时，由 Codex 提案直接跳到第 n 个匹配项，再检查是否有下一项。","输入消费次数不变。单独计时使用 128 个元素，分别完成整段扫描和提前结束。结果说明，达到一种成本的下界后仍可能降低另一种成本。"]
};
const labels={dense:"稠密图",sparse:"稀疏图",binary:"128 个二进制流",text:"128 个文本流",full:"完整扫描",early:"提前结束"};
const buttons=[...document.querySelectorAll("#pick button")];
function render(k){
  const r=evidence[k], t=r.trials.find(x=>"r"+x.round===r.best);
  const u=t?t.observed:r.baseline, link=root+"results/"+k+"/";
  const [title,desc,comment]=pages[k];
  const stat=(title,v)=>`<div>${title}<strong>${v}</strong></div>`;
  const precision=v=>+v.toFixed(4);
  const verdict=t?"进入评审":r.decision==="saturated"?"次数已最优":"拒绝补丁";
  buttons.forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.id===k)));
  let clock="";
  if(t){
    const rows=Object.entries(t.timing).map(([name,s])=>`<tr><td>${labels[name]}</td><td>${s.before_ns.toLocaleString("en-US")}</td><td>${s.after_ns.toLocaleString("en-US")}</td><td>${s.saving_pct}%</td><td>${s.ci95.join("% 至 ")}%</td></tr>`).join("");
    clock=`<div class="scroll"><table><thead><tr><th>计时负载</th><th>原版 ns</th><th>候选 ns</th><th>耗时降幅</th><th>95% 区间</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  }
  document.getElementById("card").innerHTML=`<div class="case">${title}　/　${verdict}</div><h3>${r.target}</h3><p>${desc}</p><div class="stats">${stat("原版平均",precision(r.baseline.mean))}${stat("平均下界",precision(r.lower.mean))}${stat("选中实现平均",precision(u.mean))}${stat("最坏 原 → 选",r.baseline.worst+" → "+u.worst)}</div><div class="explain ${k==="volatile"?"warn":""}">${comment}</div><p class="note">${r.worlds} 个输入世界 · ${r.proof_nodes} 个 TLC 状态 · 选中实现通过 ${u.holdout} 个留出样本和 ${u.upstream} 个上游目标测试</p>${clock}
  <div class="actions"><a href="${link}report.json">判定与数据 ↗</a><a href="${root}cases/${r.case}.py">可执行契约 ↗</a><a href="${link}tlc.txt">TLC ↗</a>${t?`<a href="${link}review.patch">候选补丁 ↗</a>`:""}${r.trials[0]?.decision==="reject-contract"?`<a href="${link}r1/proposal.patch">被拒补丁 ↗</a>`:""}</div>`;
}
buttons.forEach(b=>b.onclick=()=>render(b.dataset.id));
render("graph");
