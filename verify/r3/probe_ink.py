"""Independent Poppler raster checks and isolated text-show masks. No edits to input PDF."""
from io import BytesIO
from math import floor, ceil
import subprocess
from PIL import Image
import numpy as np
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NumberObject
from run_manager import check
from trace_source import intersect


def intersection(a,b):
    return [op(i,j) for i,j,op in zip(a,b,[max,max,min,min])]


def pixels(box, scale, margin=0):
    return [int(f(x*scale))+off for f,x,off in zip((floor,floor,ceil,ceil),box,[-margin]*2+[margin]*2)]


def window(a,box):
    x,y,u,v=box
    return a[y:v,x:u]


def poppler(pdf,n,scale,box=None):
    cmd=["pdftoppm","-r",str(72*scale),"-f",str(n),"-l",str(n),"-singlefile"]
    if box:
        x,y,u,v=box
        cmd+=["-x",str(x),"-y",str(y),"-W",str(u-x),"-H",str(v-y)]
    buf=subprocess.check_output(cmd+["-"],input=pdf)
    return np.asarray(Image.open(BytesIO(buf))).min(2)


def measure(image,box,scale):
    x,y,u,v=pixels(box,scale)
    a=image[y:v,x:u]
    alt=[round(i*scale) for i in box]
    mask=a<255
    rows=mask.sum(1)
    col=mask.sum(0)
    return dict(px=[x,y,u,v],nonwhite=int(mask.sum()),ink245=int((a<245).sum()),
                nearestBox=alt,nearest=int((window(image,alt)<255).sum()),rowCounts=rows.tolist(),
                cols=np.flatnonzero(col).tolist(),blank=np.flatnonzero(rows==0).tolist(),
                rounding=[round(p/scale-q,6) for p,q in zip([x,y,u,v],box)])


def isolate(page,shows,crop,expected):
    # Each reviewed page uses only TJ for text, no custom rendering mode.
    # Tr=3 advances the text matrix without painting; suppress all non-text paints.
    writer=PdfWriter()
    p=writer.add_page(page)
    cs=p.get_contents()
    filtered=[]
    i=0
    for args,op in cs.operations:
        check(op not in (b"Tr",b"Tj",b"'",b'"',b"INLINE IMAGE"),"unsupported text or image operator")
        if op==b"Do":
            continue
        if op in (b"S",b"s",b"B",b"b",b"f",b"F",b"f*",b"b*",b"B*"):
            op=b"n"
        if op==b"TJ":
            i+=1
            filtered.append(([NumberObject(0 if i in shows else 3)],b"Tr"))
        filtered.append((args,op))
    check(i==expected and shows and max(shows)<=i,"text-show identity")
    cs.operations=filtered
    p.replace_contents(cs)
    buf=BytesIO()
    writer.write(buf)
    return poppler(buf.getvalue(),1,6,crop)<255


def bounds(mask):
    yy,xx=np.where(mask)
    if not len(yy):return None
    return [int(xx.min()),int(yy.min()),int(xx.max()+1),int(yy.max()+1)]


def masks(page,scene,objects,glyphs,expected):
    lines={l["id"]:l for l in scene["lines"]}
    runs={l["id"]:l for l in scene["glyphs"]}
    displays={e["id"]:e for e in scene["displays"]}
    present={}
    for o in objects:
        key=o.get("source")
        lids=o.get("lines") or (displays[key]["lines"] if key in displays else [key])
        parts=[runs[g] for lid in lids for g in lines[lid]["runs"]]
        # Join PDFMiner glyphs by baseline, horizontal advance and the production run.
        def belongs(g):
            return any(abs(r["base"]-g["base"])<.08 and
                       r["x"]-.08<=(g["box"][0]+g["box"][2])/2<=r["x"]+r["w"]+.08 for r in parts)
        matched=[g for g in glyphs if belongs(g)]
        shows=sorted({g["show"] for g in matched})
        missing=[g['id'] for g in glyphs if g["show"] in shows and g not in matched and g['raw'].strip()]
        uncovered=[r["id"] for r in parts if not any(abs(r["base"]-g["base"])<.08 and
            r["x"]-.08<=(g["box"][0]+g["box"][2])/2<=r["x"]+r["w"]+.08 for g in matched)]
        check(not missing and not uncovered,"ambiguous mask "+str([o["id"],missing,uncovered])[:140])
        crop=pixels(o["box"],6,144)
        m=isolate(page,shows,crop,expected)
        rect=bounds(m)
        check(rect and min(rect[:2])>0 and rect[2]<m.shape[1] and rect[3]<m.shape[0],"clipped mask "+str([o["id"],rect,m.shape]))
        o["textInk432"]=dict(shows=shows,box=[(p+d)/6 for p,d in zip(rect,crop[:2]*2)],
                             glyphs=[g["id"] for g in matched],pixels=int(m.sum()))
        present[o["id"]]=(crop,m)
    return present


