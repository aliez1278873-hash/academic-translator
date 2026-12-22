import type { PDFPageProxy } from 'pdfjs-dist';
import type { Formula, GlyphRun, PageLayout } from './pageLayout';

export interface FormulaInk { image: HTMLCanvasElement; y: number; h: number }

// Each pass retains PDF.js font painting, transforms, paths and text advances.
// Suppress only glyph paints attributable to a foreign baseline inside a crop.
// Crops that overlap use separate passes, so their ownership cannot interfere.
export async function isolateInk(page: PDFPageProxy, layout: PageLayout, source: HTMLCanvasElement, scale: number, ratio: number,
  signal: AbortSignal): Promise<Map<Formula, FormulaInk>> {
  const result = new Map<Formula, FormulaInk>();
  const passes: Formula[][] = [];
  for (const block of layout.blocks) for (const f of block.formulas) {
    if (!f.exclude?.length) continue;
    const pass = passes.find(batch => batch.every(b => f.x+f.w < b.x || b.x+b.w < f.x ||
      f.y+f.h < b.y || b.y+b.h < f.y));
    if (pass) pass.push(f); else passes.push([f]);
  }
  const viewport = page.getViewport({scale,rotation:(page.rotate-layout.rotation+360)%360});
  const density=ratio/scale;
  for (const batch of passes) {
    signal.throwIfAborted();
    const paper = document.createElement('canvas');
    paper.width = source.width; paper.height = source.height;
    const ctx = paper.getContext('2d',{alpha:false})!;
    const paint = ctx.fillText.bind(ctx);
    const contains = (run: GlyphRun,x: number,y: number) => Math.abs(y-run.base)<.65 &&
      x>=run.x-.65 && x<run.x+run.w+.1;
    ctx.fillText = (text,x,y,...args) => {
      const m=ctx.getTransform(), px=(m.a*x+m.c*y+m.e)/ratio, py=(m.b*x+m.d*y+m.f)/ratio;
      if (batch.some(f => f.exclude!.some(r=>contains(r,px,py))) &&
        !batch.some(f=>f.members!.some(r=>contains(r,px,py)))) return;
      paint(text,x,y,...args);
    };
    const task=page.render({canvas:paper,canvasContext:ctx,viewport,
      transform:density===1 ? undefined : [density,0,0,density,0,0]});
    const cancel=()=>task.cancel();
    signal.addEventListener('abort',cancel,{once:true});
    try {
      await task.promise;
      for (const f of batch) {
        const x=Math.floor(f.x*ratio), y=Math.floor(f.y*ratio);
        const w=Math.ceil((f.x+f.w)*ratio)-x, h=Math.ceil((f.y+f.h)*ratio)-y;
        const isolated=ctx.getImageData(x,y,w,h);
        const pixels=isolated.data;
        const mask=pixels.slice();
        const original=source.getContext('2d')!.getImageData(x,y,w,h).data;
        const ink=(data:Uint8ClampedArray,i:number)=>Math.min(data[i],data[i+1],data[i+2])<253;
        // Font hinting can differ by a sampling pixel on an offscreen surface.
        // Keep native source pixels on uncontaminated rows, using the isolated
        // raster only where the original actually has ink outside the owned glyphs.
        let removed=false;
        for (let row=0;row<h;row++) {
          let foreign=false;
          for (let col=0;col<w && !foreign;col++) {
            if (!ink(original,(row*w+col)*4)) continue;
            let owned=false;
            for(let dy=Math.max(0,row-1);dy<=Math.min(h-1,row+1) && !owned;dy++) {
              for(let dx=Math.max(0,col-1);dx<=Math.min(w-1,col+1);dx++) {
                if (ink(mask,(dy*w+dx)*4)) {owned=true; break;}
              }
            }
            foreign=!owned;
          }
          if (foreign) removed=true;
          else {
            const offset=row*w*4;
            pixels.set(original.subarray(offset,offset+w*4),offset);
          }
        }
        if (!removed) continue;
        let first=h,last=-1;
        for(let row=0;row<h;row++) for(let col=0;col<w;col++) {
          const i=(row*w+col)*4;
          if (Math.min(pixels[i],pixels[i+1],pixels[i+2])<253) {
            first=Math.min(first,row); last=row; break;
          }
        }
        if(last<first) continue;
        const image=document.createElement('canvas');
        image.width=w; image.height=last-first+1;
        image.getContext('2d')!.putImageData(isolated,0,-first);
        result.set(f,{image,y:(y+first)/ratio,h:image.height/ratio});
      }
    } finally {
      signal.removeEventListener('abort',cancel);
      paper.width=paper.height=0;
    }
  }
  return result;
}
