"""Coverage ledger indexed only by the frozen PDF and (region, normalized offset)."""
from collections import Counter,defaultdict
from functools import lru_cache
import json
import re
from baseline import read
from run_manager import check
from trace_source import align,rect,expand,intervals,sources,canonical,in_box
from request_audit import audit_requests,hash_value,protect

STAGES=['extracted','candidate','accepted','body','acquired','nonempty','readable','direct']
IGNORE=['页码','纯链接脚注','参考文献','表格','图片','作者信息']


def pack(keys):
    groups=defaultdict(list)
    for k,i in sorted(keys):groups[k].append(i)
    return {k:intervals(v) for k,v in groups.items()}


def unpack(ranges):
    return {(k,i) for k,spans in ranges.items() for i in expand(spans)}


class Source:
    def __init__(self,ann,base):
        self.ref,m=sources(ann,base)
        self.fingerprint=read(base/'source/document.json')['pdf_sha256']
        self.version=read(ann/'baseline.json')['version']
        self.main=unpack({k:x['main_ranges'] for k,x in m.items()})
        self.lang=unpack({k:x['language_ranges'] for k,x in m.items()})
        self.paras=defaultdict(set)
        self.pages=defaultdict(set)
        self.local=defaultdict(list)
        for r in self.ref.values():
            if 'parent' not in r:self.local[r['page']].append(r)
        for k,i in self.main:
            self.paras[self.ref[k]['paragraph']].add((k,i))
            self.pages[self.ref[k]['page']].add((k,i))
        check(self.lang<=self.main and None not in self.paras,'denominator mismatch')
        self.cache={}

    def mapped(self,n,box,text):
        ident=(n,tuple(box),text)
        if ident not in self.cache:
            hits,_,_=align(self.local[n],box,text)
            self.cache[ident]=unpack({k:intervals(v) for k,v in hits.items()})&self.main
        return self.cache[ident]

    def identities(self,pts):
        return sorted({self.ref[k]['paragraph'] for k,i in pts})

    def glyph_map(self,d):
        n=d['page']
        raw={x['id']:x for x in d['raw']}
        runs={g['id']:g for g in d['glyphs']}
        origins={}
        for g in runs.values():
            x=raw[g['source']]
            a,b=g['range']
            value=x['str'].encode('utf-16-le')[a*2:b*2].decode('utf-16-le')
            check(value==g['str'] and g['id'] in x['runs'],"raw run provenance")
            origins[g['id']]=self.mapped(n,rect(g),value)
        # Joint decoding of a combining accent split across runs is allowed only on
        # an identified editorial correction. Use the full line and run centers together.
        for l in d['lines']:
            text=' '.join(runs[k]['str'] for k in l['runs']).strip()
            check(l['raw']==text,"line provenance")
            if any(re.search(r"\s*".join(map(re.escape,x)),text)
                   for x in self.local[n][0].get('corrections',{})):
                missing=self.mapped(n,l['box'],text)-set().union(*(origins[k] for k in l['runs']))
                for rid,i in missing:
                    choices=[k for k in l['runs'] if in_box(rect(runs[k]),self.ref[rid]['points'][i])]
                    if len(choices)>1:
                        # An overprinted accent and its base letter share the same center.
                        raw=''.join(runs[k]['str'] for k in choices)
                        fixes=self.ref[rid]["corrections"]
                        if any(k in raw and v==self.ref[rid]["text"][i] for k,v in fixes.items()):
                            choices=choices[-1:]
                    if len(choices)==1:origins[choices[0]]=origins[choices[0]]|{(rid,i)}
        return runs,origins


def reconstruct(z,lines,runs,origins):
    # Rebuild the emitted text from the ordered source runs. Never derive a task's
    # expected body from the observed network payload or an old block identifier.
    grouped={g:i for i,f in enumerate(z['formulas']) for g in f['members']}
    check(len(grouped)==sum(len(f["members"]) for f in z['formulas']),"duplicate formula member")
    out=''
    tracks=[]
    formulas=[]
    for j,lid in enumerate(z["lines"]):
        line=lines[lid]
        if j:out+='\n'
        seq=line["runs"]
        i=0
        while i<len(seq):
            g=seq[i]
            if not i and not j and z['marker']:
                check(z['marker']==runs[g]['str'],'marker mismatch')
                i+=1
                continue
            if g in grouped:
                k=grouped[g]
                f=z['formulas'][k]
                ids=f["members"]
                check(k==len(formulas) and ids==seq[i:i+len(ids)] and
                    ''.join(runs[x]['str'] for x in ids)==f["label"],'formula provenance')
                token=f"[[F{k}]]"
                formulas.append(k)
            else:
                ids=[g]
                token=runs[g]['str']
            if i and not out.endswith('\n') and out and token[0] not in '.,;)':out+=' '
            start=len(out)
            out+=token
            points=set().union(*(origins[x] for x in ids))
            tracks.append(dict(line=lid,runs=ids,raw=[runs[x]["source"] for x in ids],
                span=[start,len(out)],ranges=pack(points),formula=g in grouped))
            i+=len(ids)
    check(len(formulas)==len(z['formulas']) and out==z['text'],'candidate text provenance '+z['id'])
    return tracks


