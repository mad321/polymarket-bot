# In-game price path (kickoff -> +3h) of every 55-75c team in the research dataset.
import os
HERE = os.path.dirname(os.path.abspath(__file__))
import json, time, datetime as dt, concurrent.futures as cf, requests, sys
R=json.load(open(os.path.join(HERE, "..", "pre_match_model", "market.json")))
games={}
for r in R: games.setdefault(r["slug"],[]).append(r)
# token ids: re-read from gamma by slug
S=requests.Session()
def tokens(slug):
    for _ in range(3):
        try:
            e=S.get("https://gamma-api.polymarket.com/events",params={"slug":slug},timeout=30).json()
            if not e: return {}
            out={}
            for m in e[0]["markets"]:
                if m.get("sportsMarketType")=="moneyline" and not str(m.get("groupItemTitle","")).startswith("Draw"):
                    out[m["groupItemTitle"]]=json.loads(m["clobTokenIds"])[0]
            return out
        except Exception: time.sleep(1)
    return {}
rows=[r for r in R if .55<=r["price"]<=.75]
slugs=sorted({r["slug"] for r in rows})
with cf.ThreadPoolExecutor(12) as ex: tok=dict(zip(slugs, ex.map(tokens, slugs)))
def path(r):
    t=tok.get(r["slug"],{}).get(r["team"])
    if not t: return None
    k=int(dt.datetime.fromisoformat(r["start"]).timestamp())
    for _ in range(3):
        try:
            h=S.get("https://clob.polymarket.com/prices-history",params={"market":t,"startTs":k,"endTs":k+3*3600,"fidelity":1},timeout=30)
            if h.status_code==429: time.sleep(2); continue
            return [p["p"] for p in h.json().get("history") or []]
        except Exception: time.sleep(1)
    return None
with cf.ThreadPoolExecutor(12) as ex: ps=list(ex.map(path, rows))
out=[{**r,"path":p} for r,p in zip(rows,ps) if p]
json.dump(out,open(os.path.join(HERE, "paths.json"),"w"))
print(len(rows),"rows",len(out),"with paths")
