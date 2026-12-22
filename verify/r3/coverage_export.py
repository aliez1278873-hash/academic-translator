"""Separate observed live statuses, offline payloads and unverified gates."""
from collections import Counter
from baseline import csv_file,read
from run_manager import check,save
from stage_coverage import pack,unpack,kind
from probe_map import keys

LABELS={
    'extracted':'提取','candidate':'候选','accepted':'接纳','body':'请求正文','placeholder':'其中占位承载',
    'mock':'模拟传输','normal':'模型正常返回','cache':'缓存命中','failed':'HTTP 失败',
    'intercepted':'测试拦截','fallback':'本地降级','missing':'缺少响应证据','acquired':'获得结果',
    'nonempty':'非空快照','readable':'安全可阅读','direct':'默认直读'}


def historical(events):
    slots={k:set() for k in ['normal','cache','failed','intercepted','fallback','missing','acquired','nonempty']}
    counts=Counter()
    records=[]
    for e in events:
        if e['kind']!='segment':continue
        points=keys(e['matches'])
        final=set()
        for c in e["calls"]:
            if c['blocked']:tag='intercepted'
            elif c["status"]==200:
                tag="cache" if c.get("cached") else 'fallback' if c.get('engine')=='local' else 'normal'
            elif c.get('status'):tag="failed"
            else:tag='missing'
            counts[tag]+=1
            final.add(tag)
            slots[tag]|=points
        if not final:slots["missing"]|=points
        if final&{'normal','cache','fallback'}:
            slots["acquired"]|=points
            if (e.get("full") or e.get("snapshot") or "").strip():slots["nonempty"]|=points
        records.append(dict(id=e['id'],page=e["page"],evidence=e["evidence"],ranges=pack(points),calls=e["calls"],
            translated=e.get('full') or e.get('snapshot'),source=e['text'],mapping="historical length + head digest + source mapping"))
    return slots,dict(counts),records


def state(scope,reached):
    if not scope:return '合理保护或不适用'
    if reached is None:return '缺证'
    if scope<=reached:return '完整'
    if scope&reached:return '部分'
    return '未覆盖'


def export(dest,src,out,history,scenes,run_id,history_id):
    live,counts,records=historical(history)
    # A successful mock transport does not supply a real translation.
    current={k:out['data'][k] for k in ['extracted','candidate','accepted','body','placeholder','duplicate','wrong','invalid']}
    current.update(mock=current['body'],acquired=None,nonempty=None,readable=None,direct=None)
    live.update(body=None,readable=None,direct=None)
    stages=[]
    para_rows=[]
    full={}
    for batch,metrics in [(run_id,current),(history_id+' / live',live)]:
        for key,reached in metrics.items():
            stage=LABELS.get(key,{'duplicate':'重复处理','wrong':'错误对应','invalid':'校验未通过'}.get(key))
            full[batch+' '+stage]=pack(reached) if reached is not None else None
            for name,domain in [('主',src.main),('语言',src.lang)]:
                for n in [0,*sorted(src.local)]:
                    scope=domain if not n else domain&src.pages[n]
                    groups=[p&scope for p in src.paras.values() if p&scope]
                    split=Counter(state(g,reached) for g in groups)
                    numerator=None if reached is None or not scope else len(scope&reached)
                    stages.append(dict(来源=batch,阶段=stage,分母=name,页=n or "全篇",应译=len(scope),
                        已证=numerator,占比=round(numerator*100/len(scope),5) if numerator is not None else None,
                        段落=len(groups),完整=split['完整'],部分=split['部分'],未覆盖=split['未覆盖'],缺证=split['缺证']))
    for pid,pts in sorted(src.paras.items()):
        members=[obj for obj in out['blocks'] if pid in obj["paragraphs"]]
        flags=[x['kind'] for x in out["issues"] if pid in x['paragraphs']]
        ids=[o["id"] for o in members if o["accepted"]]
        statuses={LABELS[k]:state(pts,current[k]) for k in ['extracted','candidate','accepted','body']}
        row=dict(段落=pid,页面=sorted({src.ref[k]["page"] for k,i in pts}),区域=sorted({k for k,i in pts}),
            分类=sorted(kind(src,pts)),主字符=len(pts),语言辅助=len(src.lang&pts),候选块=[x["id"] for x in members],
            接纳块=ids,分片数=sum(len(q['chunks']) for q in out['requests'] if q['id'] in ids),
            **statuses,正文字符=len(pts&current["body"]),正文缺口=pack(pts-current['body']),
            重复处理=pack(pts&current['duplicate']),错误对应=pack(pts&(current['wrong']|current['invalid'])),
            历史首轮非空=state(pts,live['nonempty']),历史首轮非空字符=len(pts&live['nonempty']),
            历史首轮失败=len(pts&live['failed']),可阅读="缺证",直读="缺证",
            复核=sorted(set(flags)) or ['未发现结构异常，语义未审'])
        para_rows.append(row)
    csv_file(dest/'stages.csv',stages)
    csv_file(dest/'paragraphs.csv',para_rows)
    csv_file(dest/'retained.csv',[dict(id=x['id'],page=x['page'],type=x['type'],status='合理保护',reason=x['reason'])
        for x in src.ref.values() if x.get('protect') and not x.get('translate')])
    save(dest/'history.json',dict(parent=history_id,source='live',calls=counts,records=records))
    save(dest/'unions.json',full)
    save(dest/'requests.json',dict(run=run_id,network=False,requests=out['requests'],errors=out['errors'],blocks=out["blocks"]))
    save(dest/'problems.json',out['issues'])
    return stages,para_rows,records