def kind(source,keys):
    return {source.ref[k]['type'] for k,i in keys}


def display_checks(text,displays):
    at=0
    for row in displays:
        if row['range']!=[at,at+len(row['text'])] or text[at:at+len(row['text'])]!=row['text']:return False
        at+=len(row['text'])
    return at==len(text)


def read_gate(proof):
    required=['semantic','mapping','facts','unobstructed','complete','stable']
    base=all(proof.get(k) is True for k in required)
    direct=base and proof.get('direct') is True
    expanded=all(proof.get(k) is True for k in ['visibleButton','click','safeButton','expandedComplete',
                  'noDuplicate','positionRestored','lastResort'])
    return bool(base and (direct or expanded)),direct


def inversions(source, sequence):
    """Physical regions can interleave. Only compare offsets within one logical paragraph."""
    last={}
    seen=set()
    for block in sequence:
        for track in block['tracks']:
            # Each run is already aligned monotonically against independent glyph
            # centers. A protected formula is atomic, even for superscripts.
            for region,spans in sorted(track['ranges'].items(),key=lambda x:(
                    source.ref[x[0]]['page'],source.ref[x[0]]['order'])):
                identity=(region,tuple(map(tuple,spans)))
                if identity in seen:continue  # separately classified as duplicate
                seen.add(identity)
                r=source.ref[region]
                key=r['paragraph']
                pos=(r['page'],r['order'])
                before=last.get(key)
                if before and before[0]>pos+(spans[0][0],):
                    yield (before[1],block['id']),unpack(before[2])|unpack(track['ranges'])
                last[key]=(pos+(spans[-1][1],),block['id'],track['ranges'])


