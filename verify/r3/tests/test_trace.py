"""Positive and failure-injection probes for the evidence join; no desktop or network."""
import copy
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from trace_source import align, match_page, summarize, paragraphs, intervals
from baseline import normalize
from consistency import check, fact_spans
from validate_source import validate


def test_join():
    results=exercise()
    assert all(row["pass"] for row in results)


def exercise():
    tests=[]
    def expect(name,actual,expected):
        tests.append(dict(test=name,expected=expected,actual=actual,**{"pass":actual==expected}))
    def region(k,pid,t,x=0,page=1,kind="普通正文",protect=False):
        return dict(id=k,paragraph=pid,main_ranges=[] if protect else [[0,len(t)]],
                    points={n:(x+n+.5,1) for n in range(len(t))}, text=t,raw=t,
                    lines=[k+"-line"],boxes=[[x,0,x+len(t),2]],page=page,type=kind,
                    translate=not protect,protect=protect)
    def block(k,text,x=0,page=1,issue=False,role="body"):
        return dict(id=k,batch="sample",kind="issue" if issue else "segment",page=page,
                    calls=[] if issue else [{"status":200}],snapshot=None if issue else "译文",
                    text=text,labels=[],role=role,fail=None,box=[x,0,x+len(text),2],reason="erase-overlap")
    def run(rs,es):
        mm={r["id"]:{"to_raw":[[i,i+1] for i in range(len(r["text"]))],
                     "line_offsets":[[r["id"]+"-line",0,len(r["text"])]]} for r in rs}
        events=match_page(rs,es,"sample")
        rows=summarize(rs,mm,events,"sample")
        pars=[]
        for key in dict.fromkeys(r["paragraph"] for r in rs):
            g=[r for r in rs if r["paragraph"]==key]
            pars.append(dict(id=key,pages=list(dict.fromkeys(r["page"] for r in g)),regions=[r["id"] for r in g],
                             text="".join(r["text"] for r in g),order=len(pars),type=g[0]["type"]))
        return rows,events,paragraphs(pars,rows,events,"sample")
    r=region("r","p","abcdefghij")
    s=block("s",r["text"])
    rows,ev,ps=run([r],[s])
    expect("完整段落",[ps[0]["task"],rows[0]["color"]],[10,"green"])
    expect("快照不能补出中间过程",rows[0]["stages"]["accepted"],"独立数组缺证")
    tail=region("u","p","klmnop",page=2)
    rows,ev,ps=run([r,tail],[s,block("d","klmnop",page=2)])
    expect("跨页同段去重",[len(ps),ps[0]["task"],ps[0]["pages"]],[1,16,[1,2]])
    rows,ev,ps=run([r,tail],[s])
    expect("跨页缺段",[ps[0]["state"],ps[0]["unknown"]],["部分进入",6])
    wrap=region("w","p","klmnop",10,kind="绕排正文")
    rows,ev,ps=run([r,wrap],[block("s",r["text"]+wrap["text"])])
    expect("绕排跨区域合为单任务",[ps[0]["task"],ev[0]["merged"]],[16,False])
    wrap["paragraph"]="q"
    rows,ev,ps=run([r,wrap],[block("s",r["text"]+wrap["text"])])
    expect("跨逻辑段错误合并",ev[0]["merged"],True)
    for t,kind,role in [("4096–1000.","图表题注","caption"),("18.3%.","解释性脚注","footnote")]:
        x=region("a","f","head"+t,kind=kind)
        rows,_,_=run([x],[block("v","head",role=role)])
        expect(kind+"数字尾行",rows[0]["gaps"][0]["text"],t)
    x=region("c","f","abcdefghij",kind="图表题注")
    rows,ev,ps=run([x],[block("l","abcde",role="caption"),block("u","fghij",5,issue=True)])
    expect("多行表注部分排除",[ps[0]["task"],ps[0]["excluded"]],[5,5])
    x=dict(r,main_ranges=[[0,4],[6,10]],inline=[[4,6]])
    e=dict(s,text="abcd[[F0]]ghij",labels=["ef"])
    rows,_,ps=run([x],[e])
    expect("行内式排除不漏译",[ps[0]["task"],ps[0]["unknown"]],[8,0])
    for kind in ["独立公式","表格","图片","参考文献"]:
        rows,ev,ps=run([region("e","p","formula",kind=kind,protect=True)],[])
        expect(kind+"保护",[rows[0]["color"],rows[0]["counts"]["unknown"]],["gray",0])
    rows,_,_=run([r],[dict(s,text="abcdfghij")])
    expect("内部单字符缺失",rows[0]["gaps"][0]["text"],"e")
    rows,_,_=run([r],[])
    expect("整段无任务且无排除证据",[rows[0]["counts"]["unknown"],rows[0]["color"]],[10,"blue"])
    rows,_,_=run([r],[block("x",r["text"],issue=True)])
    expect("整段排除",rows[0]["color"],"red")
    rows,_,ps=run([r],[s,dict(s,id="s2")])
    expect("重复映射不增加总量",[ps[0]["task"],ps[0]["duplicate"]],[10,10])
    rows,_,_=run([r],[dict(s,box=[100,0,110,2])])
    expect("文字相同但异位",rows[0]["counts"]["task"],0)
    rows,_,_=run([r],[dict(s,text="abcdefxxxx")])
    expect("相似文字不足以确认",rows[0]["counts"]["task"],0)
    rows,_,_=run([r],[dict(s,page=2)])
    expect("错误跨页定位",rows[0]["counts"]["task"],0)
    rows,_,_=run([r],[dict(s,snapshot=None,fail="429")])
    expect("有任务无译文",[rows[0]["counts"]["failed"],rows[0]["counts"]["displayed"]],[10,0])
    try:
        run([r],[dict(s,batch="other")])
    except ValueError:
        outcome="拒绝"
    else:
        outcome="漏检"
    expect("跨批次事件",outcome,"拒绝")
    t,back,_=normalize("e\u0301ﬃco-\noperate",set(),{})
    expect("组合字符、连字、断行",[t,back[:4]],["éfficooperate",[[0,2],[2,3],[2,3],[2,3]]])
    return tests


def revision_probes(base,ann):
    """Alter a real revised fact or protection span, rehash, then check the revised validator."""
    from tempfile import TemporaryDirectory
    from baseline import read
    from pdf_source import digest
    import json,shutil
    result=[]
    for label,table,key in [("事实原文范围移位","facts","F048"),("同字母变量错挂","protected","R608-01")]:
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/"annotations"
            shutil.copytree(ann,folder)
            f=folder/(table+".jsonl")
            rows=read(f)
            rec=next(x for x in rows if x["id"]==key)
            if table=="facts":
                rec["spans"][0]["raw_range"][0]+=1
            else:
                rec["range"]=[344,345]
            f.write_text("".join(json.dumps(x,ensure_ascii=False)+"\n" for x in rows),encoding="utf8")
            meta=read(folder/"baseline.json")
            meta["files"]["annotations/"+f.name]=digest(f)
            (folder/"baseline.json").write_text(json.dumps(meta),encoding="utf8")
            try:
                validate(base,folder)
            except ValueError as exc:
                reason=str(exc)
            else:
                reason=""
            result.append(dict(test=label,expected="结构拒绝",actual=reason,
                     **{"pass":bool(reason and reason not in meta["files"])}))
    return result


if __name__=="__main__":
    result=exercise()
    print(len(result),[x for x in result if not x["pass"]])
    test_join()
