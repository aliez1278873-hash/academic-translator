async ([n,scale])=>{
  const page=await doc.getPage(n), viewport=page.getViewport({scale}), dpr=devicePixelRatio;
  const canvas=document.createElement('canvas'),layer=document.createElement('div');
  document.body.replaceChildren(layer);
  layer.className='textLayer';
  layer.style.setProperty('--scale-factor',String(scale));
  layer.style.setProperty('--total-scale-factor',String(scale));
  canvas.width=Math.floor(viewport.width*dpr);
  canvas.height=Math.floor(viewport.height*dpr);
  layer.style.width=canvas.style.width=Math.floor(viewport.width)+'px';
  layer.style.height=canvas.style.height=Math.floor(viewport.height)+'px';
  await page.render({canvas,canvasContext:canvas.getContext('2d',{alpha:false}),viewport,
    recordOperations:true,transform:[dpr,0,0,dpr,0,0]}).promise;
  const textContentSource=await page.getTextContent();
  await new pdf.TextLayer({container:layer,viewport,textContentSource}).render();
  const {translateBlock}=await import('/tasks');
  window.n=n;
  async function capture(model,settings={},test='') {
    window.requests=[]; window.delays=[]; window.fault=test;
    let error=null;
    for(const [i,b] of model.blocks.entries()){
      window.task=b.id;
      try {
        await translateBlock(doc.fingerprints[0],n,b,model.blocks[i-1]?.text??'',
          model.blocks[i+1]?.text??'',{translationEngine:'api',sendContext:true,
            contextChars:400,enableCache:false,requestTimeoutMs:90000,...settings},null,
          new AbortController().signal);
      } catch(e) { if(!test)throw e;error=e.code; }
      if(test)break;
    }
    return {requests,delays,error};
  }
  const out={};
  for(const mode of ['original','off','on']){
    window.witness=null;
    const layout=await (await import('/'+mode)).analyzePage(doc,page,layer,canvas);
    const {requests:tasks}=await capture(layout);
    out[mode]=JSON.parse(JSON.stringify({items:textContentSource.items,...window.witness,layout,tasks}));
  }
  out.trace=window.provenance;
  out.probes={};
  if(out.on.tasks.length){
    for(const code of ['rate_limited','bad_response']){
      const {requests,delays,error}=await capture(out.on.layout,{},code);
      out.probes[code]={count:requests.length,delays,error};
    }
    out.probes.noContext=(await capture(out.on.layout,{sendContext:false})).requests.every(
      r=>!r.payload.context_before&&!r.payload.context_after);
  }
  return JSON.stringify(out);
}