def evaluate(source,scenes,settings=None,results=None):
    settings=settings or {}
    results=results or {}
    data={s:set() for s in STAGES}
    data.update(duplicate=set(),wrong=set(),invalid=set(),placeholder=set(),cache=set(),mock=set(),failed=set(),
                intercepted=set(),fallback=set(),normal=set(),missing=set(),suspect=set(),simulatedOmission=set())
    blocks=[]
    requests=[]
    errors=[]
    issues=[]
    records={}
    def issue(code,pts,ids,state="待复核"):
        issues.append(dict(kind=code,ranges=pack(pts),paragraphs=source.identities(pts),ids=ids,state=state))
    check(sorted(d['page'] for d in scenes)==sorted(source.local),'incomplete page set')
    for d in scenes:
        n=d['page']
        runs,origins=source.glyph_map(d)
        data["extracted"].update(*origins.values())
        lines={l["id"]:l for l in d['lines']}
        accepted=d['layout']['blocks']
        live={b['id']:b for b in accepted}
        check([z["id"] for z in d["nodes"] if z.get("accepted")]==[b['id'] for b in accepted],
              "accepted or order mismatch")
        audit=audit_requests(accepted,d['tasks'],settings,d.get('cache'),[source.fingerprint,n])
        errors.extend(audit['errors'])
        for z in d['nodes']:
            key=z['id']
            check(key not in records,"duplicate node id")
            tracks=reconstruct(z,lines,runs,origins)
            pts=set().union(*(unpack(t['ranges']) for t in tracks))
            counts=Counter(pt for t in tracks for pt in unpack(t['ranges']))
            repeats={pt for pt,num in counts.items() if num>1}
            if repeats:
                issue('块内重复来源',repeats,[key],'待核对技术重叠')
                if key in live:data["duplicate"]|=repeats
            data["candidate"]|=pts
            pids=source.identities(pts)
            obj=dict(id=key,page=n,role=z["role"],text=z["text"],ranges=pack(pts),paragraphs=pids,
                     tracks=tracks,accepted=key in live,semantic=z.get("semanticGroup",key))
            records[key]=obj
            blocks.append(obj)
            if len(pids)>1:issue("跨段合并",pts,[key],"边界不一致")
            types=kind(source,pts)
            if "图表题注" in types and types-{"图表题注"}:issue("题注与正文混合",pts,[key])
            if ('图表题注' in types)!=(z['role']=='caption'):issue("题注角色错配",pts,[key],"标注不一致")
            if key not in live:continue
            ref=live[key]
            check(ref['text']==obj['text'] and ref['role']==obj['role'] and
                  [f['label'] for f in ref['formulas']]==[f['label'] for f in z['formulas']],
                  'accepted body or formula drift')
            data['accepted']|=pts
        for p in audit['requests']:
            obj=records[p["id"]]
            pts=unpack(obj["ranges"])
            p.update(page=n,ranges=obj["ranges"],paragraphs=obj['paragraphs'],
                     contextParagraphs=[records[x]["paragraphs"] if x else [] for x in p["neighbors"]])
            _,mapping,_=protect(live[p['id']])
            for diff in p["problems"]:
                field=diff.get("field")
                if field in ("context_before","context_after"):
                    diff["neighbor"]=p["neighbors"][0 if field=="context_before" else 1]
                if diff.get("protectedRange"):
                    lo,hi=diff["protectedRange"]
                    affected=mapping[lo:hi] or mapping[max(0,lo-1):lo+1]
                    if affected:
                        x,y=affected[0][0],affected[-1][1]
                        diff['sourceSpan']=[x,y]
                        diff['originTracks']=[t for t in obj['tracks'] if t['span'][0]<y and t['span'][1]>x]
            for tok in p["tokens"]:
                lo,hi=tok["source"]
                tok["originTracks"]=[i for i,t in enumerate(obj['tracks']) if t['span'][0]<hi and t['span'][1]>lo]
            for chunk in p['chunks']:
                lo,hi=chunk['source']
                chunk['tracks']=[dict(track=i,intersection=[max(lo,t['span'][0]),min(hi,t['span'][1])])
                    for i,t in enumerate(obj["tracks"]) if t['span'][0]<hi and t['span'][1]>lo]
            requests.append(p)
            if not p['valid']:
                data['invalid']|=pts
                issue("请求内容不符",pts,[p['id']],"未通过")
                continue
            if p["delivery"]=="cache":
                data["cache"]|=pts
                data["acquired"]|=pts
                data["nonempty"]|=pts
                continue
            overlap=pts&data["body"]
            if overlap:
                data["duplicate"]|=overlap
                issue("重复请求原文",overlap,[p["id"]],"重复")
            data["body"]|=pts
            for t in obj['tracks']:
                if t["formula"]:data["placeholder"]|=unpack(t['ranges'])
            rec=results.get(p["id"])
            if not rec:
                data["missing"]|=pts
                continue
            if rec.get("requestDigest")!=hash_value(p['rows']) or rec.get("source")!=p["id"]:
                data["wrong"]|=pts
                issue("响应对应异常",pts,[p["id"]],"未通过")
                continue
            category=rec["kind"]
            check(category in ("mock","normal","fallback","failed","intercepted","missing"),'unexpected response')
            data[category]|=pts
            if category in ("normal","fallback"):
                data["acquired"]|=pts
                if rec.get("text","").strip():data['nonempty']|=pts
            if rec.get("displays") is not None and not display_checks(rec["text"],rec["displays"]):
                data["wrong"]|=pts
                issue("显示分配不完整",pts,[p['id']],"未通过")
            if rec.get('required') and any(token not in rec["text"] for token in rec['required']):
                data["simulatedOmission"]|=pts
                issue('模拟返回缺少必要内容',pts,[p['id']],"模拟失败")
            if category in ("normal","fallback") and rec.get("text","").strip() and not pts&data["wrong"]:
                good,direct=read_gate(rec.get("review",{}))
                if good:data["readable"]|=pts
                if direct:data["direct"]|=pts
    # audit_requests checks the actual ordered chunks, tokens and context against
    # each reconstructed candidate. Check both streams against the frozen order.
    for stage,seq in [('候选',blocks),('任务',[records[p['id']] for p in requests if p['valid']])]:
        for ids,affected in inversions(source,seq):
            issue(stage+'段内逆序',affected,list(ids),'未通过')
            data['wrong']|=affected
            data['body']-=affected
            for name in ('acquired','nonempty','direct','readable'):data[name]-=affected
            errors.append(dict(kind='source-order',stage=stage,ids=ids,ranges=pack(affected)))
    for pid,pts in sorted(source.paras.items()):
        related=[b for b in blocks if pid in b["paragraphs"]]
        semantics={b["semantic"] for b in related}
        types=kind(source,pts)
        if len(semantics)>1:
            desc=("多行标题拆分" if "主标题" in types else "题注拆分" if "图表题注" in types else
                  "跨页语义连续性" if len({source.ref[r]['page'] for r,i in pts})>1 else "同段多候选")
            issue(desc,pts,[b["id"] for b in related],"几何证据，语义待核")
            data["suspect"]|=pts
        if len({source.ref[k]['page'] for k,i in pts})>1:
            continuity=pts-data["body"]-data["cache"]
            if continuity:issue('跨页正文范围中断',continuity,[b['id'] for b in related],'范围缺失')
        gap=pts-data['candidate']
        if gap:issue("脚注候选遗漏" if "解释性脚注" in types else "题注候选遗漏" if "图表题注" in types else
            "正文或公式说明候选遗漏",gap,[],"未进候选")
        rejected=(pts&data['candidate'])-data['accepted']
        if rejected:issue("候选未接纳",rejected,[b['id'] for b in related if not b['accepted']],"已排除")
    return dict(data=data,blocks=blocks,requests=requests,errors=errors,issues=issues)

