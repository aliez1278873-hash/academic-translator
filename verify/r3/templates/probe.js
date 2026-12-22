// Appended only to an in-memory test module. All joins use object identity.
let probe;
function beginProbe(page,content,view) {
  const key=(kind,i)=>'p'+page.pageNumber+kind+i;
  const ids=new Map(), names=(xs)=>Array.from(xs,x=>ids.get(x));
  const box=({x,y,w,h})=>[x,y,x+w,y+h];
  const origin=new Map(), reasons=new Map(), meta=new Map();
  const raw=content.items.map((item,i)=>{
    const id=key('t',i);
    if (!('str' in item)) return {id,reason:'nonText'};
    const [a,b,,,x,base]=Util.transform(view.transform,item.transform);
    const face=page.commonObjs.has(item.fontName)?page.commonObjs.get(item.fontName):null;
    const size=item.height*view.userUnit, w=item.width*view.userUnit;
    const turned=Math.abs(b)>.03*Math.abs(a)||a<=0;
    const rec={id,i,str:item.str,range:[0,item.str.length],font:item.fontName,face:face?.name,
      mathFont:mathFont.test(face?.name??''),size,base,x,w,transform:item.transform,
      box:[x,base-size*.88,x+w,base+size*.25],direction:item.dir,turned,
      reason:item.str.trim()?'unclassified':'whitespace',runs:[]};
    meta.set(item,rec);
    return rec;
  });
  const glyphs=[], decisions=new Map(), links=new Map(), hits=new Map(), equations=[], grid=[], cuts=[];
  let before=[], gutter=null, columns=false, current, newRun;
  function split(item,parts,reason,obstacle) {
    const row=meta.get(item);
    row.reason=reason;
    if(obstacle)origin.set(row,obstacle);
    let pos=0;
    for (const part of parts) {
      const id=key('g',glyphs.length), start=row.str.indexOf(part.str,pos);
      if(start<0)throw Error('unmapped run');
      pos=start+part.str.length;
      ids.set(part,id); row.runs.push(id);
      glyphs.push({id,source:row.id,range:[start,pos],...part});
    }
  }
  function compete(line,prev,flags,tests,role,nextRole) {
    const passing=Object.keys(tests).filter(k=>tests[k]);
    const boundary=passing.length?'keep:'+passing[0]:!flags.continuation?'continuation=false':
      flags.isFoot?'footnote':flags.isCaption?'caption':nextRole!==role?'role':'join';
    decisions.set(line,{prev:ids.get(prev)??null,roleBefore:role,nextRole,...flags,tests,passing,boundary});
  }
  return {
    split,compete,grid,equations,hits,origin,
    cut(last,run,gap,em,newNote,breaks) {
      cuts.push({from:ids.get(last),to:ids.get(run),gap,em,newNote,deltaBase:run.base-last.base,
        deltaSize:run.size-last.size,breaks});
    },
    order(lines) {before=lines.slice();before.forEach((l,i)=>ids.set(l,key('l',i)));},
    gutter(value){gutter=value;}, columns(){columns=true;},
    enter(l,role,refs,prev){
      current=l;newRun=prev;
      decisions.set(l,{roleBefore:role,inReferences:refs,prev:ids.get(prev)??null,boundary:'displayMath'});
    },
    finish(){current=null;},
    block(b,lines){links.set(b,{lines:lines.slice(),next:current,box:box(b)});},
    collect({runs,ordered,width,bodySize,anchors,blocks,accepted,keep,images,cells,figures,eq,table0,ruled}){
      const tables=grid.map(({members,rect,...info},i)=>({id:key('table',i),lines:names(members),box:rect,...info}));
      const imageRows=images.map((o,i)=>{ids.set(o,key('img',i));return {id:ids.get(o),box:box(o),...origin.get(o)};});
      for(const r of raw)if(origin.has(r))r.obstacle=ids.get(origin.get(r));
      const displays=eq.regions.map((o,i)=>{
        ids.set(o,key('eq',i));
        return {id:ids.get(o),box:box(o),lines:names(equations[i]),rules:o.rules};
      });
      const kept=keep.map((o,i)=>{
        const id=key('k',i), d=decisions.get(o);
        const reason=figures.labels.has(o)?'figureLabel':eq.regions.includes(o)?'displayMath':
          d?.passing?.[0]??(o.str?'embedded-expression':origin.get(o)?.kind??'paintedPath');
        const source=ids.get(o)??origin.get(o)?.source;
        reasons.set(o,id);
        return {id,reason,source,box:box(o),text:o.raw??o.str??o.lines?.join(' '),origin:origin.get(o)};
      });
      const lines=ordered.map((o,i)=>{
        const last=ordered[i-1],d=decisions.get(o),cell=cells.has(o),claimed=eq.claimed.has(o);
        return {id:ids.get(o),raw:o.raw,box:box(o),runs:names(o.runs),base:o.base,size:o.size,
          before:before.indexOf(o),after:i,column:!columns?'input':o.x>=gutter?'right':
            o.x+o.w>gutter+width*.07?'span':'left',
          distance:last?{dx:o.x-last.x,dy:o.base-last.base,space:o.y-last.y-last.h,
            gap:o.x-last.x-last.w,size:o.size-last.size}:null,
          cell,claimed,tableRule:ruled.includes(o),tableHeuristic:table0.has(o),
          tables:tables.filter(t=>t.lines.includes(ids.get(o))).map(t=>t.id),
          display:displays.find(t=>t.lines.includes(ids.get(o)))?.id,
          keep:reasons.get(o),role:claimed?'displayMath':!d?'figureLabel':reasons.has(o)?'keep':d.nextRole,
          ...d};
      });
      const nodes=blocks.map((b,i)=>{
        ids.set(b,b.id);
        const z=links.get(b), first=decisions.get(z.lines[0]);
        return {id:b.id,candidate:b.id+'-candidate',accepted:accepted.includes(b)?b.id+'-accepted':null,
          role:b.role,text:b.text,marker:b.marker,font:b.font,lines:names(z.lines),before:blocks[i-1]?.id,
          after:blocks[i+1]?.id,previousLine:ids.get(ordered[ordered.indexOf(z.lines[0])-1]),
          start:first.boundary,end:z.next?decisions.get(z.next).boundary:'pageEnd',nextLine:ids.get(z.next),
          original:z.box,box:box(b),erase:box(b.erase??b),
          space:[b.x,b.y,b.x+(b.typesetWidth??b.w),b.y+b.h+(b.extraHeight??0)],
          formulas:b.formulas.map((f,k)=>({id:b.id+'f'+k,label:f.label,box:box(f),
            members:names(f.members),exclude:names(f.exclude??[]),rules:f.rules}))};
      });
      for (const b of blocks){
        const hit=hits.get(b);
        if(hit) nodes[blocks.indexOf(b)].first=reasons.get(hit)??ids.get(hit);
      }
      return {raw,glyphs,lines,cuts,images:imageRows,keep:kept,displays,tables,nodes,
        order:{width,bodySize,anchors:names(anchors),columns,gutter},unit:'pt; ranges UTF-16, half-open'};
    }
  };
}
