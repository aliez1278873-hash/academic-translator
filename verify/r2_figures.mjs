// Node 24. Geometry controls independent of either source document.
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';
registerHooks({ resolve(specifier, context, next) {
  return next(specifier === 'pdfjs-dist' ? 'pdfjs-dist/legacy/build/pdf.mjs' : specifier, context);
}});
const { figureRegions, whiteRectangles, protectFigureEdges } =
  await import('../academic-translator/frontend/src/services/figureRegions.ts');
const { OPS } = await import('../academic-translator/frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs');
const box = (x,y,w,h) => ({x,y,w,h});
const line = (x,y,w,raw,size=7) => ({...box(x,y,w,size),base:y+size*.8,size,raw,runs:[{str:raw}]});
const caption = line(50,150,210,'Figure 2. Evaluation',10);
const panel = box(50,40,210,111), plot = box(72,48,177,85);
const axis = box(53,55,6,39), outer = box(26,59,6,36);
const tick = line(140,144,32,'steps');

test('only white rectangular fill is eligible, respect graphics state',()=>{
  const path = [0,1,2,1,1,12,1,21,12,1,21,2,4];
  const draw = [OPS.fill,[path]];
  const items = [[OPS.setFillRGBColor,['#ffffff']], [OPS.constructPath,draw],
    [OPS.save], [OPS.setFillRGBColor,['#222222']], [OPS.constructPath,draw],
    [OPS.restore], [OPS.constructPath,[OPS.stroke,[path]]], [OPS.constructPath,draw],
    [OPS.constructPath,[OPS.fill,[[0,0,...path.slice(2)]]]]];
  assert.deepEqual([...whiteRectangles({fnArray:items.map(x=>x[0]),argsArray:items.map(x=>x[1])})],[1,7]);
});

test('side label requires a frame, caption and white background, unrelated rotation stays unassigned',()=>{
  const region = (paths, bg, lines) => figureRegions(lines,[axis,outer].map(region=>({region})),paths,bg,10);
  assert.deepEqual([...region([plot,panel],new Set([panel]),[caption,tick]).axes],[axis]);
  assert.equal(region([plot,panel],new Set(),[caption,tick]).axes.size,0);
  assert.equal(region([panel],new Set([panel]),[caption,tick]).axes.size,0);
  assert.equal(region([plot,panel],new Set([panel]),[tick]).axes.size,0);
});

test('reserve an axis descent while retaining the original erase area, never bypass real obstacles',()=>{
  const block=()=>({...box(50,150,210,30),role:'caption',text:caption.raw,font:10});
  const a=block(), b=block(), c=block();
  const adjust=(target, keep)=>protectFigureEdges([target],new Set([tick]),new Set([panel]),keep);
  adjust(a,[panel,tick]);
  assert.equal(a.y,151);
  assert.equal(a.y+a.h,180);
  assert.deepEqual(a.erase,box(50,150,210,30));
  assert.deepEqual(a.figureEdge,tick.runs);
  adjust(b,[panel,tick,box(200,148,20,8)]);
  assert.deepEqual(b,block());
  c.y-=5;
  adjust(c,[panel,tick]);
  assert.equal(c.erase,undefined);
});

test('diagram lane includes peripheral labels but excludes unrelated text and prose',()=>{
  const nodes=[80,100,120,140].map(y=>box(102,y,50,9));
  const labels=nodes.map(n=>line(n.x+2,n.y+1,28,'node'));
  const tag=line(85,104,14,'out'), other=line(195,104,18,'note');
  const prose=line(83,116,152,'A phrase well outside a node.',7);
  const lines=[...labels,tag,other,prose,caption];
  const result=figureRegions(lines,[],nodes,new Set(),10);
  assert.deepEqual(result.labels,new Set([...labels,tag]));
  assert.equal(figureRegions(lines,[],nodes.slice(1),new Set(),10).labels.size,0);
});
