"use strict";
const $ = id => document.getElementById(id);
document.querySelectorAll("[data-file]").forEach(a => {
  a.href = "https://github.com/minatoaquaMK2/powerflex-csi-lab/blob/main/" + a.dataset.file;
});
function choose(id, fn) {
  const buttons = [...$(id).querySelectorAll("button")];
  for (const button of buttons) {
    button.setAttribute("aria-pressed", String(button === buttons[0]));
    button.addEventListener("click", () => {
      buttons.forEach(b => b.setAttribute("aria-pressed", String(b === button)));
      fn(button.dataset.id);
    });
  }
  fn(buttons[0].dataset.id);
}
const facts = {
  "C.resolve": ["定位池","确认目标池，取得建卷需要的池 ID。"],
  "C.commit": ["创建卷","第一次必要写入，产生新的卷。"],
  "C.receipt": ["卷回执","获取新卷详情与回执中的字段。"],
  "C.poolName": ["池名反查","若池名规范且反查可靠，可以沿用前面的名称。反查失败或名称变化可被观察时，需要保留。"],
  "C.install": ["安装 ID","回执必须带安装标识，不由卷详情提供。"],
  "C.check": ["复核池","若建卷期间池名可以改指另一个池，早期读取无法保证末次校验。"],
  "C.tail": ["末次可读","如果契约要求组装回执之后仍能读到卷，就必须在那个时点再读。"],
  "A.guid": ["查主机","按 GUID 匹配主机。完整的有序列表还可以支持早期名称匹配。"],
  "A.byName": ["按名查找","同一列表可在本地再按名称筛选。若第二次读取可能独立失败且须保留该行为，就不能合并。"],
  "A.status": ["映射状态","另一个节点可能在建卷后抢先映射。是否允许本次映射依赖当前状态。"],
  "A.publisher": ["写前确认","如果查卷后允许主机 ID 变化，早期快照就不够。"],
  "A.map": ["建立映射","第二次必要写入，不能通过单纯查卷完成。"],
  "S.discovery": ["发现门户","查找 NVMe 发现所需的目标信息。"],
  "S.exists": ["卷存在性","控制器发布后、准备前，卷可能被删除。"],
  "S.registry": ["系统登记","需要确认系统的登记状态。"],
  "S.connect": ["连接门户","若发现后门户可能轮换，连接前需要重新查询。"]
};
const assumptions = [
  "同一 RPC 内相关状态稳定，早期主机列表完整且有序，首次成功读取已满足可读性要求。",
  "在上一档基础上，建卷回执组装完成后还要读到卷。首次失败可能触发重试。",
  "再允许池绑定、主机 ID 和 NVMe 门户在指定窗口变化，旧快照可能失效。",
  "再保留反查失败和改名时的池名行为。只允许合并早期主机查找。",
  "同一 RPC、同一路径的第几次读取发生故障也要保留外部结果。两个协议的网关请求都无法继续删减。"
];
let selected="A.byName";
function draw(proto) {
  const {base,rows}=lab.bounds[proto];
  const index=$("contract").selectedIndex, row=rows[index];
  const kept=row.sites, upper=kept.length;
  if(!base.includes(selected)) selected="A.publisher";
  $("stats").innerHTML=[["原版请求",base.length],["下界 L",row.floor],["Go 见证 U",upper],["可省请求",base.length-upper]].map(([k,v])=>`<div>`+k+`<strong>`+v+`</strong></div>`).join("");
  $("assumption").textContent=assumptions[index];
  const matrix=$("matrix");
  matrix.replaceChildren();
  for(const [stage,name] of Object.entries({C:"创建卷",A:"控制器发布",S:"节点准备",P:"节点发布"})){
    const sites=base.filter(id=>id.startsWith(stage+"."));
    const lane=document.createElement("div");
    lane.className="lane";
    lane.innerHTML=`<b>${stage}　${name}</b><div class="cells"></div><strong>${sites.filter(id=>kept.includes(id)).length} / ${sites.length}</strong>`;
    const cells=lane.querySelector(".cells");
    for (const id of sites){
      const w=["A.map","C.commit"].includes(id);
      const btn=document.createElement("button");
      btn.className=!kept.includes(id)?"skip":w?"write":"get";
      btn.textContent=facts[id][0];
      btn.title=id;
      btn.setAttribute("aria-label",btn.textContent+(!kept.includes(id)?" 可省":w?" 写入":" 保留读取"));
      btn.dataset.key=id;
      btn.onclick=()=>showSite(id);
      cells.append(btn);
    }
    if(!sites.length) cells.textContent="本路径无网关请求";
    matrix.append(lane);
  }
  function showSite(id) {
    selected=id;
    matrix.querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.key===id)));
    $("detail").innerHTML=`<b>${id} · ${kept.includes(id)?"保留":"省去"}</b> ${facts[id][1]}`;
  }
  showSite(selected);
}
let current;
choose("protocol",p=>{current=p;draw(p)});
$("contract").onchange=()=>draw(current);
const pct=x=>(x>0?"+":"")+x.toFixed(2)+"%";
choose("scenario",id=>{
  const s=lab.speed[id];
  $("bars").innerHTML=[["原版",s.ref],["R3",s.new]].map(([k,v])=>`<div><span>${k}</span><i><em style="width:${100*v/Math.max(s.ref,s.new)}%"></em></i><strong>${v.toFixed(2)}</strong></div>`).join("");
  $("gain").innerHTML=`<strong>${pct(s.gain)}</strong>配对吞吐增益 · ${s.blocks} 对<br>95% 区间　${s.ci.map(pct).join(" 至 ")}`;
  $("analysis").textContent=({sdc256:"256 设备，无额外等待。目录扫描占比较大，优化在端到端吞吐中仍然可见。",delay:"同为 256 设备，给每次网关请求增加 2 ms 等待。区间跨过零，尚不能确认整条链路变快。",sdc1:"单设备原本就没有大量额外链接需要解析。复测区间跨过零。",nvme1:"NVMe 不走 SDC 设备查找路径。区间跨过零，无法确认吞吐改善。"})[id];
});
choose("level",level=>{
  $("times").innerHTML=[1,32,256,1024].map(n=>{
    const {P_us:v,bytes}=lab.timing[n+"-"+level];
    return `<tr><td>${n}</td><td>${v.ref.toFixed(2)}</td><td>${v.new.toFixed(2)}</td><td>${v.gain.toFixed(2)}%</td><td>${bytes.gain.toFixed(2)}%</td></tr>`;
  }).join("");
});
