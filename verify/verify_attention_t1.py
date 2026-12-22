"""T1 region and rotation regression. Uses the real PDF.js renderer at two scales."""
import argparse
import base64
import json
import re
from pathlib import Path

from playwright.sync_api import sync_playwright
from pypdf import PdfReader, PdfWriter
from verify_parallel_page import CHROME
from attention_desktop_baseline import collect, save
from pypdf import Transformation


def figure_regions(pdf_page):
    """Use the source document's own top-level image and Form bounds as the oracle."""
    matrix=Transformation()
    stack=[]
    output=[]
    for args, op in pdf_page.get_contents().operations:
        if op==b'q':
            stack.append(matrix)
        elif op==b'Q':
            matrix=stack.pop()
        elif op==b'cm':
            matrix=Transformation(tuple(map(float,args))).transform(matrix)
        elif op==b'Do':
            obj=pdf_page['/Resources']['/XObject'][args[0]].get_object()
            l,t,r,b=obj.get('/BBox',[0,0,1,1])
            a=matrix.apply_on((l,t))
            z=matrix.apply_on((r,b))
            output.append([a[0],float(pdf_page.mediabox.top)-z[1],z[0]-a[0],z[1]-a[1]])
    return output


def desktop_capture(pw,args):
    doc=PdfReader(args.pdf)
    def inspect(page,n,snap,out):
        right=page.locator(f'.pdf-page[data-page-number="{n}"]').locator("..").locator(".translation-paper")
        results=[]
        for seg in snap["segments"]:
            b=seg["block"]
            if not (b["role"] in ("footnote","caption") or b["text"].startswith(("31st Conference","Attention Visualizations"))):
                continue
            section=right.locator(f'[data-block="{b["id"]}"]')
            section.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
            button=section.get_by_role("button",name="展开全文",exact=True)
            folded=bool(button.count())
            if folded:
                button.click()
                reader_text=section.get_by_role("dialog").locator("p").inner_text()
                section.get_by_role("button",name="关闭全文").click()
            else:
                reader_text=section.locator(":scope > div > div").inner_text()
            results.append({"block":b,"readableText":reader_text,"expanded":folded})
        pixels=right.evaluate("""(right,{regions,width})=>{
            const original=right.closest('.page-pair').querySelector('.pdf-page > canvas');
            const bg=right.querySelector('.paper-background');
            const scale=bg.width/width;
            return regions.map(([x,y,w,h])=>{
                const area=[Math.ceil(x*scale),Math.ceil(y*scale),Math.floor(w*scale)-2,Math.floor(h*scale)-2];
                const a=original.getContext('2d').getImageData(...area).data;
                const b=bg.getContext('2d').getImageData(...area).data;
                let changed=0, ink=0;
                for(let i=0;i<a.length;i+=4){if(a[i]<250||a[i+1]<250||a[i+2]<250)ink++;
                    if(a[i]!==b[i]||a[i+1]!==b[i+1]||a[i+2]!==b[i+2])changed++;}
                const overlaid=[...right.querySelectorAll('section')].filter(s=>{
                    const box=s.style, l=parseFloat(box.left),t=parseFloat(box.top);
                    return l<x+w && t<y+h && l+parseFloat(box.width)>x && t+parseFloat(box.height)>y;
                }).map(s=>s.dataset.block);
                return {area,changed,ink,overlaid};
            });
        }""",{"regions":figure_regions(doc.pages[n-1]) if n!=1 else [],
              "width":float(doc.pages[n-1].cropbox.width)})
        save(out/f"visible-{n:02}.json",{"segments":results,"figurePixels":pixels})
        assert all(not v["changed"] and v["ink"] and not v["overlaid"] for v in pixels), pixels
    collect(pw,args.pdf.resolve(),args.desktop.resolve(),args.out.resolve(),configured_api=True,
            target_pages=[14,15,13,1,3],inspect=inspect)
    verify_responses(args.out)