def extract(mask,crop):
    origin,data=mask
    out=np.zeros((crop[3]-crop[1],crop[2]-crop[0]),bool)
    inside=intersection(origin,crop)
    if min(intersect(origin,crop))>0:
        def offset(q):return [p-d for p,d in zip(inside,q[:2]*2)]
        window(out,offset(crop))[:]=window(data,offset(origin))
    return out


def analyze(pdf,scene,source,glyphs,show_count,ratio):
    n=scene["page"]
    items=scene["images"]+scene["keep"]+scene["nodes"]
    objects={o["id"]:o for o in items}
    edges=scene["edges"]
    if not edges:return
    raw=pdf.read_bytes()
    archive=np.asarray(Image.open(source)).min(2)
    pics={2:poppler(raw,n,2),3:archive,6:poppler(raw,n,6)}
    check(np.array_equal(archive,poppler(raw,n,3)),"archived 216 dpi raster differs")
    selected=sorted({e[k] for e in edges for k in ["block","other"]} |
                    {x for a in scene["nodes"] if not a["accepted"] for x in a["nearErase"]})
    isolated=masks(PdfReader(BytesIO(raw)).pages[n-1],scene,[objects[k] for k in selected],
                   [g for g in glyphs if g["page"]==n],show_count)
    for a in scene["nodes"]:
        if a["accepted"]:continue
        a["eraseOnly"]={}
        x,y,u,v=a["paddedErase"]
        for k in set(a["nearErase"])-set(a["intersections"]):
            offset,mask=isolated[k]
            ys,xs=np.where(mask)
            xs=(xs+offset[0]+.5)/6
            ys=(ys+offset[1]+.5)/6
            a["eraseOnly"][k]=int(((xs>=x)&(xs<u)&(ys>=y)&(ys<v)).sum())
    for edge in edges:
        a,b=objects[edge["block"]],objects[edge["other"]]
        check(set(a["textInk432"]["shows"]).isdisjoint(b["textInk432"]["shows"]),"shared text-show")
        box=edge["intersection"]
        edge["raster"]={str(72*s):measure(image,box,s) for s,image in pics.items()}
        crop=pixels(box,6)
        left,right=[extract(isolated[o["id"]],crop) for o in [a,b]]
        ref=window(pics[6],crop)<255
        shared=int((left&right).sum())
        pad=pixels(box,6,24)
        surrounding=window(pics[6],pad)<255
        # Blank rows in the contact strip with 4pt extra above and below, within common x.
        free=np.flatnonzero(~surrounding[:,24:-24].any(1))
        blanks=[round((y+pad[1]+.5)/6,4) for y in free]
        erase=a["paddedErase"]
        yy,xx=np.where(isolated[b["id"]][1])
        x=(xx+isolated[b["id"]][0][0]+.5)/6
        y=(yy+isolated[b["id"]][0][1]+.5)/6
        threat=int(((x>=erase[0])&(x<erase[2])&(y>=erase[1])&(y<erase[3])).sum())
        # Check the entire two text masks including overhangs, not just nominal rectangles.
        band=pixels(box,6,84)
        band[0],band[2]=crop[0],crop[2]
        ma,mb=[extract(isolated[o["id"]],band) for o in (a,b)]
        union=intersection(isolated[a["id"]][0],isolated[b["id"]][0])
        full=int((extract(isolated[a["id"]],union)&extract(isolated[b["id"]],union)).sum())
        ra,rb=[np.flatnonzero(mask.any(1)) for mask in (ma,mb)]
        split=[]
        if ra.size and rb.size:
            top,bottom=sorted([ra,rb],key=lambda q:q[0])
            all_rows=window(pics[6],band).min(1)
            split=[round((i+band[1]+.5)/6,4) for i in range(top[-1]+1,bottom[0]) if all_rows[i]==255]
        def spans(m):
            result=[]
            for j,row in enumerate(m):
                pairs=np.flatnonzero(np.diff(np.r_[0,row,0])).reshape(-1,2)
                result.extend([[j,int(x),int(y)] for x,y in pairs])
            return result
        edge['contactMasks']=[spans(left),spans(right)]
        edge["separation"]=dict(a=int(left.sum()),b=int(right.sum()),shared=shared,
            fullShared=full,separatorRows=split,localSupport=[bool(ra.size),bool(rb.size)],
            unassigned=int((ref&~(left|right)).sum()),outside=int(((left|right)&~ref).sum()),
            blankCenters=blanks,otherInsideHypotheticalErase=threat,
            availableSpaceOverlap=list(intersect(a["space"],b["box"])),
            verticalInkGap=max(b["textInk432"]["box"][1]-a["textInk432"]["box"][3],
                               a["textInk432"]["box"][1]-b["textInk432"]["box"][3]))

