// Optional offline layer over the original review template.
const flow=JSON.parse($('data').textContent).trace;
const destinations=new Map(flow.rows.map(r=>[r.id,r]));
const records=new Map(flow.events.map(e=>[e.id,e]));
const palette={green:'#08714a',yellow:'#a56400',red:'#b32235',gray:'#65717d',blue:'#155abd'};
const state=r=>destinations.get(r.id)?.color||'gray';
const label=r=>flow.legend[state(r)];
color=r=>palette[state(r)];
const originalMarks=placeMarks;
const css=el(document.head,'style');
css.textContent=[
  'main{grid-template-columns:86px minmax(0,1fr) clamp(360px,32vw,570px)}',
  'nav,#filters{flex-wrap:wrap} #filters{gap:2px}.area{background:color-mix(in srgb,var(--c) 13%,transparent)}',
  '#panel .entry{display:block;text-align:left;width:100%;padding:10px;margin:7px 0;border:1px solid var(--line);border-left:4px solid var(--c);background:#f7f9fa;overflow-wrap:anywhere;white-space:normal;line-height:1.65}',
  '.entry strong,.entry small{display:block}.entry strong{color:var(--c)}.entry.selected{box-shadow:0 0 0 2px var(--c)}',
  '#panel .entry:hover{background:#e8f0f4}.gap{position:absolute;z-index:2;box-shadow:0 0 0 1px var(--c);background:color-mix(in srgb,var(--c) 23%,transparent);cursor:pointer}',
  'dialog{border:0;max-width:96vw;max-height:94vh;padding:14px;color:var(--ink)}dialog img{display:block;max-width:100%}dialog::backdrop{background:#102632aa}',
  '#filters button{padding:5px 7px;font-weight:600}.stage{padding:10px 13px;background:#eef4f7;border-radius:5px;margin:9px 0;font-size:13px}',
  '@media(max-width:1120px){main{grid-template-columns:0 minmax(0,1fr) 338px} #filters button{padding:4px}}',
  '@media(max-width:780px){main{grid-template-columns:minmax(0,1fr)} #filters button{font-size:11px;padding:2px 4px} nav{padding:5px} #foot{display:none}}'
].join('\n');
document.title='AlexNet · 原文去向审查';
document.querySelector('h1').lastChild.textContent='原文去向 · '+flow.batch;
$('pending').textContent='历史截图';
const modal=el(document.body,'dialog');
$('pending').onclick=()=>{
  modal.replaceChildren();button(modal,'关闭',()=>modal.close(),'link');
  el(modal,'span','　'+flow.batch+' 第 '+page+' 页 · 原始历史截图，按原样展示，可能仅含部分视口。');
  const img=el(modal,'img');img.src=pages[page-1].snapshot;img.alt='历史快照';
  modal.showModal();
};
$('filters').replaceChildren();
for(const [key,text] of Object.entries({all:'全部',...flow.legend})){
  const b=button($('filters'),text,()=>{
    filter=key;if(mode==='raw')mode='marks';
    if(key==='gray')$('nested').checked=true;
    applyFilter();
    if(tab==='detail'&&selected)center(selected);
  },key==='all'?'':'key');
  b.dataset.filter=key;b.style.setProperty('--c',palette[key]||'#123');
}
visible=function(r){
  if(r.parent&&!$('nested').checked)return false;
  const d=destinations.get(r.id);
  return filter==='all'||state(r)===filter||(filter==='blue'&&d?.counts.unknown>0)||(filter==='red'&&d?.counts.excluded>0);
};
placeMarks=function(sheet,p,items,width){
  originalMarks(sheet,p,items,width);
  sheet.querySelectorAll('.mark').forEach(m=>m.classList.remove('doubt'));
  for(const r of items){
    const d=destinations.get(r.id);if(!d)continue;
    for(const zone of d.overlays){
      const c=zone.color;
      if(filter!=='all'&&filter!==c&&filter!==state(r))continue;
      const [x,y,u,v]=zone.box;
      const z=el(sheet,'span','','gap');z.dataset.owner=r.id;
      z.title=r.id+' · '+(c==='blue'?'去向缺证':'有碰撞排除记录');
      z.style.setProperty('--c',palette[c]);
      Object.assign(z.style,{left:x*100/p.width+'%',top:y*100/p.height+'%',width:(u-x)*100/p.width+'%',height:(v-y)*100/p.height+'%'});
      z.onclick=()=>choose(r);
    }
  }
};
function eventCard(parent,e,focusId){
  const issue=e.kind==='issue';
  const c=issue?'red':e.fail?'yellow':e.snapshot?'green':'blue';
  const dest=e.matches.map(x=>x.region);
  const btn=button(parent,'',()=>{
    const rid=dest.includes(focusId)?focusId:dest[0];
    if(!rid)return;
    choose(byId.get(rid),true);
    const card=panel.querySelector('[data-record="'+e.id+'"]');
    if(card){card.classList.add('selected');panel.scrollTop=Math.max(0,card.offsetTop-panel.offsetTop-90)}
  },'entry');
  btn.dataset.record=e.id;btn.style.setProperty('--c',palette[c]);
  el(btn,'strong',e.id+' · '+(issue?e.reason:e.role)+' → '+dest.join(' / '));
  if(issue)el(btn,'span',e.text,'english');
  else el(btn,'span',e.full||e.snapshot||('译文缺证 · '+(e.fail||'无记录')));
  if(issue&&e.overlap)el(btn,'small','交叠宽 × 高　'+e.overlap.map(n=>n.toFixed(4)).join(' × ')+' pt');
  if(issue&&e.same_box?.length)el(btn,'small','障碍框与 '+e.same_box.join('、')+' 等框，身份未记录');
  if(issue&&e.nearby?.length)el(btn,'small','几何近似行　'+e.nearby.map(n=>n.line).join('、')+'，仅作线索');
  if(!issue){
    el(btn,'small',e.calls.map(c=>'请求 #'+c.row+' '+(c.blocked?'测试拦截':(c.status||'未知')+' '+(c.code||c.model||''))).join(' · ')||'无直接请求关联');
  }
  el(btn,'small',e.confidence+' · 点击定位原文');
  const sub=el(parent,'details');el(sub,'summary','查看来源、候选文字及范围');
  el(sub,'p',e.evidence,'minor');el(sub,'p',e.text,'english');
  if(e.snapshot&&e.snapshot!==e.full)el(sub,'p','显示快照　'+e.snapshot);
  el(sub,'p','生产矩形　'+e.box.map(x=>x.toFixed(3)).join(' / '),'minor');
  if(e.obstacle)el(sub,'p','障碍框　'+e.obstacle.map(x=>x.toFixed(3)).join(' / '),'minor');
  for(const m of e.matches)el(sub,'p',m.region+'　'+m.spans.map(s=>'['+s.normalized.join(',')+')').join(' '),'minor');
  if(dest.length>1)links(sub,dest);
}
function intro(){
  el(panel,'p',flow.version+' · '+flow.batch+' 首轮 · 绿色仅表示进入任务。蓝框为缺证，红框为排除。','stage');
}
function traceDetail(r){
  if(!r){el(panel,'p','此页没有该状态的区域。切换页面或选择全部。','note');return}
  intro();
  const d=destinations.get(r.id);
  const head=el(panel,'h2',r.id+' · '+r.type+' · '+label(r),'key');
  head.style.setProperty('--c',color(r));
  if(!d||!r.translate){
    el(panel,'p','按原文基准保护。实际保护判定及显示保真尚未核实。','note');
    if(r.parent)links(panel,[r.parent]);
  }
  const par=groups.get(r.paragraph);
  if(par){
    el(panel,'h3',par.id+' · '+(par.pages.length>1?'跨页段落':'逻辑段落'));
    links(panel,par.regions);
    const full=el(panel,'details');el(full,'summary','完整原文与关联物理区域');
    el(full,'p',par.text,'english');
  }
  if(d&&r.translate){
    el(panel,'p','本区 '+d.main+' 字符　进入 '+d.counts.task+'　排除 '+d.counts.excluded+'　缺证 '+d.counts.unknown,'stage');
    for(const gap of d.gaps){
      const note=el(panel,'p','去向缺证　'+gap.text+'　'+gap.lines.join('、'),'note');
      note.style.color=palette.blue;
    }
    if(d.flags.length)el(panel,'p',d.flags.join(' · '),'note warn');
    for(const e of flow.echoes[par.id]||[])el(panel,'p','译文重合线索　'+e.wording+' · 需复核','note warn');
    el(panel,'h3','对应原文');el(panel,'p',r.reading_text||r.text,'english');
    const stage=el(panel,'details');el(stage,'summary','查看十二个阶段与原始行');
    Object.values(d.stages).forEach((v,i)=>el(stage,'p',(i+1)+'　'+flow.stages[i]+'　'+v,'minor'));
    el(stage,'p',r.lines.join(' / '),'minor');
    el(panel,'h3','历史译文与排除记录');
    for(const id of d.events)eventCard(panel,records.get(id),r.id);
    if(!d.events.length)el(panel,'p','缺少匹配记录。','note');
    const other=par.regions.filter(id=>id!==r.id).flatMap(id=>destinations.get(id)?.events||[]);
    const more=[...new Set(other)].filter(id=>!d.events.includes(id));
    if(more.length){
      el(panel,'h3','同段其他记录');
      for(const id of more)eventCard(panel,records.get(id));
    }
  }
  if(!r.translate)el(panel,'p',r.text,'english');
  if(r.objects?.length){el(panel,'h3','内嵌保护');links(panel,r.objects)}
  if(!r.translate||d?.counts.unknown||d?.counts.excluded)crop(r);
  el(panel,'p',r.reason,'note minor');
  if(questions(r).length)el(panel,'p','涉及已确认口径 '+questions(r).map(q=>q.id).join('、')+'。数学转录仅供定位。','minor');
}
function eventIndex(){
  intro();const find=el(panel,'input');find.type='search';find.placeholder='搜索本页译文、原文或块编号';
  const pool=el(panel,'div');
  function update(){
    pool.replaceChildren();
    for(const e of flow.events){
      if(e.page!==page||!e.matches.some(m=>visible(byId.get(m.region))))continue;
      if(![e.id,e.text,e.full,e.snapshot,...e.matches.map(m=>m.paragraph)].join(' ').toLowerCase().includes(find.value.toLowerCase()))continue;
      eventCard(pool,e);
    }
    if(!pool.childElementCount)el(pool,'p','本页无匹配任务或排除记录。','note');
  }
  find.oninput=update;update();
}
function decisions(){
  el(panel,'h2','已确认口径 · '+review.length+' 项');
  el(panel,'p','仅确认处理规则。整份原文未经人工逐项验收，12 个数学字形仍按原图保护。','note');
  for(const q of review){
    const entry=el(panel,'article');el(entry,'strong',q.id+' · '+q.issue);
    el(entry,'p',q.recommendation,'note');links(entry,q.regions);
  }
}
function summary(){
  el(panel,'h2','原文去向 · 主字符');intro();
  const table=el(panel,'table'), tr=el(table,'tr');
  for(const t of ['页','原文','进入','排除','缺证'])el(tr,'th',t);
  for(const p of [...pages,{page:0}]){
    const rows=flow.rows.filter(x=>!p.page||x.page===p.page);
    const tr=el(table,'tr','',p.page===page?'now':'');
    if(p.page)button(el(tr,'td'),p.page,()=>toPage(p.page),'link');else el(tr,'th','合计');
    for(const k of ['main','task','excluded','unknown'])el(tr,'td',num(rows.reduce((s,x)=>s+(k==='main'?x.main:x.counts[k]),0)));
  }
  el(panel,'p','点击下列条目定位存在疑点、排除或缺证的原文。','note');
  for(const d of flow.rows.filter(r=>r.investigate)){
    const b=button(panel,d.id+' · '+d.paragraph+'　'+(d.gaps.length?'缺证 '+d.gaps.map(v=>v.text).join(' '):d.counts.excluded?'排除 '+d.counts.excluded:d.flags.join(' / ')),()=>choose(byId.get(d.id),true),'jump');
    b.style.color=color(byId.get(d.id));
  }
  el(panel,'p','运行 '+flow.run_id+' · PDF '+sha,'minor');
}
$('tabs').replaceChildren();
for(const [key,name] of Object.entries({detail:'原文去向',index:'译文索引',review:'确认口径',stats:'九页统计'})){
  const b=button($('tabs'),name,()=>showTab(key));b.dataset.tab=key;
}
showTab=function(t){
  tab=t;switchGroup('tabs','tab',tab);panel.replaceChildren();panel.scrollTop=0;
  if(t==='detail')traceDetail(selected);
  if(t==='index')eventIndex();
  if(t==='review')decisions();
  if(t==='stats')summary();
};
$('nested').checked=false;
toPage(1);
