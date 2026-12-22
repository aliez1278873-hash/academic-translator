"""Run R1 and independent controls on an actual isolated R2 desktop.

python -B verify/r2_legacy.py --tag final replay controls real mock notes
All model traffic is local: archived replies, local OPUS, or a loopback stub.
"""
import argparse
import base64
import hashlib
import io
import json
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image, ImageChops
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

from attention_desktop_baseline import save
from verify_attention_t1 import figure_regions
from verify_display_math_desktop import CASES, set_zoom
from verify_packaged_reading import open_reader
from verify_parallel_reader import center_original, check_packaged_api, exercise
from verify_reader_t4 import PDF, TMP, archive

T6 = TMP / 'attention-T6'
R2 = TMP / 'R2'
TARGETS = {1: ['01', '02'], 3: ['control'], 4: ['03', '04'], 5: ['05', '06', '07'],
           6: ['08', '09'], 7: ['10'], 8: ['11', '12', '13'], 9: ['14'],
           13: ['15', '16'], 14: ['17'], 15: ['18']}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def read(path):
    return json.loads(path.read_text('utf8'))


@contextmanager
def reader(pw, exe, motion='reduce'):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        profile = Path(d)
        save(profile / 'window-state.json', {'maximized': True})
        with open_reader(pw, profile, '--disable-backgrounding-occluded-windows',
                         '--disable-renderer-backgrounding', '--disable-background-timer-throttling', exe=exe) as p:
            p.set_default_timeout(30000)
            p.emulate_media(reduced_motion=motion)
            p.evaluate(Path(__file__).with_name('attention_trace.js').read_text('utf8'))
            assert p.evaluate("!!window.academicDesktop")
            status = p.evaluate("async()=>await (await fetch('/api/status')).json()")
            assert status['local_available'] and not status['api_key_configured']
            yield p


def load(p, doc):
    p.locator('#open-pdf-input').set_input_files(doc)
    expect(p.locator('.nav-document')).to_contain_text(doc.name)
    p.locator('.textLayer span').first.wait_for(timeout=60000)


def fixed(p, db=None):
    p.get_by_role('button', name='设置', exact=True).first.click()
    p.get_by_role('radio', name='DeepSeek API', exact=False).first.check()
    p.get_by_role('button', name='关闭设置').click()
    p.evaluate(r"""db=>{
      const orig=window.fetch.bind(window);
      window.seen=[];window.variant='normal';
      window.fetch=async (u,i)=>{
        if(!String(u).endsWith('/translate/layout-block'))return orig(u,i);
        const q=JSON.parse(i.body),key=JSON.stringify([q.text,q.context_before||'',q.context_after||'']);
        if(q.engine!=='api')throw Error('Expected API replay mode');
        let [value,origin]=db?.[key]||[];
        if (!db) {
          let parts=['版面验证。',...Array.from(q.text.matchAll(/\[\[F(\d+)\]\]/g),x=>+x[1])];
          if(variant==='long' && q.text.startsWith('To illustrate why'))parts.push('完整验收译句。'.repeat(70));
          if(variant==='both' && /^(First|Second)/.test(q.text))parts.push('实测长译文。'.repeat(100));
          if(variant==='one' && q.text.startsWith('Second'))parts.push('实测长译文。'.repeat(100));
          if(variant==='edge') {
            const id=+q.text.match(/^Case (\d+)/)[1];
            parts=['字'.repeat([0,20,22,23,160,22,22][id])];
          }
          value={parts,engine:'api',model:'synthetic'};
          origin='synthetic';
        }
        seen.push({length:q.text.length,origin,ok:!!value});
        return new Response(JSON.stringify(value||{message:'Missing replay'}),{
          status:value?200:422,headers:{'Content-Type':'application/json'}});
      };
    }""", db)


def show(p, n, timeout=30000):
    sheet = center_original(p, n)
    p.get_by_role('button', name='正文翻译', exact=True).click()
    p.wait_for_timeout(400)
    sheet.evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
    return ready(p, n, timeout)