def verify_responses(out):
    """Match every reader-facing segment to a successful request, including verbatim names."""
    rows=[json.loads(line) for line in (out/"translations.jsonl").read_text("utf8").splitlines()]
    evidence=[]
    for n in (1,3,13,14,15):
        snapshot=json.loads((out/f"visible-{n:02}.json").read_text("utf8"))
        ordered=[s["block"] for s in json.loads((out/f"page-{n:02}.json").read_text("utf8"))["segments"]]
        for seg in snapshot["segments"]:
            block=seg["block"]
            text=block["text"]
            names=block.get("names",[])
            originals=[]
            if names:
                def mask(match):
                    originals.append(match.group())
                    return f"[[F{len(originals)-1}]]"
                text=re.sub(r"(?<!\w)(?:"+"|".join(map(re.escape,names))+r")(?!\w)",mask,text)
            i=next(i for i,b in enumerate(ordered) if b["id"]==block["id"])
            previous=ordered[i-1]["text"] if i else ""
            following=ordered[i+1]["text"] if i+1<len(ordered) else ""
            matches=[r for r in rows if r["status"]==200 and r["input"]["text"]==text
                     and previous.endswith(r["input"]["context_before"]) and following.startswith(r["input"]["context_after"])]
            assert matches, text
            displayed="".join(seg["readableText"].split())
            for match in matches:
                response=match["output"]
                assert response["engine"]=="api" and not response["fallback_reason"]
                restored=block["marker"]+"".join(originals[v] if isinstance(v,int) else v for v in response["parts"])
                if "".join(restored.split())==displayed:
                    break
            else:
                raise AssertionError((text,displayed))
            assert re.search(r"[\u4e00-\u9fff]",displayed)
            if n==13 and block["role"]=="heading":
                assert text=="Attention Visualizations" and not match["input"]["context_before"] and not match["input"]["context_after"]
            evidence.append({"page":n,"role":block["role"],"source":block["text"],"marker":block["marker"],
                             "verbatim":originals,"request":match["input"],"response":response,
                             "reader":seg["readableText"],"openedFullText":seg["expanded"]})
    assert len(evidence)==9
    save(out/"request-to-reader.json",evidence)


def analyze(tab, pdf, numbers, scale):
    return tab.evaluate("""async ([data,numbers,scale])=>{
        const {openPdf}=await import('/src/services/pdfService.ts');
        const {analyzePage}=await import('/src/services/pageLayout.ts');
        const {TextLayer}=await import('/node_modules/.vite/deps/pdfjs-dist.js');
        const {doc}=await openPdf(Uint8Array.fromBase64(data).buffer);
        const result={};
        for(const n of numbers){
            const page=await doc.getPage(n), viewport=page.getViewport({scale});
            const canvas=document.createElement('canvas'),layer=document.createElement('div');
            canvas.width=Math.floor(viewport.width);canvas.height=Math.floor(viewport.height);
            await page.render({canvas,viewport,recordOperations:true}).promise;
            layer.className='textLayer';layer.style.setProperty('--total-scale-factor',String(scale));
            document.body.append(layer);
            await new TextLayer({textContentSource:await page.getTextContent(),container:layer,viewport}).render();
            result[n]=await analyzePage(doc,page,layer,canvas);
            layer.remove();
        }
        await doc.destroy();
        return result;
    }""", [base64.b64encode(pdf.read_bytes()).decode(), numbers, scale])


def check(pages):
    notes=[b for b in pages["1"]["blocks"] if b["role"]=="footnote"]
    assert [b["marker"] for b in notes]==["∗","†","‡"], notes
    assert notes[0]["text"].endswith("our research.")
    assert [b["text"] for b in notes[1:]]==["Work performed while at Google Brain.","Work performed while at Google Research."]
    assert any(b["text"].startswith("31st Conference") for b in pages["1"]["blocks"])
    title,=[b for b in pages["13"]["blocks"] if b["text"]=="Attention Visualizations"]
    assert not title["formulas"] and title["role"]=="heading"
    for n,fig in [(3,1),(13,3),(14,4),(15,5)]:
        page=pages[str(n)]
        caps=[b for b in page["blocks"] if b["role"]=="caption" and b["text"].startswith(f"Figure {fig}:")]
        assert len(caps)==1 and page["rotation"]==0, page
        if n>=14:
            assert len(page["blocks"])==1 and len(caps[0]["text"].splitlines())==3


