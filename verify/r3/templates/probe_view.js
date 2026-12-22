// Read-only overlay on the previous self-contained viewer. The historical data stays separate.
(()=>{
 const data=JSON.parse($('probeData').textContent);
 const style=el(document.head,'style');
 style.textContent=`
 #probe{width:96vw;height:94vh;max-width:1570px;background:#f2f5f8;border-radius:12px;padding:0;color:#162e43}
 #probe[open]{display:flex;flex-direction:column}
 #probe button{height:auto;white-space:normal;padding:6px 10px}
 #probe .bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;background:white;padding:11px 18px;border-bottom:1px solid #d6dee6}
 #probe .body{display:grid;grid-template-columns:244px 1fr;height:0;flex:1;min-height:0}
 #probe .list,#probe .detail{overflow:auto;padding:12px}
 #probe .list button{display:block;width:100%;text-align:left;border:1px solid #dde3ea;border-left:4px solid #197e7c;border-radius:6px;line-height:1.45;font-size:13px;margin-bottom:5px;background:white}
 #probe .list .active{background:#143b55;color:#fff}
 #probe .list .minorHit{border-left:4px dashed #9b761a}
 #probe small{display:block;font-size:12px;line-height:1.55;margin:4px 0}
 #probe .card{padding:14px 18px;background:white;border:1px solid #dee7ed;border-radius:8px;margin:0 auto 9px;line-height:1.6;font-size:14px}
 #probe .note{color:#4a6172;font-size:13px}
 #probe .grid{display:grid;grid-template-columns:minmax(0,1.65fr) minmax(275px,1fr);gap:12px}
 #probe .grid>*{min-width:0;width:100%}
 #probe canvas{display:block;width:100%;margin:10px auto;border:1px solid #dde4ea}
 #probe pre{font-size:13px;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.5}
 #probe table{font-size:13px;width:100%;border-collapse:collapse}
 #probe td,#probe th{text-align:left;border-bottom:1px solid #d8e3e9;padding:5px}
 #probe .primary,#openProbe{background:#096f69;color:white}
 #probe .graphNode{background:#fceaea;color:#812731;font-weight:bold}
 #probe .graphNode.kept{background:#e4f0ff;color:#214a82}
 #probe .arrow{font-size:19px;color:#90202e}
 #probe .flowline{display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin:10px 0}
 @media(max-width:1020px){#probe .grid{display:block}#probe .body{grid-template-columns:172px 1fr}}
 `;
 const dlg=el(document.body,'dialog');dlg.id='probe';
 const bar=el(dlg,'div','','bar');
 el(bar,'strong','T1.4A　生产路径诊断');
 const body=el(dlg,'div','','body'),list=el(body,'div','','list'),main=el(body,'div','','detail');
 const edges=data.edges, objs=data.objects;
 const name=e=>objs[e.block].historicalComparison;
 let active=edges[0];
 const fix=n=>Number(n.toFixed(4));
 const boundsText=b=>b.map(fix).join(' / ');
 const card=(parent,title)=>{const c=el(parent,'div','','card');el(c,'strong',title);return c};
 const note=(p,t)=>el(p,'div',t,'note');
 function reset(){main.replaceChildren();main.scrollTop=0}
 function table(p,rows){
   const t=el(p,'table');
   for(const [i,cells] of rows.entries()){
     const r=el(t,'tr');
     for(const s of cells)el(r,i?'td':'th',s);
   }
 }
 function jump(n,rid){
    dlg.close();filter='all';mode='marks';toPage(n);if(rid)choose(byId.get(rid),true);
 }
 function selection(e){
   active=e;
   for(const b of list.children)b.classList.toggle('active',b.dataset.edge===e.id);
   list.querySelector('.active').scrollIntoView({block:'nearest'});
 }
 function picture(p,e){
   const a=objs[e.block],b=objs[e.other],rect=e.intersection,src=pages[e.page-1];
   const cv=el(p,'canvas'),img=new Image();
   const [x,y,u,v]=rect;
   let all=false,clean=false;
   function show(){
     if(!img.naturalWidth)return;
     const l=all?Math.min(a.box[0],b.box[0])-9:x-10;
     const t=all?Math.min(a.box[1],b.box[1])-8:(y+v)/2-27;
     const w=all?Math.max(a.box[2],b.box[2])+9-l:u-l+10;
     const h=all?Math.max(a.box[3],b.box[3])+8-t:54;
     const k=Math.min(1600/w,1100/h);
     cv.width=Math.ceil(w*k);cv.height=Math.ceil(h*k);cv.style.maxWidth=Math.round(w*k/1.4)+'px';
     const ctx=cv.getContext('2d');
     ctx.drawImage(img,l*3,t*3,w*3,h*3,0,0,w*k,h*k);
     cv.dataset.ready='true';
     if(clean)return;
     function draw(r,c){
       const [p,q,s,d]=r;
       ctx.fillStyle=c+'18';ctx.strokeStyle=c;ctx.lineWidth=2;
       ctx.fillRect((p-l)*k,(q-t)*k,(s-p)*k,(d-q)*k);
       ctx.strokeRect((p-l)*k,(q-t)*k,(s-p)*k,(d-q)*k);
     }
     draw(a.box,'#007c73');draw(b.box,'#3154ab');draw(rect,'#da3131');
   }
   img.onload=show;img.src=src.image;
   button(p,'局部 / 双方全框',()=>{all=!all;show()});
   button(p,'显示 / 隐藏标记',()=>{clean=!clean;show()});
   button(p,'定位九页原文',()=>jump(e.page,a.matches[0]?.region));
   note(p,'216 DPI 原图 · 绿色为当前块，蓝色为障碍物，红框为交叠带。极薄交叠带的边框会比实际高度更粗。');
   const [l,t,r,d]=e.raster[432].px;
   const mask=el(p,'canvas');mask.width=r-l;mask.height=d-t;
   mask.style.cssText='image-rendering:pixelated;height:68px;max-width:100%';
   const cx=mask.getContext('2d');cx.fillStyle='#f5f7fa';cx.fillRect(0,0,r-l,d-t);
   e.contactMasks.forEach((spans,i)=>{
      cx.fillStyle=i?'#3154ab':'#007c73';
      for(const [y,x,u] of spans)cx.fillRect(x,y,u-x,1);
   });
   note(p,'432 DPI 交叠带内隔离文字墨迹，纵横独立放大。空带表示该分辨率下未检测到任一方的文字墨迹。');
 }
 function object(p,o,title){
   const c=card(p,title+'　'+o.id+' · '+(o.reason||o.role));
   note(c,'去向 '+o.outcome+'　'+(o.paragraphs||[]).join(' / ')+'　'+(o.source||''));
   note(c,'边界 '+boundsText(o.box)+' pt');
   if(o.textInk432)note(c,'墨迹 '+boundsText(o.textInk432.box)+' pt');
   if(o.paddedErase)note(c,'若接纳，外扩擦除 '+boundsText(o.paddedErase)+' pt');
   el(c,'pre',o.text);
   const det=el(c,'details');el(det,'summary','查看行判定、来源与合并边界');
   const ls=(o.lines||o.sourceLines||[]).map(l=>data.lines[l]);
   el(det,'pre',JSON.stringify({start:o.start,end:o.end,lines:ls},null,2));
 }
 function detail(e){
   selection(e);reset();
   const a=objs[e.block],b=objs[e.other],s=e.separation;
   const c=card(main,'第 '+e.page+' 页　'+e.block+' → '+e.other+'　·　'+e.kind);
   note(c,(e.trigger?'首命中并排除':'额外相交，非首命中')+'　'+(e.mutual?'双向首命中　':'')+a.chars+' 字符　历史对照 '+name(e)+'　'+data.id);
   const grid=el(main,'div','','grid'),vis=card(grid,'接触位置'),m=card(grid,'交叠量与墨迹');
   picture(vis,e);
   note(m,fix(e.width)+' × '+fix(e.height)+' pt　'+fix(e.area)+' pt²');
   table(m,[['DPI','非白','<245','就近取整'],...[144,216,432].map(d=>{const r=e.raster[d];return [d,r.nonwhite,r.ink245,r.nearest]})]);
   el(m,'p','432 DPI · 当前块 '+s.a+' px，障碍物 '+s.b+' px。两对象完整文字掩膜共享 '+s.fullShared+' px。');
   note(m,'接触横向范围内可分隔白行 '+s.separatorRows.length+' 行。若直接接纳当前块，按外扩擦除框估算，可能触及对方 '+s.otherInsideHypotheticalErase+' 个高分辨率墨迹像素。');
   note(m,'当前块未被接纳，没有实际译文占位测量。白带不能证明译文可安全放置。');
   if(Object.keys(a.eraseOnly).length)note(m,'仅外扩擦除框接触的其他邻居及估算墨迹像素 '+JSON.stringify(a.eraseOnly));
   el(m,'strong','全部障碍，按检查顺序');
   for(const other of edges.filter(x=>x.block===e.block))button(m,other.other+(other.trigger?' · 首命中':''),()=>detail(other));
   const pair=el(main,'div','','grid');object(pair,a,'候选块');object(pair,b,'障碍物');
 }
 function graph(){
   reset();
   note(main,'红色节点为被排除的候选，蓝色为保护对象。箭头指向实际首命中，虚线箭头表示另有相交。点击节点或箭头检查原图。');
   for(const [i,group] of data.groups.entries()){
     const local=edges.filter(e=>group.includes(e.block)),c=card(main,'组 '+(i+1)+'　·　第 '+local[0].page+' 页　'+[...new Set(group.flatMap(id=>objs[id].paragraphs||[]))].join(' / '));
     const links=[],seen=new Set();
     for(const e of local){
       const k=[e.block,e.other].sort().join('/');
       if(seen.has(k))continue;seen.add(k);links.push(e);
     }
     const flow=el(c,'div','','flowline');
     const node=id=>button(flow,id,()=>detail(local.find(x=>x.block===id)||local.find(x=>x.other===id)), 'graphNode'+(objs[id].reason?' kept':''));
     let last;
     for(const e of links){
       const reverse=local.find(x=>x.other===e.block&&x.block===e.other);
       let l=e.block,r=e.other;
       if(last===r)[l,r]=[r,l];
       if(last!==l){if(last)el(flow,'span','　');node(l)}
       const f=l===e.block?e:reverse, b=l===e.block?reverse:e;
       const arr=(b?(b.trigger?'←':'⇠'):'')+(f?(f.trigger?'→':'⇢'):'');
       button(flow,arr,()=>detail(e.trigger?e:reverse||e),'arrow');node(r);last=r;
     }
     note(c,'实际排除 '+local.filter(x=>x.trigger).length+' 条，额外有向相交 '+local.filter(x=>!x.trigger).length+' 条。');
   }
 }
 function tails(){
   reset();
   for(const t of data.tails){
     const c=card(main,t.paragraph+'　'+t.text+'　·　第 '+t.page+' 页');
     note(c,t.raw+' → '+t.glyph+' → '+t.line+' → '+t.keep+' · '+t.cause);
     el(c,'p',t.description);
     button(c,'定位原文',()=>jump(t.page,t.region));
     for(const e of edges.filter(e=>e.other===t.keep))button(c,e.block+(e.trigger?' 首命中':' 额外交叠'),()=>detail(e));
     const more=el(c,'details');el(more,'summary','查看行判定');el(more,'pre',JSON.stringify(data.lines[t.line],null,2));
   }
 }
 for(const e of edges){
   const b=button(list,'第 '+e.page+' 页　'+e.block+' → '+e.other,()=>detail(e),e.trigger?'':'minorHit');
   b.dataset.edge=e.id;
   el(b,'small',(e.trigger?'首命中':'额外相交')+' · '+e.kind+' · '+e.raster[216].nonwhite+' px');
 }
 button(bar,'碰撞明细',()=>detail(active),'primary');
 button(bar,'相交关系图',graph,'graphBtn');
 button(bar,'缺证字符',tails,'tailsBtn');
 button(bar,'返回九页对照',()=>dlg.close(),'closeBtn');
 note(bar,'本次离线重放 · 历史首轮为独立对照 · 不含质量判定');
 button(document.querySelector('header'),'诊断',()=>{dlg.showModal();detail(active)}).id='openProbe';
 document.title='T1.4A · 原文处理诊断';
 dlg.showModal();detail(active);
})();
