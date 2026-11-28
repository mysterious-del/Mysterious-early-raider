import os, json, hashlib, time, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse
import requests

CHAINS = {
 "Solana": '"solana" OR "anchor-lang"',
 "Ethereum": '"ethereum" OR "solidity" OR "evm"',
 "Base": '"base chain" OR "base network"',
 "BNB Chain": '"BNB Chain" OR "BSC" OR "Binance Smart Chain"',
 "Arbitrum": '"Arbitrum" OR "Orbit chain"',
 "Optimism": '"Optimism" OR "OP Stack"',
 "Polygon": '"Polygon blockchain" OR "Polygon zkEVM"',
 "Avalanche": '"Avalanche blockchain" OR "Subnet EVM"',
 "Sui": '"Sui blockchain" OR "Move language"',
 "TON": '"TON blockchain" OR "Telegram TON"',
 "Cosmos": '"Cosmos SDK" OR "CosmWasm"',
 "Near": '"NEAR Protocol" OR "NEAR blockchain"',
}
ROOT=os.path.dirname(os.path.abspath(__file__))
SEEN=os.path.join(ROOT,"seen_multichain.json")
LEADS=os.path.join(ROOT,"multi_chain_leads.json")
BOT=os.getenv("BOT_TOKEN",""); CHAT=os.getenv("CHAT_ID","")
DAYS=int(os.getenv("LOOKBACK_DAYS","14"))
MIN=int(os.getenv("MIN_LEAD_SCORE","45"))
MAX=int(os.getenv("MAX_ALERTS_PER_RUN","8"))
S=requests.Session()
S.headers.update({"User-Agent":"MysteriousEarlyRadar/1.0","Accept":"application/vnd.github+json"})
if os.getenv("GITHUB_TOKEN"): S.headers["Authorization"]="Bearer "+os.environ["GITHUB_TOKEN"]

def now(): return datetime.now(timezone.utc)
def dt(v):
 try: return datetime.fromisoformat(v.replace("Z","+00:00")) if v else None
 except (ValueError,AttributeError): return None
def load(p,d):
 try:
  with open(p,encoding="utf-8") as f: return json.load(f)
 except (OSError,ValueError): return d
def save(p,v):
 t=p+".tmp"
 with open(t,"w",encoding="utf-8") as f: json.dump(v,f,indent=2,ensure_ascii=False)
 os.replace(t,p)

def search(chain,expr):
 cutoff=(now()-timedelta(days=DAYS)).date().isoformat()
 q=f"({expr}) created:>={cutoff} fork:false"
 try:
  r=S.get("https://api.github.com/search/repositories",params={"q":q,"sort":"updated","order":"desc","per_page":50},timeout=20)
  if r.status_code==403: print("GitHub rate limit/access restriction:",chain); return []
  r.raise_for_status(); return r.json().get("items",[])
 except (requests.RequestException,ValueError) as e:
  print("GitHub search failed:",chain,e); return []

def make_lead(chain,r):
 name=r.get("full_name",""); desc=(r.get("description") or "").strip()
 t=(name+" "+desc).lower()
 if not name or name.lower().endswith("/.github") or r.get("fork") or r.get("archived") or not desc: return None
 if any(x in t for x in ["crack","keygen","free download","course","tutorial","cheat sheet","trading bot download"]): return None
 created=dt(r.get("created_at")); pushed=dt(r.get("pushed_at"))
 if not created or created < now()-timedelta(days=DAYS) or (pushed and pushed < now()-timedelta(days=DAYS)): return None
 terms=["app","dapp","protocol","wallet","marketplace","game","defi","exchange","payment","testnet","mainnet","launch","platform","sdk","infrastructure","dashboard","bridge","staking","lending","dex","agent"]
 hits=[x for x in terms if x in t]
 if not hits: return None
 score=50; why=[chain+" ecosystem match","Recent repository with a product/build description"]
 if pushed and now()-pushed <= timedelta(days=3): score+=8; why.append("Updated within 3 days")
 elif pushed and now()-pushed <= timedelta(days=7): score+=4; why.append("Updated within 7 days")
 stars=int(r.get("stargazers_count") or 0)
 if stars<=15: score+=4; why.append("Low-star repository; visibility may be limited")
 owner=r.get("owner") or {}; url=r.get("html_url") or ""
 if not url: return None
 return {"id":hashlib.sha256(url.encode()).hexdigest()[:24],"ecosystem":chain,"project":name,"description":desc,"github_owner":owner.get("login"),"github_profile":owner.get("html_url"),"repository":url,"created_at":r.get("created_at"),"last_updated":r.get("pushed_at"),"stars":stars,"score":min(score,100),"signals":why,"possible_x_profile":None,"verification":"Potential builder/project lead only. GitHub ownership does not prove founder status; verify before outreach."}

