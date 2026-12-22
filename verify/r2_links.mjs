// Run with Node 24. Simulate a reference footnote followed by ordinary prose.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { registerHooks } from 'node:module';
import { existsSync } from 'node:fs';
const base = new URL('../academic-translator/frontend/src/services/', import.meta.url);
registerHooks({resolve(specifier, context, next) {
  if (specifier === 'pdfjs-dist') return next('pdfjs-dist/legacy/build/pdf.mjs',context);
  if (specifier.startsWith('.') && context.parentURL?.startsWith(base.href) &&
      existsSync(new URL(specifier+'.ts',context.parentURL))) return next(specifier+'.ts',context);
  return next(specifier,context);
}});
const { analyzePage } = await import(new URL('pageLayout.ts', base));
const text=(str,x,y,width,h)=>({str,width,height:h,transform:[h,0,0,h,x,y]});
test('link references keep original ink and ordinary footnotes remain translatable',async()=>{
  const items=[
    text('Body text determines the dominant font size, just as in a real article.',42,385,375,11),
    text('The following method is presented with a detailed explanation of its limitations.',42,400,380,11),
    text('3',422,396,3,6),text('4',425,396,3,6),
    text('3',52,657,3,6),text('https://example.org/a',56,660,167,8),
    text('and',242,660,12,8),text('https://example.org/b',42,668,210,8),text('.',252,668,2,8),
    text('4',52,691,3,6),text('Full details can be found at https://example.org/data',56,694,210,8),
  ];
  const result=await analyzePage({numPages:1},{
    pageNumber:1,rotate:0,commonObjs:{has:()=>false},
    getViewport:()=>({width:600,height:800,userUnit:1,transform:[1,0,0,1,0,0]}),
    getTextContent:()=>({items}),getOperatorList:()=>({fnArray:[],argsArray:[]})
  });
  assert.deepEqual(result.reviewReasons,[]);
  assert.equal(result.blocks.filter(b=>b.text.includes('example.org')).length,1);
  assert.ok(result.blocks.some(b=>b.role==='footnote'&&b.text.startsWith('Full details')));
});
