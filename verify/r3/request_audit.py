"""Payload verifier shared by strict reproduction and source-relative comparison.
Indices into strings are Unicode code points, lengths at the JS transport boundary are UTF-16.
"""
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import re
import subprocess
import unicodedata

TOKEN=re.compile(r"\[\[F(\d+)\]\]")
DEFAULT=dict(sendContext=True,contextChars=400,translationEngine="api",max_selected_chars=8000,max_text_chars=12000)


def units(t):
    return len(t.encode('utf-16-le','surrogatepass'))//2


def cut(t,n,tail=False):
    if not n:return ""
    b=t.encode('utf-16-le','surrogatepass')
    return (b[-2*n:] if tail else b[:2*n]).decode('utf-16-le','surrogatepass')


def hash_value(o):
    return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def protect(block):
    text=block["text"]
    formulas=block.get("formulas",[])
    if [int(x) for x in TOKEN.findall(text)]!=list(range(len(formulas))):
        raise ValueError("source placeholder order")
    edits=[]
    if block.get('names'):
        # Production uses Unicode Letter/Number boundaries (underscore is not a letter).
        pattern=re.compile('|'.join(map(re.escape,block['names'])))
        for m in pattern.finditer(text):
            if (m.start() and text[m.start()-1].isalnum()) or (m.end()<len(text) and text[m.end()].isalnum()):continue
            edits.append((m.start(),m.end(),'[[F%d]]'%(len(formulas)+len(edits)),m[0]))
    out=''
    pos=0
    mapping=[]
    literals=[]
    for i,j,token,value in edits:
        out+=text[pos:i]
        mapping.extend((k,k+1) for k in range(pos,i))
        literals.append(dict(kind='name',token=token,value=value,source=[i,j],protected=[len(out),len(out)+len(token)]))
        mapping.extend([(i,j)]*len(token))
        out+=token
        pos=j
    out+=text[pos:]
    mapping.extend((k,k+1) for k in range(pos,len(text)))
    for m in TOKEN.finditer(out):
        k=int(m[1])
        if k<len(formulas):
            literals.append(dict(kind='formula',token=m[0],value=formulas[k]["label"],
                source=[mapping[m.start()][0],mapping[m.end()-1][1]],protected=list(m.span())))
    return out,mapping,literals


@lru_cache(maxsize=32)
def sentences(text):
    # Match the producer's Intl boundary service. No file, shell expansion or model.
    js="""const s=JSON.parse(require('fs').readFileSync(0,'utf8'));
    process.stdout.write(JSON.stringify(Array.from(new Intl.Segmenter('en',{granularity:'sentence'}).segment(s),a=>a.segment)))"""
    return json.loads(subprocess.check_output(["node","-e",js],input=json.dumps(text).encode()))


def slices(text,limit):
    if not text.strip():raise ValueError('empty source')
    if units(text)<=limit:return [(0,len(text))]
    groups=[]
    a=b=0
    for s in sentences(text):
        if units(s.strip())>limit:raise ValueError("sentence exceeds limit")
        if units(text[a:b])+units(s)>limit:
            groups.append((a,b))
            a=b
        b+=len(s)
    groups.append((a,b))
    result=[]
    for a,b in groups:
        value=text[a:b]
        if not value.strip():raise ValueError("empty chunk")
        result.append((a+len(value)-len(value.lstrip()),a+len(value.rstrip())))
    return result


def plan(blocks,i,settings):
    b=blocks[i]
    prefs=DEFAULT|settings
    n=prefs['contextChars'] if prefs["translationEngine"]=="api" and prefs["sendContext"] and not b.get("omitContext") else 0
    before=cut(blocks[i-1]["text"],n,True) if i else ''
    after=cut(blocks[i+1]["text"],n) if i+1<len(blocks) else ''
    limit=min(prefs['max_selected_chars'],prefs['max_text_chars']-units(before)-units(after))
    protected,mapping,tokens=protect(b)
    spans=slices(protected,limit)
    chunks=[dict(index=k,protected=[a,c],source=[mapping[a][0],mapping[c-1][1]],text=protected[a:c])
            for k,(a,c) in enumerate(spans)]
    return dict(id=b['id'],source=b['text'],protected=protected,tokens=tokens,chunks=chunks,limit=limit,
        context_before=before,context_after=after,neighbors=[blocks[i-1]['id'] if i else None,
        blocks[i+1]['id'] if i+1<len(blocks) else None],contextLimit=n)


