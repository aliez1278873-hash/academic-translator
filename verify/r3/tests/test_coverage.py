"""Regression fixtures operate on copies. Only test cases select paper IDs."""
from copy import deepcopy
import subprocess
from request_audit import audit_requests,plan,hash_value,cache_key
from stage_coverage import evaluate,unpack,display_checks,read_gate
from regression_compare import snapshot,compare
from run_manager import check,sha,read,REPO
from baseline import read as load
from probe_map import bind
from safety_check import risk_scan


def payload(text,before='',after=''):
    return dict(text=text,context_before=before,context_after=after,engine='api',source='pdf',protect_formulas=True)


def fixtures(src,baseline,base,prior):
    # Re-execute the reviewed validator only after checking its exact archived hash.
    path="verify/r3/probe_map.py"
    code=subprocess.check_output(["git","cat-file","blob","archive-r3-t1-production-diagnostics:"+path])
    import hashlib
    check(hashlib.sha256(code).hexdigest()==read(prior/'expected.json')['environment']['scripts']['probe_map.py'],'legacy digest')
    module={}
    exec(compile(code,'archived-probe_map.py','exec'),module)
    history=read(base/"historical/live/live-7.json")
    events=load(prior.parent/read(prior/"expected.json")["parent_run"]/"events.jsonl")
    results=[]
    def test(name,condition,**evidence):
        check(condition,"failed fixture: "+name)
        results.append(dict(case=name,status="PASS",**evidence))
    for name in ['交换正文','空正文','末尾截断','中间缺失','段落内重复','字符乱序','上下文混入','仅发上下文','错误前文','错误后文']:
        d=deepcopy(baseline[6])
        tasks={t["id"]:t["payload"] for t in d['tasks']}
        x,y=tasks['p7b13'],tasks['p7b15']
        if name=='交换正文':x['text'],y['text']=y['text'],x['text']
        if name=='空正文':x['text']=''
        if name=='末尾截断':y['text']=y['text'][:-10]
        if name=='中间缺失':y['text']=y['text'][:9]+y['text'][17:]
        if name=='段落内重复':x['text']*=2
        if name=='字符乱序':x['text']=x['text'][::-1]
        if name=='上下文混入':x['text']+=x["context_after"]
        if name=='仅发上下文':x['text']=x['context_after']
        if name=='错误前文':x['context_before']=''
        if name=='错误后文':x['context_after']=''
        prior_count=module['bind'](deepcopy(d),history,events,src.ref,1.746)['associated']
        try:
            bind(d,history,events,src.ref,1.746)
            raise AssertionError('accepted corrupt body')
        except ValueError as ex:
            check('request body' in str(ex),'wrong rejection')
        changed=baseline[:6]+[d]+baseline[7:]
        report=evaluate(src,changed)
        count=len(report["data"]["body"]&src.pages[7])
        test(name,prior_count==1382 and count<prior_count,old=prior_count,verified=count,
             details=report["errors"])
    d=deepcopy(baseline[0])
    d["tasks"][0]["payload"]["text"]=d["tasks"][3]["payload"]["text"]
    test("标题错配正文",not audit_requests(d["layout"]["blocks"],d["tasks"])["valid"])
    block=dict(id='s',text='A −7.5% 9 kg [[F0]] then Ada met Ben [[F1]].',
               formulas=[dict(label='a'),dict(label='b')],names=['Ada','Ben'])
    expected='A −7.5% 9 kg [[F0]] then [[F2]] met [[F3]] [[F1]].'
    def valid(text):
        return audit_requests([block],[dict(id='s',payload=payload(text))])['valid']
    test("合法名称保护",valid(expected))
    for name,x,y in [('丢数字','7',''),('丢单位','kg',''),('丢百分号','%',''),('负号变正','−','+'),
                     ('公式遗漏','[[F0]]',''),('公式编号','F0','F9'),('占位符重复','F0','F1')]:
        test(name,not valid(expected.replace(x,y)))
    for name,x,y in [('公式换序','F0','F1'),('名称换序','F2','F3')]:
        test(name,not valid(expected.replace(x,'temp').replace(y,x).replace('temp',y)))
    stub=dict(id="q",text="A test. Next one. Last one.",formulas=[])
    prefs=dict(max_selected_chars=12,contextChars=3)
    model=[dict(id='p',text="Before."),stub,dict(id='r',text="After.")]
    tasks=[dict(id='p',payload=payload('Before.','','A t'))]+[
        dict(id="q",chunk=i,payload=payload(text,"re.","Aft")) for i,text in enumerate(["A test.","Next one.","Last one."])]+[
        dict(id='r',payload=payload("After.","ne.",""))]
    def ok(t):return audit_requests(model,t,prefs)['valid']
    test("长文合法分片及上下文",ok(tasks))
    test("长文丢片",not ok(tasks[:2]+tasks[3:]))
    test("分片错序",not ok(tasks[:1]+[tasks[2],tasks[1]]+tasks[3:]))
    test("上下文超长",not ok([tasks[0],dict(tasks[1],payload=payload("A test.","Before.","Aft"))]+tasks[2:]))
    test('omitContext',plan([model[0],dict(stub,omitContext=True)],1,prefs)['context_before']=='')
    test('sendContext off',plan(model,1,dict(sendContext=False))['context_after']=='')
    u=[dict(id='u',text='café\n(x)')]
    ut=[dict(id='u',payload=payload('cafe\u0301\r\n(x)'))]
    test("显式 NFC 和断行处理",audit_requests(u,ut,dict(normalizations=['NFC','CRLF']))['valid']
         and not audit_requests(u,ut)['valid'])
    d=deepcopy(baseline[0])
    t=d['tasks'][0]
    d['tasks'][:1]=[dict(t,chunk=0,attempt=0,status='rate_limited'),dict(t,chunk=0,attempt=1,status='ok')]
    ledger=evaluate(src,[d]+baseline[1:])
    test('重试并集',not ledger['errors'] and len(ledger['data']['body'])==22044 and not ledger['data']['duplicate'])
    test('无失败证据重复发送',not ok(tasks[:2]+[tasks[1]]+tasks[2:]))
    original=deepcopy(baseline[0])
    b=original['layout']['blocks'][0]
    original['tasks'].pop(0)
    original['cache']={b["id"]:dict(key=cache_key([src.fingerprint,1],plan(original['layout']['blocks'],0,{}),{}),text='模拟缓存')}
    out=evaluate(src,[original]+baseline[1:])
    test('缓存命中不计正文',not out["errors"] and len(out['data']['cache'])==43 and len(out['data']['body'])==22001)
    original['cache'][b['id']]['key']='unrelated'
    test('缓存来源不符',bool(evaluate(src,[original]+baseline[1:])['errors']))
    displays=[dict(range=[0,1],text='甲'),dict(range=[1,2],text='乙')]
    test('分配多显示区域',display_checks("甲乙",displays) and not display_checks("甲乙",displays[::-1]))
    test('响应错配',bool(evaluate(src,baseline,results={b['id']:dict(source="other")})['data']['wrong']))
    proof=dict.fromkeys(['semantic','mapping','facts','unobstructed','complete','stable','visibleButton',
                        'click','safeButton','expandedComplete','noDuplicate','positionRestored','lastResort'],True)
    test('安全展开门槛',read_gate(proof)==(True,False) and read_gate(proof|dict(click=False))==(False,False)
         and read_gate(proof|dict(direct=True))==(True,True) and read_gate({})==(False,False))
    d=deepcopy(baseline[0])
    d["nodes"].append(dict(d["nodes"][0],id="copy"))
    refresh(d)
    dup=evaluate(src,[d]+baseline[1:])
    test('独立任务重复正文',len(dup['data']['duplicate'])==43 and len(dup['data']['body'])==22044)
    test("模拟分配错位",not display_checks("甲乙",[dict(text='乙',range=[0,1])]))
    test("超长单句拒绝",oversize(stub))
    # Compare the same stable source through independent delivery and outcome paths.
    frozen=evaluate(src,baseline)
    origin=snapshot(src,baseline,frozen,"fixture-input",[])
    changed=snapshot(src,[original]+baseline[1:],out,"fixture-cache",[])
    diff=compare(src,origin,changed)
    test("缓存不冒充新增或漏发",not diff["recovered"] and not diff["lost"] and diff["after"]==22001)
    start=deepcopy(origin)
    key=frozen["requests"][0]["ranges"]
    start["stages"]["failed"]=key
    recovering=deepcopy(origin)
    recovering.update(id="fixture-result")
    recovering["stages"]["acquired"]=key
    test("失败后结果获得",any(c['kind']=='失败后获得结果' for c in compare(src,start,recovering)['changes']))
    test("缺证不算恢复",compare(src,start,changed)['status']=='需复核')
    missing=deepcopy(origin)
    missing.update(id='fixture-no-render',safety=None)
    test("缺少安全记录",compare(src,origin,missing)["safetyUnknown"])
    renamed=deepcopy(origin)
    renamed.update(id='fixture-different-document',pdf="foreign")
    try:compare(src,origin,renamed)
    except ValueError:test("不同 PDF 拒绝",True)
    else:raise AssertionError('foreign baseline')
    parts=deepcopy(origin)
    parts.update(id="fixture-split")
    regions=parts['blocks'][0]['ranges']
    rid=next(iter(regions))
    x=deepcopy(parts['blocks'][0])
    x.update(id="second-part",semantic="second-part",ranges={rid:regions[rid][1:]})
    regions[rid]=regions[rid][:1]
    parts['blocks'].append(x)
    test("新增语义拆分",any(c['kind']=='疑似新增语义拆分' for c in compare(src,origin,parts)['changes']))
    x['semantic']=parts['blocks'][0]['semantic']
    test("同语义技术分片",not compare(src,origin,parts)['changes'])
    return results


