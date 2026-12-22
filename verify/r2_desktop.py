"""Fixed-response regression on genuine packaged Electron, isolated storage only."""
import argparse
import base64
import hashlib
import json
import tempfile
from pathlib import Path
from verify_packaged_reading import open_reader, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'run-tmp/R2'
WATCH = Path(__file__).with_name('r2_watch.js').read_text('utf8')
CASES = [
    ("F01", "A", 1, "Provided proper", "在给予适当署名的情况下，Google 特此授予许可，可复制本论文中的表格和图片，仅用于新闻报道或"),
    ("F01", "A", 1, "Attention Is All", "注意力机制即你所需的一切"),
    ("F02", "A", 1, "Work performed while at Google Research", "在 Google Research 期间完成的工作。"),
    ("F03", "A", 8, "Table 2: The Transformer", "Table 2：在英德与英法 newstest2014 测试中，Transformer 以一小部分训练成本取得了比此前最先进模型更好的 BLEU 分数。"),
    ("F04", "A", 8, "We used values", "我们用到的 TFLOPS 值分别为：K80 取 2.8、K40 取 3.7、M40 取 6.0、P100 取 9.5。"),
    ("F05", "A", 9, "We trained a 4-layer", "我们在 Penn Treebank 的 Wall Street Journal (WSJ) 部分 [25] 上训练了一个 4 层 transformer，并使用 [[F0]] = 1024，训练语句约 40K 条。我们还在半监督设置下训练了该模型，使用了规模更大的高置信度语料库与 BerkleyParser 语料库，约有 17M 条语句 [37]。在仅使用 WSJ 的设置中，我们使用大小为 16K tokens 的词表；在半监督设置中，词表大小为 32K tokens。"),
    ("F06", "A", 10, "Table 4: The Transformer", "Table 4：Transformer 能很好地泛化到英语成分句法分析（结果见 Section 23 中 WSJ 部分）"),
    ("F07", "A", 13, "Figure 3:", "Figure 3：编码器自注意力（第 5 层，共 6 层）中注意力机制遵循长距离依赖关系的示例。许多注意力头关注动词 “making” 的一个远距离依赖，补全短语 “making...more difficult”。此处仅展示单词 “making” 的注意力。不同颜色代表不同的注意力头。最好以彩色查看。"),
    ("F08", "A", 14, "Figure 4:", "Figure 4：两个注意力头，也位于第 5 层（共 6 层），显然参与指代消解。上：头 5 的完整注意力。下：仅由单词 “its” 出发、针对注意力头 5 和 6 的孤立注意力。注意，该单词对应的注意力非常尖锐。"),
    ("F09", "A", 15, "Figure 5:", "Figure 5：许多注意力头表现出的行为，似乎与句子的结构有关。我们在上面给出了两个这样的例子，它们来自第 5 层编码器自注意力中两个不同的注意力头。这些注意力头显然学会了执行不同的任务。"),
    ("F10", "R", 6, "Table 4. Error", "Table 4。在ImageNet验证集上的单模型结果错误率（%）（除[[F0]]为在测试集上报告的结果外）。"),
    ("F11", "R", 6, "Figure 5. A deeper", "Figure 5。用于 ImageNet 的更深残差函数 [[F0]]。左：与 Fig. 3 中一致的、用于 ResNet-34 的构建块（作用于 56 [[F1]] 56 的特征图）。右：用于 ResNet-50/101/152 的“瓶颈”构建块。"),
    ("F12", "R", 8, "networks such", "诸如 FitNet [34] 和 Highway [41] 这样的网络（Table 6），但仍处于最先进的结果之列（6.43%，Table 6）。"),
]
DOCS = {'A':'Attention_Is_All_You_Need.pdf', 'R':'Deep Residual Learning for Image Recognition.pdf'}
BOOKS = Path.home()/'Desktop/文献阅读'
TRACE = Path(__file__).with_name('attention_trace.js').read_text('utf8')


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf8')


