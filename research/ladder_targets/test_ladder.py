import json, math
import os
HERE = os.path.dirname(os.path.abspath(__file__))
R=json.load(open(os.path.join(HERE, "paths.json")))
def target(p):  # the owner's ladder, entry in cents
    c=round(p*100)
    if 55<=c<=60: return .82
    if 61<=c<=68: return .87
    if 69<=c<=75: return .92
    return None
def cost(r):
    p=r["price"]; return p+r["fee"]*p*(1-p)   # taker buy before kickoff
def stats(xs):
    n=len(xs); m=sum(xs)/n; sd=math.sqrt(sum((x-m)**2 for x in xs)/(n-1)); return n,m,1.96*sd/math.sqrt(n)
for band,(lo,hi) in {"55-60":(55,60),"61-68":(61,68),"69-75":(69,75),"all":(55,75)}.items():
    rs=[r for r in R if lo<=round(r["price"]*100)<=hi and target(r["price"])]
    hold=[]; lad=[]; diff=[]; hits=0; hit_lost=0; miss_won=0
    for r in rs:
        T=target(r["price"]); c=cost(r)
        hit=max(r["path"] or [0])>=T
        h=r["won"]/c-1; l=(T/c-1) if hit else h
        hits+=hit; hit_lost+= hit and not r["won"]
        hold.append(h); lad.append(l); diff.append(l-h)
    n,mh,eh=stats(hold); _,ml,el=stats(lad); _,md,ed=stats(diff)
    print(f"{band:6} n={n:3}  target hit {hits/n*100:4.0f}%  (of those, team then lost: {hit_lost})")
    print(f"        hold to end : {mh*100:+5.1f}% ±{eh*100:.1f}   wins {sum(1 for x in hold if x>0)/n*100:.0f}%")
    print(f"        ladder      : {ml*100:+5.1f}% ±{el*100:.1f}   wins {sum(1 for x in lad if x>0)/n*100:.0f}%")
    print(f"        ladder-hold : {md*100:+5.1f}% ±{ed*100:.1f} per trade")