def oversize(stub):
    try:plan([stub],0,dict(max_selected_chars=2))
    except ValueError:return True
    return False


def refresh(d):
    model=[]
    for z in d['nodes']:
        z['outcome']='accepted' if z.get("accepted") else 'rejected'
        if z.get("accepted"):
            model.append({k:z[k] for k in ['id','text','role','formulas']})
    d['layout']['blocks']=model
    d["tasks"]=[dict(id=b["id"],payload=payload(b["text"],model[i-1]["text"][-400:] if i else "",
        model[i+1]["text"][:400] if i+1<len(model) else "")) for i,b in enumerate(model)]


def experiments(src,scenes,ref,base,pdf,ratio):
    def node(ds,key):return next(z for d in ds for z in d["nodes"] if z["id"]==key)
    def restore(ds):
        d=ds[4]
        k=next(q for q in d['keep'] if q["id"]=="p5k1")
        a=node(ds,'p5b0')
        a['lines'].append(k['source'])
        a['text']+='\n'+k['text']
        for key in ('box','erase','space'):a[key][3]=k['box'][3]
        d['keep'].remove(k)
        refresh(d)
    reports=[]
    for code in "ABCDEFGH":
        ds=deepcopy(scenes)
        if code=="A":
            for d in ds:
                for z in d["nodes"]:z["id"]="renamed-"+z["id"]
                refresh(d)
        if code in "BDE":restore(ds)
        if code=="C":
            a,b=[node(ds,x) for x in ['p7b3','p7b5']]
            for z in (a,b):
                z["semanticGroup"]="one-paragraph"
                z['accepted']=z["id"]+"-ok"
            a['box'][3]=333.68
            b['box'][1]=333.68
            control=risk_scan(src,[ds[6]],pdf,base,ratio)
            check(any(x["id"]=="p7b5" and x["risk"] for x in control),"missed unchanged erase")
            # A synthetic shared boundary in the interline white strip after pixel expansion.
            b["eraseBands"]=[[b['erase'][0],334.8,*b['erase'][2:]]]
            refresh(ds[6])
        if code=="D":
            node(ds,'p2b0')['accepted']=None
            refresh(ds[1])
        if code=="E":
            a=node(ds,'p4b2')
            a['erase'][1]=170
        if code=="F":
            a,b=[node(ds,x) for x in ['p1b2','p1b3']]
            a["text"]+='\n'+b['text']
            a['lines']+=b['lines']
            a["box"]=[min(a['box'][0],b['box'][0]),a['box'][1],max(a['box'][2],b['box'][2]),b['box'][3]]
            a['eraseBands']=[a['erase'],b['erase']]
            ds[0]["nodes"].remove(b)
            refresh(ds[0])
        if code=="G":
            a=node(ds,'p6b9')
            a['box'][1]=612.8
            a["accepted"]="restored"
            refresh(ds[5])
        ledger=evaluate(src,ds)
        results={}
        if code=="H":
            for p in ledger["requests"]:
                text='模拟译文' if p['id']=='p7b13' else '模拟译文〈完整标记〉'
                results[p['id']]=dict(kind='mock',source=p['id'],requestDigest=hash_value(p['rows']),
                    text=text,required=['〈完整标记〉'])
            ledger=evaluate(src,ds,results=results)
        check(not ledger['errors'],'unexpected simulation request mismatch')
        safety=ref['safety']
        if code in 'BCDEFG':
            pages={'B':[5],'C':[7],'D':[2,5],'E':[4,5],'F':[1],'G':[6]}[code]
            safety=[s for s in safety if s["page"] not in pages]+risk_scan(src,[ds[p-1] for p in pages],pdf,base,ratio)
        elif code=="A":
            safety=[dict(z,id="renamed-"+z["id"]) for z in safety]
        trial=snapshot(src,ds,ledger,ref["id"]+"-SIM-"+code,safety)
        item=compare(src,ref,trial)
        item.update(code=code,mock=True,results=results,
            tasks=[dict(id=p["id"],paragraphs=p["paragraphs"],ranges=p["ranges"],text=p["source"]) for p in ledger['requests']],
            problems=ledger["issues"])
        if code=='C':item["unchangedEraseControl"]=[x for x in control if x["id"]=="p7b5"]
        reports.append(item)
    flags=lambda i:{c["kind"] for c in reports[i]["changes"]}
    check(not flags(0) and reports[1]["after"]-reports[1]["before"]==15,"A/B")
    check(reports[2]["after"]-reports[2]["before"]==942 and reports[2]['status']=='仅任务阶段改善' and reports[3]['status']=='改善伴退化',"C/D")
    check('保护侵入风险' in flags(4) and '新增跨段合并' in flags(5) and reports[5]['tasksAfter']<reports[5]['tasksBefore'],"E/F")
    check('擦除风险' in flags(6) and reports[6]['edgesAfter']<reports[6]['edgesBefore'] and
          '返回内容缺失' in flags(7) and len(reports[7]["results"])==68,"G/H")
    return reports