def replay(q, additional=()):
    q.evaluate(TRACE)
    q.evaluate(r"""async cases=>{
      const meta=await (await fetch('/api/status')).json()
      const orig=fetch
      window.rows=[]
      window.fetch=(u,i)=>{
        if(!String(u).endsWith('/translate/layout-block'))return orig(u,i)
        const {text,engine}=JSON.parse(i.body)
        let t=cases.find(x=>text.startsWith(x[3]))?.[4]??('文'+[...text.matchAll(/\[\[F\d+\]\]/g)].join(''))
        if(text.startsWith('Work performed'))t='在 [[F0]] 期间完成的工作。'
        if(text.startsWith('output'))t='输出尺寸'
        if(text.startsWith('size:'))t='尺寸'
        if(text.startsWith('50-layer'))t='50层'
        const parts=t.split(/(\[\[F\d+\]\])/).filter(Boolean).map(s=>s.startsWith('[[F')?+s.slice(3,-2):s)
        rows.push([performance.now(),text.slice(0,45),t.slice(0,13)])
        const local=engine==='local'
        return Promise.resolve(new Response(JSON.stringify({parts,engine,cached:false,
          model:local?meta.local_model:meta.model,prompt_version:meta.prompt_version,
          translation_profile:local?meta.local_profile:meta.translation_profile}),{headers:{'Content-Type':'application/json'}}))
      }
    }""", [list(c) for c in (*CASES,*additional)])


def load(q, doc):
    q.locator('#open-pdf-input').set_input_files(BOOKS / DOCS[doc])
    q.wait_for_function("n=>document.querySelector('.nav-document')?.innerText.includes(n)",arg=DOCS[doc])
    q.locator('.textLayer span').first.wait_for(timeout=45000)


def center(q,n):
    s=q.locator(f'.pdf-page[data-page-number="{n}"]')
    s.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
    q.wait_for_timeout(250)


def ready(q,n):
    q.wait_for_function("""n=>{let s=document.querySelector('.pdf-page[data-page-number="'+n+'"]')?.parentElement.querySelector('.translation-paper')
       return s?.dataset.inkReady==='true'&&!s.querySelector('.segment-pending')&&s.querySelector('dialog')}""",arg=n)
    q.evaluate("()=>document.fonts.ready.then(()=>true)")
    q.wait_for_timeout(300)


def enter(q,n):
    q.get_by_label("跳转到页码").fill(str(n))
    center(q,n)
    if not q.get_by_role('button',name='退出对照',exact=True).count():
        q.get_by_role('button',name='正文翻译',exact=True).click()
    q.wait_for_timeout(650)
    center(q,n)
    ready(q,n)


def focus(q, ident):
    s=q.locator(f'[data-block="{ident}"]')
    s.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
    q.wait_for_timeout(450)
    return s


def capture(q,path):
    c=q.context.new_cdp_session(q)
    frames=[]
    def got(e):
        frames.append(e['data'])
        c.send('Page.screencastFrameAck',{'sessionId':e['sessionId']})
    c.on('Page.screencastFrame',got)
    c.send('Page.startScreencast',{'format':'png'})
    for _ in range(50):
        q.wait_for_timeout(40)
        if frames:break
    c.send('Page.stopScreencast')
    c.remove_listener('Page.screencastFrame',got)
    q.wait_for_timeout(80)
    c.detach()
    assert frames, path
    path.write_bytes(base64.b64decode(frames[-1]))