def ready(p, n, timeout=30000):
    host = p.locator(f'.pdf-page[data-page-number="{n}"]').locator('..').locator('.translation-paper')
    host.locator('dialog').first.wait_for(state='attached', timeout=timeout)
    expect(host.locator('.segment-pending')).to_have_count(0, timeout=timeout)
    expect(host).to_have_attribute('data-ink-ready', 'true')
    p.evaluate('()=>document.fonts.ready.then(()=>true)')
    p.wait_for_timeout(250)
    expect(host.get_by_text('重试', exact=True)).to_have_count(0)
    return host


def leave(p):
    p.get_by_role('button', name='退出对照', exact=True).click()
    expect(p.locator('.translation-slot')).to_have_count(0)
    p.wait_for_timeout(400)


def snapshot(p, n, host):
    snap = p.evaluate('n=>attentionBaseline.snapshot(n)', n)
    snap.update(host.evaluate("""s=>{
      let f=s[Object.keys(s).find(k=>k.startsWith('__reactFiber$'))];
      while(!f.memoizedProps?.layout)f=f.return;
      const l=f.memoizedProps.layout;
      return {issues:l.reviewReasons,eq:l.displayEquations,dpr:devicePixelRatio,window:[innerWidth,innerHeight],
        overflow:JSON.parse(s.querySelector('.paper-notice')?.dataset.overflows||'[]')};
    }"""))
    return snap


def capture(p, path):
    c = p.context.new_cdp_session(p)
    frames = []

    def receive(e):
        frames.append(e['data'])
        c.send('Page.screencastFrameAck', {'sessionId': e['sessionId']})

    c.on('Page.screencastFrame', receive)
    try:
        c.send('Page.startScreencast', {'format': 'png'})
        for _ in range(60):
            p.wait_for_timeout(60)
            if frames:
                break
        c.send('Page.stopScreencast')
        assert frames, 'No compositor frame'
        path.write_bytes(base64.b64decode(frames[-1]))
    finally:
        c.detach()


def pixels(host, regions):
    return host.evaluate("""(s,regions)=>{
      const left=s.closest('.page-pair').querySelector('.pdf-page>canvas');
      const right=s.querySelector('.paper-background');
      const pos=right.getBoundingClientRect(),source=left.getBoundingClientRect();
      const [w,h]=[left.width,left.height];
      if(w!==right.width||h!==right.height||Math.abs(pos.top-source.top)>1||
         Math.abs(pos.width-source.width)>1)throw Error('Unaligned canvas');
      const layer=s.querySelector('.paper-typeset'),z=+layer.style.transform.slice(6,-1),ratio=z*devicePixelRatio;
      let f=s[Object.keys(s).find(k=>k.startsWith('__reactFiber$'))];
      while (!f.memoizedProps?.layout)f=f.return;
      const layout=f.memoizedProps.layout;
      return regions.map(([tag,x,y,r,b])=>{
        const a=Math.floor(x*ratio),t=Math.floor(y*ratio),ww=Math.ceil(r*ratio)-a,hh=Math.ceil(b*ratio)-t;
        const [pre,post]=[left,right].map(el=>el.getContext('2d').getImageData(a,t,ww,hh).data);
        let changed=0,ink=0;
        for(let i=0;i<pre.length;i+=4){
          if(pre[i]<220||pre[i+1]<220||pre[i+2]<220)ink++;
          if(pre[i]!==post[i]||pre[i+1]!==post[i+1]||pre[i+2]!==post[i+2]||pre[i+3]!==post[i+3])changed++;
        }
        // The pixel crops include surrounding whitespace. Use the full equation
        // bbox for DOM intersections, as in verify_display_math_desktop.capture.
        const candidates=layout.displayEquations.filter(e=>e.x>=x&&e.y>=y&&e.x+e.w<=r&&e.y+e.h<=b);
        if(!['fig','table'].includes(tag) && candidates.length!==1)throw Error('Missing equation');
        const area=candidates[0]||{x,y,w:r-x,h:b-y};
        const blocks=layout.blocks.filter(e=>e.x<r&&e.x+e.w>x&&e.y<b&&e.y+e.h>y);
        if(blocks.length)throw Error('Source blocks intersect protected area');
        const overlay=[...s.querySelectorAll('section,section>button,.inline-formula,.paper-notice')].filter(el=>{
          const q=el.getBoundingClientRect();
          return q.width&&q.height&&q.right>pos.left+area.x*z&&q.left<pos.left+(area.x+area.w)*z
            &&q.bottom>pos.top+area.y*z&&q.top<pos.top+(area.y+area.h)*z;
        }).map(el=>el.dataset.block||el.tagName);
        return {tag,x,y,r,b,ink,changed,overlay};
      })
    }""", regions)


