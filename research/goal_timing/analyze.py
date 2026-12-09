import json, statistics as S
import os
L=json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "goals.json")))
def at(pts,t):
    v=pts[0][1]
    for x,p in pts:
        if x<=t: v=p
        else: break
    return v
def cross(pts,level,up):
    for x,p in pts:
        if (p>=level if up else p<=level): return x
    return None
res=[]
for g in L:
    T={}
    for team,pts in g["prices"].items():
        pts=sorted(pts); T[team]=(pts, pts[0][1], S.median([p for x,p in pts if x>=45] or [pts[-1][1]]))
    (cn,(cp,c0,c1)),(sn,(sp,s0,s1))=sorted(T.items(), key=lambda kv:kv[1][2]-kv[1][1])
    mv=s1-s0
    if mv<0.05: continue
    t50=cross(sp, s0+mv/2, True); t10=cross(sp, s0+mv*0.1, True); t90=cross(sp, s0+mv*0.9, True)
    res.append({"g":g,"mv":mv,"t10":t10,"t50":t50,"t90":t90,"c0":c0,"c1":c1,"cp":cp,"s0":s0})
n=len(res); print("goals with the scorer's price up >=5c in the window:", n, "of", len(L))
q=lambda xs: [round(v,1) for v in S.quantiles([x for x in xs if x is not None],n=4)]
print("10% of the move at  (s vs score feed) quartiles", q([r["t10"] for r in res]))
print("half of the move at                   quartiles", q([r["t50"] for r in res]))
print("90% of the move at                    quartiles", q([r["t90"] for r in res]))
print("half the move done BEFORE the score feed:", sum(1 for r in res if r["t50"] is not None and r["t50"]<0), "of", n)
print("half the move done more than 30 s before:", sum(1 for r in res if r["t50"] is not None and r["t50"]<-30))
print("move done 0-5 s after the feed (a bot on the feed could beat it):", sum(1 for r in res if r["t50"] is not None and 0<=r["t50"]<=5))
# speed of the jump: time from 10% to 90%
sp=[r["t90"]-r["t10"] for r in res if r["t10"] is not None and r["t90"] is not None]
print("10%->90% of the jump takes (s): median", round(S.median(sp),1), "| under 5 s:", sum(1 for x in sp if x<=5), "of", len(sp))
# favourites conceding
fav=[r for r in res if r["c0"]>=0.5]
dr=[(r["c0"]-r["c1"])/r["c0"] for r in fav]
print("\nfavourites (>=50c) that conceded:", len(fav), "| drop median", round(S.median(dr)*100), "%",
      "| drop >=20%:", sum(1 for x in dr if x>=.2))
gaps=[]
for r in fav:
    if (r["c0"]-r["c1"])/r["c0"]<.2: continue
    lvl=r["c0"]*0.8; pts=r["cp"]; t=cross(pts,lvl,False)
    if t is None: continue
    prev=[p for x,p in pts if x<t]; first=[p for x,p in pts if x==t][0]
    gaps.append((prev[-1] if prev else r["c0"], first, t))
if gaps:
    print("  -20% level: last price above it -> first price below it (cents), each:",
          [f"{a*100:.0f}->{b*100:.0f}" for a,b,t in gaps])
    print("  first price under the stop was already this far under it (median, in % of pre-goal price):",
          round(S.median([(r_c0*0.8-b)/r_c0*100 for (a,b,t),r_c0 in zip(gaps,[r['c0'] for r in fav if (r['c0']-r['c1'])/r['c0']>=.2])]),1))
# after the jump
rev=[(at(r["cp"],75)-at(r["cp"],(r["t90"] or 0)+5))*100 for r in res if r["t90"] is not None and r["t90"]<60]
print("\nconceding team, from 5 s after the jump to +75 s (cents): median", round(S.median(rev),1),
      "| up", sum(1 for x in rev if x>0.5), "| down", sum(1 for x in rev if x<-0.5), "| n", len(rev))