def run(args, exe, dest, profile, phase):
    failures=[]
    with sync_playwright() as pw, open_reader(pw, profile, '--disable-backgrounding-occluded-windows',
            '--disable-renderer-backgrounding','--disable-background-timer-throttling',exe=exe) as q:
        q.set_default_timeout(30000)
        q.wait_for_timeout(550)
        q.emulate_media(reduced_motion=args.mode)
        replay(q)
        save(dest/'env.json', q.evaluate("""()=>({timeOrigin:performance.timeOrigin, dpr:devicePixelRatio,
            size:[innerWidth,innerHeight],reduce:matchMedia('(prefers-reduced-motion:reduce)').matches,ua:navigator.userAgent})"""))
        if phase=='retry':
            q.evaluate("""()=>new Promise((ok,no)=>{
              const r=indexedDB.open('academic-reader-page-translations')
              r.onsuccess=()=>{const tx=r.result.transaction('blocks','readwrite')
                tx.objectStore('blocks').clear();tx.oncomplete=()=>ok(true);tx.onerror=no}
            })""")
        current=None
        for doc,n in dict.fromkeys((d,p) for tag,d,p,_,_ in CASES if not args.only or tag in args.only):
            if current!=doc:
                if current:
                    q.get_by_role('button',name='退出对照',exact=True).click()
                    q.wait_for_timeout(350)
                load(q,doc)
                current=doc
            enter(q,n)
            a=q.evaluate("n=>attentionBaseline.snapshot(n)",n)
            save(dest/f'{doc}-{n}.json',a)
            for tag,d,p,prefix,t in CASES:
                if (doc,n)!=(d,p) or (args.only and tag not in args.only):continue
                x,=[x for x in a['segments'] if x['block']['text'].startswith(prefix)]
                k=x['block']['id']
                s=focus(q,k)
                title=tag+('-a' if prefix=='Provided proper' else '')
                if title!='F01-a':capture(q,dest/(title+'.png'))
                if args.ms>=30000:
                    q.evaluate("opts=>{window.pendingWatch=("+WATCH+")(opts)}",{'id':k,'ms':args.ms})
                    samples=[]
                    for i in range(6):
                        q.wait_for_timeout(4500)
                        path=dest/(title+f'-{i}.png')
                        capture(q,path)
                        samples.append([q.evaluate('performance.now()'),hashlib.sha256(path.read_bytes()).hexdigest()])
                    r=q.evaluate("pendingWatch")
                    r['samples']=samples
                    assert r['duration']>=args.ms
                else:
                    r=q.evaluate(WATCH,{'id':k,'ms':args.ms})
                r['sha256']=hashlib.sha256(r['text'].encode()).hexdigest()
                r['block']=x['block']
                r['display']=x['display']
                save(dest/(title+'.json'),r)
                print(dest.name,title,k,r['frame'],r['ro'],r['toggles'],r['fonts'],r['heights'],r['extra'],flush=True)
                assert x['display']['text'] and t.replace('[[F0]]','').split(' ')[0] in r['text']
                if args.before:
                    ok=r['toggles']>=5 and r['fonts']>=5 and r['ro']>=5
                else:
                    ok=(not r['extra'] and r['ro']==1 and len(r['events'])==1 and
                        all(e['connected'] and e['visible'] and not e['button'] and not e['overflow']
                            and e['written']==e['computed'] for e in r['events']))
                if not ok: failures.append(title)
        calls=q.evaluate('rows')
        save(dest/'calls.json',calls)
        if phase=='warm':
            assert not any(any(x[1].startswith(c[3][:40]) for c in CASES) or x[1].startswith('Work performed') for x in calls),calls
        else:
            assert calls
    return failures


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('package')
    ap.add_argument('tag')
    ap.add_argument('--mode',default='reduce',choices=['no-preference','reduce'])
    ap.add_argument('--ms',type=int,default=550)
    ap.add_argument('--only',nargs='+')
    ap.add_argument('--before',action='store_true')
    ap.add_argument('--three',action='store_true')
    args=ap.parse_args()
    folder=ROOT/'run-tmp/attention-T6/final' if args.package=='old' else OUT/args.package
    exe=folder/'win-unpacked/学术文献翻译工具.exe'
    assert exe.exists()
    failures=[]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        profile=Path(tmp)
        save(profile/'window-state.json',{'maximized':True})
        for phase in (['cold','warm','retry'] if args.three else ['cold']):
            dest=OUT/args.tag/phase
            dest.mkdir(parents=True,exist_ok=False)
            failures.extend(run(args,exe,dest,profile,phase))
    assert not failures, failures

if __name__=='__main__':
    main()
