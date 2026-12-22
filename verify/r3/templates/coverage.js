// Adds a comparison dialog. The inherited tabs and source images belong to the immutable reference.
(()=>{
 const db=JSON.parse($('coverage-data').textContent);
 const dialog=el(document.body,'dialog');dialog.id='coverage';
 if($('probe').open)$('probe').close();
 const style=el(document.head,'style');
 style.textContent=[
 '#coverage{width:95vw;max-width:1550px;height:93vh;padding:0;color:#162e43;background:#f2f5f7;border-radius:10px;line-height:1.6}',
 '#coverage[open]{display:flex;flex-direction:column}#coverage .strip{display:flex;gap:7px;align-items:center;flex-wrap:wrap;background:white;padding:10px 15px;border-bottom:1px solid #d7e1e6}',
 '#coverage button,#coverage select{font:inherit;background:white;color:#234660;border:1px solid #cad7de;border-radius:5px;padding:4px 9px;height:auto;white-space:normal}',
 '#coverage button:hover,#coverage .chosen,#openCompare{background:#096f69;color:white}#coverage .grid{display:grid;grid-template-columns:240px minmax(0,1fr);height:0;flex:1}',
 '#coverage .cases,#coverage .pane{padding:12px;overflow:auto}#coverage .cases button{display:block;text-align:left;margin-bottom:6px;width:100%;padding:9px}',
 '#coverage small{display:block;color:#537083;font-size:12px;overflow-wrap:anywhere}#coverage .chosen small{color:#daf9f5}',
 '#coverage h2{font-size:19px;margin:2px 0 7px}#coverage .card{background:white;border:1px solid #dae4ea;padding:13px 17px;border-radius:7px;margin-bottom:10px;overflow-wrap:anywhere}',
 '#coverage .rowset{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:8px}#coverage .big{font-size:23px;font-weight:650}#coverage .ok{color:#00766a}#coverage .bad{color:#ad3644}',
 '#coverage summary{cursor:pointer;font-weight:600}#coverage table{display:table;margin:6px 0;font-size:13px}#coverage td,#coverage th{text-align:left;padding:5px 9px;border-bottom:1px solid #dce3e8}#coverage pre{font-size:13px;white-space:pre-wrap;overflow-wrap:anywhere;max-height:240px;overflow:auto}',
 '#coverage .issue{border-left:4px solid #c78a26}#coverage .gain{border-left:4px solid #08796c}#coverage .negative{border-left:4px solid #ac3943}',
 '@media(max-width:850px){#coverage .grid{grid-template-columns:168px minmax(0,1fr)}#coverage .card{overflow:auto}}'
 ].join('\n');
 const bar=el(dialog,'div','','strip');
 el(bar,'strong','T1.4B　回归对比');
 const grid=el(dialog,'div','','grid'),cases=el(grid,'div','','cases'),pane=el(grid,'div','','pane');
 const names={A:'换编号，内容不变',B:'恢复题注尾行',C:'恢复绕排正文',D:'恢复伴随其他遗漏',E:'新增公式擦除风险',F:'任务减少，跨段合并',G:'相交减少，擦到邻文',H:'模拟全返回，内容缺失',live:'当前工作树离线重放'};
 const refs=db.base, formats={};
 let active=db.reports[0], currentPage=0, view='compare';
 const card=(parent,title,cls='')=>{
   const c=el(parent,'div','','card '+cls);if(title)el(c,'strong',title);return c;
 };
 function table(p,rows){
   const t=el(p,'table');
   for(const [i,row] of rows.entries()){
     const tr=el(t,'tr');for(const val of row)el(tr,i?'td':'th',val??'未验证');
   }
 }
 function jump(k){
   const r=byId.get(k);
   if(!r)return;
   dialog.close();filter='all';mode='marks';toPage(r.page);choose(r,true);
 }
 function selectRegion(c,k){
   if(byId.has(k))button(c,'定位 '+k,()=>jump(k),'locate');
 }
 function showIssue(item,where=pane){
   const k=Object.keys(item.ranges);
   const chosen=currentPage?k.filter(id=>byId.get(id)?.page===currentPage):k;
   if(currentPage&&!chosen.length&&item.page!==currentPage)return;
   const pos=item.kind==='恢复任务正文',neg=['新增遗漏','擦除风险','保护侵入风险','新增跨段合并','返回内容缺失'].includes(item.kind);
   const c=card(where,item.kind+'　'+item.paragraphs.join(' / ')+'　'+item.count+' 字符',pos?'gain':neg?'negative':'issue');
   if(item.edge)el(c,'small',item.edge.fromId+' → '+item.edge.toId);
   if(item.target)el(c,'small','受影响邻居 '+item.target);
   if(item.protectedId)selectRegion(c,item.protectedId);
   for(const id of chosen){
     const r=byId.get(id);if(!r)continue;
     el(c,'small','第 '+r.page+' 页　'+id+'　规范化偏移 '+JSON.stringify(item.ranges[id]));
     el(c,'pre',item.ranges[id].map(([a,b])=>Array.from(r.text).slice(a,b).join('')).join(' '));
     selectRegion(c,id);
   }
   const involved=o=>o.paragraphs.some(x=>item.paragraphs.includes(x));
   const before=refs.filter(involved),after=active.tasks.filter(involved);
   const d=el(c,'details');el(d,'summary','基线与候选任务 · 原文 / 译文证据');
   for(const [title,arr] of [['基线',before],['候选',after]]){
     el(d,'strong',title+'　'+arr.map(x=>x.id).join(' · '));
     for(const o of arr){
       const out=title==='基线'?db.live[o.id]:active.results?.[o.id]?.text;
       el(d,'pre',o.text+'\n'+(out?(title==='基线'?'历史首轮　':'模拟输出　')+out:'未取得译文证据'));
     }
   }
 }
 function report(){
   const c=card(pane);
   el(c,'h2',(active.mock?'模拟 '+active.code+'　':'本次离线运行　')+names[active.code]+' · '+active.status);
   el(c,'small','基线 '+active.baseline+'　→　'+active.candidate);
   el(c,'small','正文按独立原文范围去重。历史译文只供对照，安全可读和默认直读均未验证。');
   const strip=el(pane,'div','','rowset');
   for(const [name,value,cls] of [['任务正文',active.before+' → '+active.after,''],['新增恢复','+'+size(active.recovered),'ok'],['新增遗漏','−'+size(active.lost),'bad'],['剩余缺口',size(active.remaining),''],['相交边',active.edgesBefore+' → '+active.edgesAfter,''],['接纳块',active.tasksBefore+' → '+active.tasksAfter,'']]){
      el(card(strip,name),'div',value,'big '+cls);
   }
   if(view==='compare'){
     if(active.mock)el(card(pane),'small','隔离实验，不代表已修复生产程序。'+(active.code==='C'?' 未调整擦除边界的对照仍会触及相邻正文。':''));
     if(!active.changes.length)el(card(pane),'p','没有已证实的阶段范围变化。选择左侧模拟案例或查看剩余缺口。');
     active.changes.forEach(t=>showIssue(t));
   } else if(view==='gaps'){
     for(const [k,ranges] of Object.entries(active.remaining))showIssue({kind:'未在任务正文确认',count:size({[k]:ranges}),ranges:{[k]:ranges},paragraphs:[byId.get(k).paragraph]});
   } else if(view==='issues'){
     for(const issue of active.problems)showIssue({...issue,count:size(issue.ranges)});
   } else if(view==='stats'){
     const metrics=card(pane,'按来源和页统计 · 当前真实基线及本批离线检查，排除所有字母模拟实验');
     const rows=db.stats.filter(x=>x.页===(currentPage||'全篇')&&x.分母==='主');
     table(metrics,[['来源','阶段','已证 / 应译','完整','部分','未覆盖','缺证'],...rows.map(x=>[x.来源.includes('live')?'历史首轮':'离线',x.阶段,(x.已证??'—')+' / '+x.应译,x.完整,x.部分,x.未覆盖,x.缺证])]);
   }
   if(pane.children.length===2)el(card(pane),'p','该页没有对应记录。');
 }
 function size(ranges){return Object.values(ranges).flat().reduce((s,[l,h])=>s+h-l,0)}
 function refresh(){
   pane.replaceChildren();pane.scrollTop=0;
   for(const b of cases.children)b.classList.toggle('chosen',b.dataset.sim===active.code);
   for(const b of bar.querySelectorAll('[data-mode-key]'))b.classList.toggle('chosen',b.dataset.modeKey===view);
   report();
 }
 for(const [k,label] of Object.entries({compare:'变化',gaps:'剩余缺口',issues:'分段与待核',stats:'阶段统计'})){
   button(bar,label,()=>{view=k;refresh()}).dataset.modeKey=k;
 }
 const sel=el(bar,'select');sel.setAttribute('aria-label','原文页码');
 for(let i=0;i<=9;i++)el(sel,'option',i?'第 '+i+' 页':'全部页面').value=i;
 sel.onchange=()=>{currentPage=Number(sel.value);refresh()};
 button(bar,'九页原文与历史译文',()=>dialog.close());
 button(bar,'基线碰撞',()=>{dialog.close();$('openProbe').click()});
 for(const result of db.reports){
   const btn=button(cases,(result.mock?'模拟 '+result.code+'　':'')+names[result.code],()=>{
     active=result;view='compare';currentPage=0;sel.value=0;refresh();
   });
   btn.dataset.sim=result.code;
   el(btn,'small',result.status);
 }
 button(document.querySelector('header'),'修复对比',()=>{dialog.showModal();refresh()}).id='openCompare';
 document.title='T1.4B · 原文与请求回归对照';
 dialog.showModal();refresh();
})();