def differences(expected,actual,field):
    if not isinstance(actual,str):return [dict(field=field,kind="missing")]
    return [dict(field=field,kind=op,expectedRange=[i,j],actualRange=[k,l],expected=expected[i:j],actual=actual[k:l])
        for op,i,j,k,l in SequenceMatcher(None,expected,actual,autojunk=False).get_opcodes() if op!="equal"]


def normalize(text,steps):
    if not isinstance(text,str):return text
    for step in steps:
        if step=="NFC":text=unicodedata.normalize("NFC",text)
        elif step=="CRLF":text=text.replace("\r\n","\n")
        else:raise ValueError('unsupported normalization')
    return text


def cache_key(identity,p,settings):
    return hash_value([identity,p['id'],p["source"],p["protected"],p['context_before'],p['context_after'],settings])


def audit_requests(blocks,tasks,settings=None,cache=None,identity=None):
    settings=settings or {}
    cache=cache or {}
    steps=settings.get("normalizations",[])
    ids=[b["id"] for b in blocks]
    if len(set(ids))!=len(ids):raise ValueError("duplicate accepted id")
    byid=defaultdict(list)
    errors=[]
    for n,t in enumerate(tasks):
        byid[t.get("id")].append((n,t))
    for key in byid.keys()-set(ids):
        errors.append(dict(id=key,kind="foreign task"))
    for key in cache.keys()-set(ids):
        errors.append(dict(id=key,kind="foreign cache"))
    sequence=list(dict.fromkeys(t.get('id') for t in tasks))
    if sequence!=[k for k in ids if k not in cache]:
        errors.append(dict(kind="task order or presence",actual=sequence))
    reports=[]
    for i,b in enumerate(blocks):
        p=plan(blocks,i,settings)
        key=p["id"]
        problems=[]
        seen=set()
        attempts=defaultdict(list)
        p.update(rows=[],problems=problems,delivery="payload")
        if key in cache:
            entry=cache[key]
            p['delivery']='cache'
            if not identity or entry.get("key")!=cache_key(identity,p,settings) or not entry.get('text','').strip() or (
                sorted(TOKEN.findall(entry.get("text","")))!=sorted(TOKEN.findall(b['text']))):
                problems.append(dict(kind="cache identity or value"))
            if byid[key]:problems.append(dict(kind='cache plus send'))
        last=-1
        for ordinal,(row,task) in enumerate(byid[key]):
            idx=task.get('chunk',ordinal)
            a=task.get('attempt',0)
            if not isinstance(idx,int) or not (0<=idx<len(p['chunks'])):
                problems.append(dict(kind="unexpected chunk or duplicate",row=row))
                continue
            if idx<last or idx>last+1 or a!=len(attempts[idx]) or (a and attempts[idx][-1] not in ['rate_limited','retryable']):
                problems.append(dict(kind="chunk or attempt order",row=row))
            attempts[idx].append(task.get('status'))
            last=idx
            seen.add(idx)
            part=p['chunks'][idx]
            body=task.get('payload') or {}
            p['rows'].append(dict(row=row,chunk=idx,attempt=a,actual=body.get("text"),
                 before=body.get('context_before'),after=body.get('context_after')))
            if body.get("protect_formulas") is not True or body.get("engine")!=settings.get("translationEngine","api") or body.get("source")!="pdf":
                problems.append(dict(kind="request contract",row=row))
            for field in ['text','context_before','context_after']:
                expected=part['text'] if field=='text' else p[field]
                actual=body.get(field)
                if normalize(expected,steps)==normalize(actual,steps):continue
                for diff in differences(expected,actual,field):
                    diff.update(row=row,chunk=idx)
                    if field=='text' and 'expectedRange' in diff:
                        diff['protectedRange']=[v+part["protected"][0] for v in diff['expectedRange']]
                    problems.append(diff)
        if key not in cache and len(seen)!=len(p['chunks']):
            problems.append(dict(kind="missing chunks",missing=sorted(set(range(len(p['chunks'])))-seen)))
        p["valid"]=not problems
        if problems:errors.append(dict(id=key,problems=problems))
        reports.append(p)
    return dict(valid=not errors,errors=errors,requests=reports)


def strict_requests(d):
    result=audit_requests(d["layout"]["blocks"],d["tasks"])
    if not result["valid"]:
        raise ValueError("request body, context or order mismatch")
    return result