def redraw(browser,args):
    """Render the archived desktop output with the project's single-page proof."""
    verify_responses(args.out)
    data=base64.b64encode(args.pdf.read_bytes()).decode()
    folder=args.out.parent/"redraw"
    folder.mkdir(exist_ok=True)
    for number in (1,3,13,14,15):
        page=browser.new_page(viewport={"width":1707,"height":1100},device_scale_factor=1.5)
        try:
            page.goto("http://127.0.0.1:5198")
            snap=json.loads((args.out/f"page-{number:02}.json").read_text("utf8"))
            results={}
            for seg in snap["segments"]:
                block=seg["block"]
                text=seg["display"]["text"]
                if block["marker"]:
                    text=text.removeprefix(block["marker"]+" ")
                for i,f in enumerate(block["formulas"]):
                    text=text.replace("["+f["label"]+"]",f"[[F{i}]]",1)
                results[block["id"]]={"source":block["text"],"text":text}
            page.evaluate("""async ([data,n,segments])=>(await import('/tests/layoutProof.tsx'))
                .proof(data,1.164,false,[],{pageNumber:n,segments})""",[data,number,results])
            page.locator("main").screenshot(path=folder/f"page-{number:02}.png")
            if number==1:
                for section in page.locator("[data-role=footnote]").all():
                    button=section.get_by_role("button",name="展开全文",exact=True)
                    if button.count():
                        button.click()
                        section.get_by_role("dialog").screenshot(path=folder/f"{section.get_attribute('data-block')}-full.png")
                        section.get_by_role("button",name="关闭全文").click()
        finally:
            page.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--desktop",type=Path)
    parser.add_argument("--redraw",action="store_true")
    args=parser.parse_args()
    if args.desktop:
        with sync_playwright() as pw:
            desktop_capture(pw,args)
        raise SystemExit(0)
    if args.redraw:
        with sync_playwright() as pw, pw.chromium.launch(executable_path=CHROME) as browser:
            redraw(browser,args)
        raise SystemExit(0)
    args.out.mkdir(exist_ok=True,parents=True)
    rotated=args.out/"rotated-cropped.pdf"
    writer=PdfWriter()
    page=writer.add_page(PdfReader(args.pdf).pages[13])
    page.rotate(90)
    page.cropbox.lower_left=(18,20)
    writer.write(rotated)
    with sync_playwright() as pw, pw.chromium.launch(executable_path=CHROME) as browser:
        tab=browser.new_page()
        def trace(route):
            response=route.fetch()
            source=response.text().replace("return !collision;", """if(collision)
                (window.collisions??=[]).push({block, obstacles:[...images,...keep,...blocks].filter(o=>o!==block&&overlaps(o,block))});
                return !collision;""")
            route.fulfill(response=response,body=source)
        tab.route("**/src/services/pageLayout.ts*",trace)
        tab.goto("http://127.0.0.1:5198")
        for scale in (1,2):
            pages=analyze(tab,args.pdf,[1,3,13,14,15],scale)
            path=args.out/f"layout-{scale}x.json"
            path.write_text(json.dumps(pages,ensure_ascii=False,indent=2),"utf-8")
            (args.out/f"collisions-{scale}x.json").write_text(json.dumps(tab.evaluate("window.collisions || []"),ensure_ascii=False,indent=2),"utf-8")
            check(pages)
            rotated_page=analyze(tab,rotated,[1],scale)["1"]
            (args.out/f"rotated-{scale}x.json").write_text(json.dumps(rotated_page,indent=2),"utf-8")
            assert rotated_page["rotation"]==90
            assert [b["text"] for b in rotated_page["blocks"]]==[b["text"] for b in pages["14"]["blocks"]]
