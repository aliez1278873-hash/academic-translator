"""Compare normalized source unions. Neither candidate IDs nor historical counts are keys."""
from collections import defaultdict
from trace_source import intersect
from request_audit import hash_value
from stage_coverage import pack,unpack,STAGES,kind
from run_manager import check


def spatial(source,scenes,ledger):
    records={z["id"]:z for z in ledger["blocks"]}
    edges={}
    protection={}
    for d in scenes:
        n=d['page']
        for z in d['nodes']:
            a=records[z['id']]
            for o in d['nodes']+d['keep']+d['images']:
                if z is o or min(intersect(z['box'],o["box"]))<=0:continue
                other=records.get(o['id'])
                if other:
                    target=other['ranges']
                else:
                    target=sorted(k for k,r in source.ref.items() if r['page']==n and
                                  any(min(intersect(b,o["box"]))>0 for b in r["boxes"]))
                # Prefer stable source; differentiate distinct protected fragments by content.
                dest=dict(target=target)
                if not other:
                    dest.update(text=o.get("text"),kind=o.get("reason",o.get("kind")))
                sig=hash_value([n,a['ranges'],dest])
                edges[sig]=dict(page=n,fromId=z["id"],toId=o["id"],source=a['ranges'],obstacle=dest)
        for k,r in source.ref.items():
            if r["page"]!=n or r['type'] not in ["脚注标号","行内公式","独立公式","表格","图片"]:continue
            candidates={
                "image":d['images'],"table":d['tables'],"display":d['displays'],
                "keep":d['keep'],"formula":[f for z in d['nodes'] for f in z['formulas']],
                "marker":[z for z in d["nodes"] if z.get("marker")==r["text"]]}
            contacts={}
            for tag,objs in candidates.items():
                matched=[o for o in objs if any(min(intersect(q,o["box"]))>0 for q in r['boxes'])]
                if matched:
                    contacts[tag]=sorted((o.get('label',''),[round(x,4) for x in o["box"]]) for o in matched)
            protection[k]=dict(page=n,kind=r["type"],contacts=contacts)
    return edges,protection


def snapshot(src,scenes,ledger,identity,safety=None):
    edges,protection=spatial(src,scenes,ledger)
    return dict(id=identity,pdf=src.fingerprint,version=src.version,domain=hash_value(pack(src.main)),
        stages={k:pack(v) for k,v in ledger["data"].items()},edges=edges,protection=protection,
        blocks=[{k:v for k,v in o.items() if k!='tracks'} for o in ledger['blocks']],
        issues=ledger['issues'],requestsValid=not ledger["errors"],safety=safety)


