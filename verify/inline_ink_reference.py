"""Independent PDF control: hide only the preceding text row, preserving advances and all formula operators."""
import argparse
from pathlib import Path
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import NumberObject


def generate(pdf,out,gradcam=False):
    doc=PdfReader(pdf)
    writer=PdfWriter()
    for n,original in enumerate(doc.pages,1):
        page=writer.add_page(original)
        # Transcribed PDF baselines, measured from the top of the source page.
        bands=({4:[(576.8,577.1),(597.6,597.9),(601.2,601.5)]} if gradcam else
               {4:[(387.9,390),(708.4,708.9)],5:[(708.8,709.3)]}).get(n)
        if not bands: continue
        stream=page.get_contents()
        ct=Transformation()
        stack=[]
        tx=ty=0
        operations=[]
        count=0
        for args,op in stream.operations:
            if op==b'q':stack.append(ct)
            if op==b'Q':ct=stack.pop()
            if op==b'cm':ct=Transformation(tuple(map(float,args))).transform(ct)
            if op==b'BT':tx=ty=0
            if op==b'Tm':tx,ty=map(float,args[4:6])
            if op in (b'Td',b'TD'):tx+=float(args[0]);ty+=float(args[1])
            y=float(page.mediabox.top)-ct.apply_on((tx,ty))[1]
            hide=op in (b'Tj',b'TJ') and any(lo<=y<=hi for lo,hi in bands)
            if hide:
                operations.append(([NumberObject(3)],b'Tr'))
                count+=1
            operations.append((args,op))
            if hide: operations.append(([NumberObject(0)],b'Tr'))
        assert count>=4 if gradcam else count==(12 if n==4 else 1),(n,count)
        stream.operations=operations
        page.replace_contents(stream)
    writer.write(out)


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('pdf',type=Path)
    ap.add_argument('out',type=Path)
    args=ap.parse_args()
    generate(args.pdf,args.out)