def find_x(owner,project):
 for q in [f'site:x.com/{owner} (web3 OR crypto OR blockchain)',f'site:x.com "{project}" (web3 OR crypto OR blockchain)']:
  try:
   u="https://www.bing.com/search?format=rss&q="+quote(q)
   r=S.get(u,headers={"Accept":"application/rss+xml, application/xml"},timeout=15)
   if r.status_code!=200: continue
   for item in ET.fromstring(r.text).findall(".//item"):
    link=(item.findtext("link") or "").strip(); title=(item.findtext("title") or "").strip()
    p=urlparse(link); parts=[x for x in p.path.split("/") if x]
    if p.netloc.lower().replace("www.","") in ("x.com","twitter.com") and parts and parts[0].lower() not in ("home","search","explore","i","intent","share"):
     return {"url":"https://x.com/"+parts[0],"evidence":title[:160],"status":"Possible match — verify manually"}
  except (requests.RequestException,ET.ParseError,ValueError): pass
  time.sleep(.3)
 return None

def send(x):
 if not BOT or not CHAT: print("Telegram secrets missing"); return False
 m=("MYSTERIOUS EARLY RADAR — MULTI-CHAIN LEAD\\n\\n"
    f"Score: {x['score']}/100\\nEcosystem: {x['ecosystem']}\\nProject: {x['project']}\\n"
    f"GitHub owner: @{x.get('github_owner') or 'Unknown'}\\nGitHub profile: {x.get('github_profile') or 'Unavailable'}\\n"
    f"Possible X: {(x.get('possible_x_profile') or {}).get('url','Not found (unverified)')}\\n"
    f"Description: {x['description']}\\nRepository: {x['repository']}\\n"
    f"Created: {x.get('created_at')}\\nUpdated: {x.get('last_updated')}\\nStars: {x.get('stars')}\\n\\n"
    "Signals:\\n- "+"\\n- ".join(x["signals"])+"\\n\\n"+x["verification"])
 try:
  r=S.post(f"https://api.telegram.org/bot{BOT}/sendMessage",json={"chat_id":CHAT,"text":m,"disable_web_page_preview":True},timeout=20)
  r.raise_for_status(); return r.json().get("ok") is True
 except (requests.RequestException,ValueError) as e: print("Telegram failed:",e); return False

def main():
 seen=load(SEEN,{}); history=load(LEADS,[])
 if not isinstance(seen,dict): seen={}
 if not isinstance(history,list): history=[]
 old={x.get("id"):x for x in history if isinstance(x,dict) and x.get("id")}
 found={}
 for chain,expr in CHAINS.items():
  batch=search(chain,expr); print(chain,"raw repos:",len(batch))
  for r in batch:
   x=make_lead(chain,r)
   if x and x["score"]>=MIN: found[x["id"]]=x
  time.sleep(1)
 ranked=sorted(found.values(),key=lambda x:(x["score"],x.get("last_updated") or ""),reverse=True)
 fresh=[x for x in ranked if x["id"] not in old]
 for i,x in enumerate(fresh):
  if i<MAX:
   xmatch=find_x(x.get("github_owner") or "",x["project"].split("/",1)[-1])
   if xmatch: x["possible_x_profile"]=xmatch
  x["first_seen_at"]=now().isoformat(); x["delivery_state"]="PENDING"; old[x["id"]]=x
  seen[x["id"]]={"sent":False,"first_seen_at":x["first_seen_at"],"repository":x["repository"]}
 pending=sorted([x for x in old.values() if x.get("delivery_state")=="PENDING" and not seen.get(x["id"],{}).get("sent")],key=lambda x:x.get("score",0),reverse=True)
 sent=0
 for x in pending[:MAX]:
  if send(x):
   x["delivery_state"]="SENT"; seen.setdefault(x["id"],{})["sent"]=True; sent+=1
  else: break
 save(SEEN,seen); save(LEADS,list(old.values())[-5000:])
 print(f"Fresh leads: {len(fresh)} | pending: {len(pending)} | sent: {sent}")
 print("Verify projects, founders and possible X profiles manually before outreach.")

if __name__=="__main__": main()