def verify_inline(host, n, zoom):
    if n not in (4, 5, 7, 8):
        return []
    current = host.evaluate("""s=>[...s.querySelectorAll('section > div canvas')].map(c=>
      [c.getAttribute('aria-label'),c.style.cssText,c.toDataURL()])""")
    baseline = read(T6 / f'acceptance/api/inline{n}-{zoom}.json')
    assert len(current) == len(baseline) > 0
    checked = []
    for (label, css, src), (old, style, ref) in zip(current, baseline, strict=True):
        assert label == old and css == style, (label, old, css, style)
        a, b = [Image.open(io.BytesIO(base64.b64decode(x.split(',')[1]))).convert('RGB') for x in (src, ref)]
        assert a.size == b.size and ImageChops.difference(a, b).getbbox() is None, (label, n, zoom)
        checked.append(label)
    return checked


def regression(pw, exe, d, pages, motion, engine):
    doc = PdfReader(PDF)
    results = []
    with reader(pw, exe, motion) as p:
        live = []
        if engine == 'api':
            db = archive()
            db.update(read(T6 / 'extra.json'))
            fixed(p, db)
        else:
            def record(req):
                if req.url.endswith('/translate/layout-block'):
                    data = req.post_data_json
                    live.append({'engine': data['engine'], 'length': len(data['text'])})
            p.on('request', record)
            expect(p.get_by_role('button', name='设置', exact=True).first).to_be_visible()
            p.get_by_role('button', name='设置', exact=True).first.click()
            expect(p.get_by_role('radio', name='免费本地模型', exact=False)).to_be_checked()
            p.get_by_role('button', name='关闭设置').click()
        load(p, PDF)
        for n in pages:
            regions = [(tag, *rect) for tag, rect, _ in CASES['attention'].get(n, [])]
            if n in (3, 13, 14, 15):
                regions.extend(('fig', x, y, x+w, y+h) for x, y, w, h in figure_regions(doc.pages[n-1]))
            if n == 8:
                regions.append(('table', 130, 93, 482, 245))
            if n == 9:
                regions.append(('table', 107, 115, 505, 399))
            host = show(p, n, 240000 if engine == 'local' else 30000)
            for z in (0, 1, 2):
                if z:
                    set_zoom(p, n, z)
                    host = ready(p, n)
                a = snapshot(p, n, host)
                ref = read(T6 / f'acceptance/{engine}/p{n}-{z}.json')
                a['regions'] = pixels(host, regions)
                save(d / f'p{n}-{z}.json', a)
                print(n, z, a['scale'], len(a['segments']), a['notice'], a['regions'], flush=True)
                if not z:
                    capture(p, d / f'p{n}.png')
                assert a['dpr'] == ref['dpr'] and a['scale'] == ref['scale']
                assert not a['notice'] and not a['overflow'] and not a['issues']
                assert a['eq'] == ref['eq']
                assert all(r['ink'] > 50 and not r['changed'] and not r['overlay'] for r in a['regions'])
                for x, y in zip(a['segments'], ref['segments'], strict=True):
                    b = x['block']
                    assert b['text'] == y['block']['text'] and b['role'] == y['block']['role'], b['id']
                    assert x['formulaLabels'] == y['formulaLabels'] and x['fullText'] == y['fullText'] and x['fullText']
                    assert x['display']['text'] == y['display']['text'] and not x['display']['folded'], b['id']
                    floor = max(8 if b['role'] in ('caption', 'footnote') else 9, b['font'] * .9)
                    assert float(x['display']['font'][:-2]) + .0001 >= floor
                inline = verify_inline(host, n, z)
                results.append({'page': n, 'cases': TARGETS[n], 'zoom': a['scale'], 'blocks': len(a['segments']),
                                'regions': a['regions'], 'inline': inline})
                save(d / 'checked.json', results)
            leave(p)
        log = p.evaluate('seen') if engine == 'api' else live
        save(d / 'requests.json', log)
        assert log and all(r['ok'] if engine == 'api' else r['engine'] == 'local' for r in log)


