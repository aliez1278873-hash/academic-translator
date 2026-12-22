"""Run on disposable copies of a verified probe capture. No service calls."""
from copy import deepcopy
from test_coverage import refresh
from stage_coverage import evaluate
from safety_check import risk_scan


def exercise(src, scenes, pdf, base, ratio):
    results={}
    def trial(name,order=None,erase=True,space=True,damage=False):
        trial=deepcopy(scenes)
        page=trial[4]
        obj=page["nodes"][0]
        t=next(k for k in page['keep'] if k['id']=='p5k1')
        page['keep'].remove(t)
        ids=obj['lines']+[t['source']]
        text=obj['text'].splitlines()+[t['text']]
        order=order or range(len(ids))
        obj['lines']=[ids[i] for i in order]
        obj['text']='\n'.join(text[i] for i in order)
        obj['box'][3]=t['box'][3]
        if erase:obj['eraseBands']=[obj['erase'],t['box']]
        if space:obj['space']=obj['box'][:]
        if damage:obj['eraseBands']=[[*obj['box'][:3],page['nodes'][1]['box'][3]]]
        refresh(page)
        report=evaluate(src,trial)
        row=risk_scan(src,[page],pdf,base,ratio)[0]
        results[name]=dict(order=[e['stage'] for e in report['errors']],ink=row['own'],
                           risk=row['risk'],other=[e['other'] for e in row['neighbors'] if e['eraseInk']])
        return results[name]
    for name,order in [('first',[4,0,1,2,3]),('middle',[0,1,4,2,3]),('swap',[0,2,1,3,4])]:
        assert trial(name,order)['order']==['候选','任务']
    assert trial('erase',erase=False)['ink']['overlayRisk']>0
    assert trial('space',space=False)['ink']['outsideSpace']>0
    assert trial('neighbor',damage=True)['other']
    good=trial('bands')
    assert not good['risk'] and not good['order']
    for wrong in [True,False]:
        d=deepcopy(scenes[0])
        items=d['nodes']
        if wrong:items[0],items[1]=items[1],items[0]
        else:items.insert(1,items.pop(2))
        refresh(d)
        e=evaluate(src,[d]+scenes[1:])['errors']
        assert bool(e)==wrong
        results['reversedParts' if wrong else 'interleaving']=[x['stage'] for x in e]
    return results
