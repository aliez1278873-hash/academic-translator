"""Mutate in-memory copies only, including identities not recoverable from final blocks."""
from copy import deepcopy
from run_manager import check, read
from probe_browser import edit
from probe_map import bind


def injections(pages,live,events,regions,ratio):
    results=[]
    def reject(name,func,fragment):
        try:
            func()
        except ValueError as err:
            check(fragment in str(err),"unexpected reason: "+str(err))
            results.append(dict(case=name,detected=True,reason=str(err)))
            return
        raise AssertionError("missed "+name)

    def exercise(name,change,fragment):
        p=deepcopy(pages[6])
        hist=read(live/"live-7.json")
        change(p,hist)
        reject(name,lambda:bind(p,hist,events,regions,ratio),fragment)
    exercise("missing raw reason",lambda p,h:p["raw"][0].update(reason="unclassified"),"unclassified")
    exercise("line order",lambda p,h:p["lines"].reverse(),"reading order")
    exercise("lost glyph",lambda p,h:p["lines"][0]["runs"].pop(),"run order")
    exercise("wrong keep",lambda p,h:next(l for l in p["lines"] if l.get("passing")).update(passing=[]),"keep decision")
    exercise("first vs other",lambda p,h:next(z for z in p["nodes"] if len(z["intersections"])>1).update(first="bad"),"first hit")
    exercise("task skipped",lambda p,h:p["tasks"].pop(),"task order")
    exercise("history changed",lambda p,h:h["issues"].pop(),"historical output")
    exercise("tail text",lambda p,h:next(g for g in p["glyphs"] if g["id"]==p["tails"][0]["glyph"]).update(str="foreign"),"ambiguous retained")
    reject("anchor drift",lambda:edit("a a","a","b"),"anchor drift")
    return results