def boundary(pw, exe, d, motion, alternate=False):
    # 99.49 pt width at 10 pt. A 9 pt floor fits two lines of 11 CJK characters.
    doc = d / 'boundary.pdf'
    c = Canvas(str(doc), pagesize=(420, 560))
    c.setFont('Helvetica', 10)
    for i in range(1, 7):
        y = 560 - 76*i
        # The 10px control needs >=100px for ten glyphs per line.
        # At DPR 1.5 SimSun's 9px glyphs can exceed 9px. Give its two-line
        # controls an extra space and period (~5.56pt), still below 110pt.
        suffix = ' A' if i == 1 else (' .' if alternate else '')
        c.drawString(60, y, f'Case {i:02d} observations.' + suffix)
        if i in (5, 6):
            # The gap and 2 pt safety margin leave 20.4/21 pt of usable height.
            rule = y - (13.6 if i == 5 else 14.2)
            c.line(50, rule, 180, rule)
    c.save()
    out = []
    with reader(pw, exe, motion) as p:
        fixed(p)
        if alternate:
            p.add_style_tag(content=".translation-segment {font-family: SimSun !important}")
        p.evaluate("variant='edge'")
        load(p, doc)
        host = show(p, 1)
        for z in (0, 1, 2):
            if z:
                set_zoom(p, 1, z)
                host = ready(p, 1)
            a = snapshot(p, 1, host)
            save(d / f'edge-{z}.json', a)
            actual = [(len(x['fullText']), float(x['display']['font'][:-2]), x['display']['height'],
                       float(x['display']['available'][:-2]), x['display']['folded']) for x in a['segments']]
            print(a['scale'], actual, flush=True)
            out.append({'scale': a['scale'], 'blocks': actual})
            assert len(actual) == 6
            assert [x[0] for x in actual] == [20, 22, 23, 160, 22, 22]
            assert [x[1] for x in actual] == [10, 9, 9, 9, 9, 9]
            assert [x[4] for x in actual] == [False, False, True, True, True, False]
            assert actual[4][2] == actual[5][2] == actual[5][3]
            assert .5 < actual[4][2] - actual[4][3] < 1
            assert len(a['overflow']) == 3 and not a['issues']
            capture(p, d / f'boundary-{z}.png')
        save(d/'results.json', out)


def controls(pw, exe, d, motion):
    with reader(pw, exe, motion) as p:
        fixed(p)
        load(p, PDF)
        p.evaluate("variant='long'")
        host = show(p, 4)
        host.evaluate("s=>s.scrollIntoView({block:'end',behavior:'instant'})")
        p.wait_for_timeout(350)
        a = snapshot(p, 4, host)
        save(d/'long.json', a)
        assert a['notice'] == '本页有段落无法完全对齐' and len(a['overflow']) == 1
        section = host.locator('section').filter(has_text='完整验收译句').first
        assert section.get_attribute('data-block') == a['overflow'][0]['id']
        capture(p, d/'long.png')
        scroll = p.locator('[data-reader-scroll]')
        before = scroll.evaluate('s=>s.scrollTop')
        section.get_by_text('展开全文').click()
        dialog = section.locator('dialog')
        assert dialog.is_visible() and dialog.locator('p').text_content().count('完整验收译句') == 70
        assert dialog.locator('canvas').count() == 4
        capture(p, d/'expanded.png')
        dialog.get_by_text('关闭全文').click()
        p.wait_for_timeout(300)
        after = scroll.evaluate('s=>s.scrollTop')
        focus = p.evaluate('document.activeElement.textContent')
        save(d/'dialog.json', {'before': before, 'after': after, 'focus': focus})
        assert abs(before-after) < 1 and focus == '展开全文'
        leave(p)

        # Same synthetic document pair as T5: a real stroke crosses the third paragraph.
        matrix = []
        for kind, variant, count in [('clean','normal',0), ('clean','both',2), ('conflict','both',2),
                                     ('conflict','one',1), ('conflict','normal',0), ('clean','normal',0)]:
            load(p, TMP / 'attention-T5' / 'matrix' / f'{kind}.pdf')
            p.evaluate("v=>window.variant=v", variant)
            host = show(p, 1)
            a = snapshot(p, 1, host)
            folded = [x['block']['id'] for x in a['segments'] if x['display']['folded']]
            matrix.append({'doc': kind, 'variant': variant, 'folded': folded,
                           'notice': a['notice'], 'overflow': a['overflow'], 'review': a['issues']})
            save(d/'matrix.json', matrix)
            assert len(folded) == count and sorted(folded) == sorted(x['id'] for x in a['overflow'])
            assert ('本页有段落无法完全对齐' in a['notice']) == bool(count)
            assert ('部分版面保留原貌，待核对' in a['notice']) == (kind == 'conflict')
            assert [x['kind'] for x in a['issues']] == (['erase-overlap'] if kind == 'conflict' else [])
            if count == 2 and kind == 'conflict':
                capture(p, d/'both.png')
            leave(p)
        for name, doc, pages in [('alexnet', next(PDF.parent.glob('NIPS-2012-*.pdf')), [1, 3, 4]),
                                 ('alphago', PDF.parent / 'AlphaGoNaturePaper.pdf', [1, 3, 4]),
                                 ('gradcam', TMP / 'grad-cam-v4.pdf', [1, 3, 4])]:
            load(p, doc)
            for n in pages:
                host = show(p, n)
                a = snapshot(p, n, host)
                if name == 'gradcam' and n == 4:
                    a['protected'] = pixels(host, [(key, *rect) for key, rect, _ in CASES['gradcam'][4]])
                    assert all(r['ink'] > 50 and not r['changed'] and not r['overlay'] for r in a['protected'])
                save(d/f'{name}-{n}.json', a)
                print(name, n, len(a['segments']), len(a['eq']), len(a['issues']), a['notice'], flush=True)
                assert a['segments'] and all(x['fullText'] for x in a['segments'])
                if name == 'alexnet' and n == 3 or name == 'gradcam' and n in (3, 4):
                    assert any(x['block']['role'] == 'caption' for x in a['segments'])
                if name == 'alexnet' and n == 4 or name == 'gradcam' and n == 4:
                    assert a['eq']
                assert len(a['overflow']) == sum(x['display']['folded'] for x in a['segments'])
                capture(p, d/f'{name}-{n}.png')
                leave(p)


