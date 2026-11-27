"""End-to-end area notes: pointer gestures, clipboard paste and independent PDF rendering."""
import base64
import io
import json
import os
import sys
import tempfile
from pathlib import Path

import pypdfium2
from PIL import Image, ImageChops, ImageStat
from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader

from verify_desktop_redesign import CHROME
from verify_packaged_reading import open_reader
from verify_formula_export import setting, retain

ROOT = Path(__file__).resolve().parents[1]
PAPERS = Path(os.environ.get('FORMULA_TEST_PAPERS',Path.home()/'Desktop/文献阅读'))
OUT = ROOT/'verify/optimization/formula-areas'
OUT.mkdir(parents=True,exist_ok=True)
NOTES="""async ()=>{const db=await new Promise(r=>{const q=indexedDB.open('academic-reader-notes');q.onsuccess=()=>r(q.result)});
 const q=db.transaction('notes').objectStore('notes').getAll(); const v=await new Promise(r=>q.onsuccess=()=>r(q.result));db.close();return v.flat()}"""

def exercise(p,kind,temp):
    calls=[]
    p.on('request',lambda r:calls.append(r.url) if '/api/translate' in r.url else None)
    def open_pdf(path):
        p.locator('#open-pdf-input').set_input_files(path)
        expect(p.locator('header span.truncate').filter(has_text=path.name)).to_be_attached(timeout=30000)
        expect(p.locator('.pdf-page canvas').first).to_be_visible(timeout=30000)
    def annotate(page,rect,note):
        el=p.locator(f'[data-page-number="{page}"]')
        el.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
        control=p.get_by_role('button',name='框选公式',exact=True)
        control.click()
        overlay=el.locator('[data-formula-box]')
        overlay.wait_for()
        l,t,r,b=rect # viewport coordinates on a US Letter PDF
        overlay.evaluate("""(e,y)=>{const b=e.getBoundingClientRect();e.closest('.overflow-auto').scrollBy(0,b.top+y*b.height-innerHeight*.55)}""",(t+b)/2/792)
        p.wait_for_timeout(280)
        bounds=overlay.bounding_box()
        def pos(x,y):
            return bounds['x']+x/612*bounds['width'],bounds['y']+y/792*bounds['height']
        p.mouse.move(*pos(r,b));p.mouse.down();p.mouse.move(*pos(l,t),steps=10);p.mouse.up()
        d=p.get_by_role('dialog',name='选段笔记');expect(d).to_be_visible()
        d.get_by_label('笔记内容').fill(note)
        d.get_by_role('button',name='保存笔记').click()
        expect(d).to_have_count(0)
        expect(el.locator('.formula-area').first).to_be_attached()
        items=p.evaluate(NOTES)
        item=next(v for v in items if v.get('kind')=='formula-area' and v['text']==note)
        assert 'data:image' not in json.dumps(item)
        a=item['regions'][0]
        for actual,expected in [(612*a['left'],l),(792*a['top'],t),(612*(a['left']+a['width']),r),(792*(a['top']+a['height']),b)]:
            assert abs(actual-expected)<2,(actual,expected)
        return a
    def paste(tag):
        p.evaluate("""()=>{const t=document.createElement('textarea');t.id='clipboard-sentinel';t.value='before-export';document.body.append(t);t.select()}""")
        sentinel=p.locator('#clipboard-sentinel');sentinel.press('Control+c');sentinel.evaluate('e=>e.remove()')
        button=p.get_by_role('button',name='复制阅读摘录',exact=True)
        button.click()
        expect(button).to_be_enabled(timeout=60000)
        expect(p.get_by_text('已复制',exact=False).last).to_be_visible(timeout=60000)
        p.evaluate("""()=>{let box=document.createElement('section');box.id='areaQA';box.style='position:fixed;inset:0;background:white;padding:24px;overflow:auto;z-index:99999;font:16px Arial';box.innerHTML='<textarea></textarea><article contenteditable=true></article>';document.body.append(box)}""")
        plain=p.locator('#areaQA textarea');plain.press('Control+v');md=plain.input_value()
        rich=p.locator('#areaQA article');rich.press('Control+v')
        imgs=rich.locator('img')
        images=imgs.evaluate_all("imgs=>imgs.map(i=>({alt:i.alt,src:i.src}))")
        assert images and all(i['src'].startswith('data:image/png;base64,') for i in images)
        rich.screenshot(path=str(OUT/(kind+'-'+tag+'.png')))
        (OUT/(kind+'-'+tag+'.txt')).write_text(md,encoding='utf8')
        p.locator('#areaQA').evaluate('e=>e.remove()')
        return md,images
    def oracle(path,n,a,item):
        img=Image.open(io.BytesIO(base64.b64decode(item['src'].split(',')[1]))).convert('L')
        pdf=pypdfium2.PdfDocument(path);pg=pdf[n-1]
        raster=pg.render(scale=3).to_pil().convert('L')
        x,y=a['left']*raster.width,a['top']*raster.height
        ref=raster.crop((round(x),round(y),round(x+a['width']*raster.width),round(y+a['height']*raster.height)))
        assert max(abs(img.width-ref.width),abs(img.height-ref.height))<=2
        size=(max(1,img.width//6),max(1,img.height//6))
        small=img.resize(size,Image.Resampling.BOX); expected=ref.resize(size,Image.Resampling.BOX)
        loss=ImageStat.Stat(ImageChops.difference(small,expected)).mean[0]
        assert loss<20 and small.getextrema()[0]<180,(img.size,loss)
        print(kind,n,img.size,'PDFium mean absolute gray difference',round(loss,2),flush=True)
        pdf.close()

    path=PAPERS/'2005.14165v4.pdf'
    open_pdf(path)
    # Old real text note, saved before area notes existed.
    fixture=json.loads((ROOT/'verify/optimization/gpt3-excerpts/existing-note.json').read_text(encoding='utf8'))
    p.evaluate("""async v=>{const db=await new Promise(r=>{let q=indexedDB.open('academic-reader-notes');q.onsuccess=()=>r(q.result)});
        const tx=db.transaction('notes','readwrite');tx.objectStore('notes').put(v.notes,v.id);await new Promise(r=>tx.oncomplete=r);db.close()}""",fixture)
    area=annotate(10,(403,264,510,281),'框选概率分式')
    setting(p,False)
    m,imgs=paste('fraction')
    assert 'P(completion | context) / P(completion | answer context)' in m and 'n_params' in m,m
    assert len(imgs)>1
    oracle(path,10,area,imgs[-1])
    p.get_by_role('button',name='放大',exact=True).click()
    m2,imgs2=paste('zoom'); assert m2==m and imgs2==imgs
    p.reload();open_pdf(path)
    m2,imgs2=paste('reopen');assert m2==m and imgs2==imgs

    path=PAPERS/'Deep Residual Learning for Image Recognition.pdf'
    open_pdf(path)
    area=annotate(3,(372,262,547,279),'残差投影')
    setting(p,True)
    m,imgs=paste('resnet');assert len(imgs)==1 and '残差投影' in m and 'W' in imgs[0]['alt']
    oracle(path,3,area,imgs[0])
    assert '**译文' not in m and not calls
    setting(p,False)

    # Image-only math on a page that also has a normal, selectable sentence.
    scan=temp/'scanned-formula.pdf'
    img=Image.open(io.BytesIO(base64.b64decode(imgs[0]['src'].split(',')[1])))
    doc=Canvas(str(scan),pagesize=(612,792));doc.drawString(80,530,'This sentence remains selectable.')
    doc.drawImage(ImageReader(img),100,470,width=260,height=30);doc.save()
    open_pdf(scan)
    area=annotate(1,(98,290,362,324),'')
    retain(p,1,'This sentence remains selectable.',note='普通文字')
    m,imgs=paste('scan')
    assert len(imgs)==1 and '图像公式，请回看原页' in m and 'This sentence remains selectable.' in m,m
    oracle(scan,1,area,imgs[0])
    assert not calls,calls
    print(kind,'PASS formula area, old note, scale, reopen, untouched paper, raster formula, prose',flush=True)

if __name__=='__main__':
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t,sync_playwright() as pw:
        tmp=Path(t)
        if 'desktop' not in sys.argv:
            b=pw.chromium.launch(executable_path=CHROME);p=b.new_page(viewport={'width':1400,'height':900})
            p.goto('http://127.0.0.1:18746');exercise(p,'web',tmp);b.close()
        if 'web' not in sys.argv:
            with open_reader(pw,tmp) as p:exercise(p,'desktop',tmp)