def compare(src,base,test):
    check(base["id"]!=test["id"],"same run")
    check(base["pdf"]==test["pdf"]==src.fingerprint and base['version']==test['version']==src.version and
          base['domain']==test['domain']==hash_value(pack(src.main)),'source or PDF mismatch')
    a,b=({k:unpack(v) for k,v in q['stages'].items()} for q in [base,test])
    check(all(x<=src.main for x in [*a.values(),*b.values()]),'out of domain')
    changes=[]
    def add(tag,pts,**extra):
        if not pts and not extra:return
        changes.append(dict(kind=tag,count=len(pts),ranges=pack(pts),paragraphs=src.identities(pts),
                            pages=sorted({src.ref[k]['page'] for k,i in pts}),**extra))
    before=a['body']
    after=b['body']
    # A cache hit has no outbound body. It is neither a fresh send nor new omission.
    gained=after-before-a['cache']
    lost=before-after-b['cache']
    add('改由缓存提供',b['cache']-a['cache'])
    add('由缓存改为请求',a['cache']&after)
    add('缓存来源丢失',a['cache']-b['cache']-after)
    add('新增结果失败',a['acquired']&b['failed'])
    add('结果变为缺证',a['acquired']-b['acquired']-b['failed'])
    stages={}
    for stage in STAGES:
        if stage in ('readable','direct','acquired','nonempty') and not a[stage] and not b[stage]:
            stages[stage]=None
        else:
            stages[stage]=dict(before=len(a[stage]),after=len(b[stage]),added=pack(b[stage]-a[stage]),lost=pack(a[stage]-b[stage]))
    add('恢复任务正文',gained)
    add('新增遗漏',lost)
    add('新增重复',b["duplicate"]-a["duplicate"])
    add('内容校验失败',b["invalid"]|b["wrong"])
    add('返回内容缺失',b["simulatedOmission"])
    add('失败后获得结果',a['failed']&b["acquired"])
    add('结果证据不足',a["failed"]-b["acquired"]-b["failed"])
    for name,lhs,rhs in [('新增相交',test,base),('消失相交',base,test)]:
        for sig in sorted(lhs["edges"].keys()-rhs["edges"].keys()):
            edge=lhs["edges"][sig]
            add(name,unpack(edge['source']),edge=edge)
    for key in sorted(base["protection"]):
        l=base["protection"][key]
        r=test['protection'].get(key)
        if l!=r:
            obj=src.ref[key]
            pts={(obj.get("parent"),i) for i in range(*obj.get('range',[0,0]))}&src.main
            add('保护关系变化',pts,protectedId=key,page=obj['page'],before=l,after=r)
    def membership(snap):
        roles=defaultdict(set)
        groups=defaultdict(set)
        for z in snap['blocks']:
            pts=unpack(z["ranges"])
            if z["accepted"]:
                groups[z["semantic"]]|=pts
            for k in pts:roles[k].add(z['role'])
        return roles,list(groups.values())
    old,og=membership(base)
    new,ng=membership(test)
    add('角色变化',{p for p in old.keys()&new.keys() if old[p]!=new[p]})
    prior={hash_value(pack(g)) for g in og if len(src.identities(g))>1}
    for g in ng:
        if len(src.identities(g))>1 and hash_value(pack(g)) not in prior:
            add('新增跨段合并',g)
    for g in og:
        split=[s&g for s in ng if s&g]
        if len(split)>1 and not any(g<=s for s in ng):
            add('疑似新增语义拆分',set().union(*split))
    partial=[]
    for pid,pts in sorted(src.paras.items()):
        if pts&before and pts-before and (pts&gained) and not pts&lost:partial.append(pid)
    def risks(snap):
        hits={}
        if snap["safety"] is None:return hits
        lookup={z["id"]:z for z in snap['blocks']}
        for row in snap["safety"]:
            if not row['accepted']:continue
            z=lookup[row["id"]]
            affected=unpack(z['ranges'])
            for field,tag in [('residual','自身墨迹残留'),('outsideSpace','显示空间缺失')]:
                if row.get('own',{}).get(field):
                    hits[hash_value([z['ranges'],field,row['own'][field]])]=(tag,affected,row['own'])
            for p in row['protected']:
                if not p['expectedRestoration']:
                    hits[hash_value([z['ranges'],p['id']])]=('保护侵入风险',affected,p['id'])
            for e in row["neighbors"]:
                if e['eraseInk'] or e["shared"]:
                    t=lookup.get(e['other'])
                    other=t['ranges'] if t else e.get('box',e.get('kind'))
                    hits[hash_value([z['ranges'],other,e['eraseInk'],e['shared']])]=('擦除风险',affected,e['other'])
        return hits
    prior=risks(base)
    for key,(tag,pts,target) in risks(test).items():
        if key not in prior:add(tag,pts,target=target)
    unknown=test["safety"] is None or base["safety"] is None
    regress={'新增遗漏','新增重复','内容校验失败','返回内容缺失','新增跨段合并','擦除风险','保护侵入风险'}
    flags={row['kind'] for row in changes}
    regress.update(['缓存来源丢失','新增结果失败','自身墨迹残留','显示空间缺失'])
    review=unknown or bool(flags&{'结果变为缺证','结果证据不足','改由缓存提供','由缓存改为请求'}) or ('消失相交' in flags and not gained)
    bad=bool(flags&regress) or not test['requestsValid']
    status=('改善伴退化' if gained else '退化') if bad else (
        '需复核' if review or flags&{'保护关系变化','疑似新增语义拆分','角色变化','新增相交'} else
        '仅任务阶段改善' if gained else '任务范围无变化')
    return dict(baseline=base['id'],candidate=test['id'],status=status,changes=changes,stages=stages,
        recovered=pack(gained),lost=pack(lost),remaining=pack(src.main-after-b['cache']),improvedPartial=partial,
        kept=len(before&after),unchanged=pack(before&after),before=len(before),after=len(after),
        edgesBefore=len(base['edges']),edgesAfter=len(test['edges']),tasksBefore=sum(z["accepted"] for z in base["blocks"]),
        tasksAfter=sum(z["accepted"] for z in test["blocks"]),readability=None,safetyUnknown=unknown)