def run_notes(exe, d):
    # Run the original package test unmodified, redirecting only output and executable.
    from unittest.mock import patch
    import verify_packaged_reading as old

    with patch.object(old, 'ROOT', d), patch.object(old, 'open_reader', lambda *a: open_reader(*a, exe=exe)):
        old.main()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=R2/'final/win-unpacked/学术文献翻译工具.exe')
    parser.add_argument('--tag', default='final', type=lambda s: re.fullmatch(r'[a-zA-Z0-9_-]+', s).group())
    parser.add_argument('--pages', default=','.join(map(str, TARGETS)))
    parser.add_argument('--motion', default='reduce', choices=['reduce', 'no-preference'])
    parser.add_argument('jobs', nargs='+', choices=['replay', 'local', 'controls', 'boundary', 'simsun', 'real', 'mock', 'notes'])
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    for job in args.jobs:
        d = R2 / 'legacy' / args.tag / job
        d.mkdir(parents=True, exist_ok=True)
        manifest = {'exe': str(exe), 'motion': 'system' if job in ('mock', 'notes') else args.motion,
                    'asar': digest(exe.parent/'resources/app.asar'),
                    'index': digest(exe.parent/'resources/backend/frontend/index.html'), 'passed': False}
        save(d/'manifest.json', manifest)
        start = time.monotonic()
        if job == 'notes':
            run_notes(exe, d)
        else:
            with sync_playwright() as pw:
                if job in ('replay','local'):
                    regression(pw, exe, d, list(map(int, args.pages.split(','))), args.motion,
                               'api' if job == 'replay' else 'local')
                elif job in ('boundary','simsun'):
                    boundary(pw, exe, d, args.motion, job=='simsun')
                elif job == 'real':
                    with reader(pw, exe, args.motion) as p:
                        exercise(p, TMP/'grad-cam-v4.pdf', d, capture=False)
                elif job == 'mock':
                    check_packaged_api(pw, exe, d)
                elif job == 'controls':
                    controls(pw, exe, d, args.motion)
        manifest.update(passed=True, seconds=round(time.monotonic()-start, 2))
        save(d/'manifest.json', manifest)
        print('PASS', job, manifest['seconds'], flush=True)


if __name__ == '__main__':
    main()
