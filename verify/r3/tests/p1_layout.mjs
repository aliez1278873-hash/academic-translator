// Node 24. Run the real analyzer with synthetic PDF.js items and rendered-object boxes.
import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import { registerHooks } from 'node:module';
import { test } from 'node:test';
const services=new URL('../../../academic-translator/frontend/src/services/',import.meta.url);
registerHooks({resolve(id,ctx,next){
  if(id==='pdfjs-dist')return next('pdfjs-dist/legacy/build/pdf.mjs',ctx);
  if(id.startsWith('.') && ctx.parentURL?.startsWith(services.href) &&
     existsSync(new URL(id+'.ts',ctx.parentURL)))return next(id+'.ts',ctx);
  return next(id,ctx);
}});
const {analyzePage}=await import(new URL('pageLayout.ts',services));
const {OPS}=await import(new URL('../../node_modules/pdfjs-dist/legacy/build/pdf.mjs',services));

async function page(rows, image=false, rules=[]) {
  const items=[...rows,['Background control paragraph with enough words to establish normal text size.'.repeat(3),60,470,435]]
    .map(([str,x,y,width,height=10,fontName='normal'])=>({str,width,height,fontName,transform:[height,0,0,height,x,y]}));
  const fnArray=rules.map(()=>OPS.constructPath),argsArray=rules.map(r=>[OPS.stroke,null,r]);
  if(image){fnArray.push(OPS.paintImageMaskXObject);argsArray.push([])}
  return analyzePage({numPages:1},{pageNumber:1,rotate:0,
    commonObjs:{has:()=>true,get:name=>({name,bold:name==='bold'})},
    recordedBBoxes:{isEmpty:()=>false,minX:()=>.09,maxX:()=>.7,minY:()=>.255,maxY:()=>.38},
    getViewport:()=>({width:600,height:800,userUnit:1,transform:[1,0,0,1,0,0]}),
    getTextContent:()=>({items}),getOperatorList:()=>({fnArray,argsArray})});
}
const examples=[
  ['Figure 8: The channels were 32–64–','128–256–512.'],
  ['Our reported accuracy increased to','91.7%.'],
  ['The measured distance was','23 m.'],
  ['The loss fell by','−0.47.'],
  ['The weight was set to','8.5 kg.'],
  ['The method is described in','[24].']
];
for(const [head,tail] of examples)test('continuation '+tail,async()=>{
  const a=await page([[head,60,200,280],[tail,60,212,60]]);
  const b=a.blocks.find(x=>x.text.startsWith(head));
  assert.equal(b?.text,head+'\n'+tail);
  assert.ok(b.y+b.h>212);
});
test('one note with percent and a distinct next marker',async()=>{
  const a=await page([['Reported results',60,300,180],['2',241,297,4,7],['3',246,297,4,7],
    ['2',69,644,4,7],['The error rates were 23.1% and',74,647,240,9],['15.2%.',60,657,28,9],
    ['3',69,676,4,7],['An independent note follows.',74,679,200,9]]);
  const notes=a.blocks.filter(x=>x.role==='footnote');
  assert.deepEqual(notes.map(x=>x.marker),['2','3']);
  assert.ok(notes[0].text.endsWith('\n15.2%.'));
});
for(const tail of ['(27)','[5]','12','1.50%.','9–12.'])test('keep protected '+tail,async()=>{
  const a=await page([['Figure 6: Completed caption.',60,200,255],[tail,60,212,46]]);
  assert.ok(!a.blocks.some(x=>x.text.includes(tail)));
});
test('image label, display math and page number',async()=>{
  const a=await page([['Figure 6: Values were',60,200,240],['8.1%.',60,215,35],
    ['x=4',240,340,45,10,'Math'],['(2)',450,340,18],['28',296,775,12]],true);
  assert.ok(!a.blocks.some(x=>/8\.1|x=4|\(2\)|28/.test(x.text)));
});
test('numbers in a ruled table',async()=>{
  const a=await page([['Table 4. Group measurements',60,110,200],['Metric Group Type',60,138,128],
    ['Reading',203,138,40],['Mean',60,158,25],['57.5%',170,158,33],['Variance',60,172,45],
    ['5.13',137,172,22],['Combined',60,186,53],['8.3%',170,186,35]],false,
    [125,143,196].map(y=>[60,y,295,y]));
  assert.ok(!a.blocks.some(x=>/57\.5|5\.13|8\.3/.test(x.text)));
});

for (const [label,role,size=10,image=false] of [
  ['Figure 1: the network and weights','caption'],['Figure 2. Model results','caption'],
  ['Fig. 3 Learned features for the model','caption'],['Table 1: mean and variance','caption'],
  ['TABLE IV Ablation experiments','caption'],['Fig. 5 estimated variance','caption',9,true],
  ['Figure 3 shows the values computed here.','body'],['Table 2 reports the important results.','body'],
  ['As shown in Figure 4 the distributions differ.','body'],['Figure 5 illustrates our approach.','body'],
  ['Fig. 6 matches the previous experiment.','body'],['Table 6.2 contains additional scores.','body'],
])test('classification '+label,async()=>{
  const a=await page([[label,60,200,244,size]],image);
  assert.equal(a.blocks.find(b=>b.text===label)?.role,role);
});
test('continued caption with a prose reference',async()=>{
  const a=await page([['Figure 9: The relationship between values.',60,200,280,9],
    ['Table 8 gives the raw values.',60,211,185,9]]);
  assert.ok(a.blocks.some(b=>b.role==='caption' && b.text.includes('\nTable 8')));
});
test('prose reference after a completed paragraph',async()=>{
  const a=await page([['We applied the reported adjustments.',60,200,220],
    ['Table 8 gives the raw values.',71,212,210]]);
  assert.ok(a.blocks.some(b=>b.role==='body' && b.text.startsWith('Table 8')));
});

const title=['Learning a Robust Representation',110,112,380,17,'bold'];
const tail=['under Noise',235,132,130,17,'bold'];
const centered=(a,t)=>a.blocks.find(b=>b.role==='heading'&&b.text===t);
for(const [name,rows,n] of [
  ['centered',[title,tail],2],
  ['three lines',[title,tail,['with Limited Observations',180,152,240,17,'bold']],3],
  ['left aligned',[title,[tail[0],110,132,130,17,'bold']],2],
  ['subtitle',[title,['A survey',244,132,112,13,'normal']],1],
  ['author',[title,tail,['Jordan Smith',236,151,128,11,'bold'],['Abstract',245,229,110,12,'bold']],2],
  ['section',[['Results under Uncertainty',60,320,240,12,'bold'],['in two groups',60,335,120,12,'bold']],2],
  ['formula below',[title,tail,['n=15',280,174,40,10,'Math']],2],
  ['two columns',[title,tail,['Ordinary left column paragraph runs here',48,270,220],
      ['Another column of ordinary body text',315,270,220]],2],
  ['adjacent author same size different face',[title,['Jordan Smith',239,132,122,17,'normal']],1],
])test('title '+name,async()=>{
  const a=await page(rows);
  const b=centered(a,rows.slice(0,n).map(row=>row[0]).join('\n'));
  assert.ok(b);
  assert.ok(b.y+b.h<=rows[n-1][2]+rows[n-1][4]*.26);
});
test('do not cover a rule beside the shorter title line',async()=>{
  const a=await page([title,tail],false,[[116,130,218,130]]);
  assert.ok(centered(a,title[0]) && centered(a,tail[0]));
});
