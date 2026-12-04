import os,re,json,hashlib,time,html,xml.etree.ElementTree as ET
from datetime import datetime,timezone
from urllib.parse import urlparse,unquote
import requests

ROOT=os.path.dirname(os.path.abspath(__file__))
SEEN=os.path.join(ROOT,"seen_x_projects.json")
LEADS=os.path.join(ROOT,"x_project_leads.json")
BOT=os.getenv("BOT_TOKEN",""); CHAT=os.getenv("CHAT_ID","")
MAX=int(os.getenv("MAX_ALERTS_PER_RUN","8"))
S=requests.Session()
S.headers.update({"User-Agent":"Mozilla/5.0 MysteriousXHunter/1.0","Accept":"application/rss+xml, application/xml"})
CHAINS=['"Solana" OR "$SOL"','"Base chain" OR "Base network"','"Ethereum" OR "$ETH"','"BNB Chain" OR "BSC"','"Sui network" OR "$SUI"','"TON ecosystem"','"Arbitrum" OR "Optimism"','"Avalanche" OR "Polygon"','"Monad" OR "Berachain" OR "Aptos"']
LAUNCH=['"launching soon"','"token launch"','"fair launch"','"stealth launch"','"CA soon"','"contract address soon"','"presale live"','"presale soon"','"launch date"','"memecoin launch"']
UTILITY=['"utility token"','"token planned"','"token coming"','"TGE"','"token generation event"','"launching a token"']
NOISE=["job","hiring","course","tutorial","giveaway only","airdrop checker","price prediction","signals group","trading bot","bounty submission"]
def now(): return datetime.now(timezone.utc).isoformat()
def load(p,d):
 try:
  with open(p,encoding="utf-8") as f:return json.load(f)
 except (OSError,ValueError):return d
def save(p,d):
 t=p+".tmp"
 with open(t,"w",encoding="utf-8") as f:json.dump(d,f,indent=2,ensure_ascii=False)
 os.replace(t,p)
def clean(s):return re.sub(r"\\s+"," ",html.unescape(s or "")).strip()
def get_handle(url):
 try:
  u=urlparse(url); host=u.netloc.lower().replace("www.",""); parts=[unquote(x) for x in u.path.split("/") if x]
  if host not in ("x.com","twitter.com") or not parts:return None
  if parts[0].lower() in {"home","search","explore","i","intent","share","hashtag","login"}:return None
  if len(parts)>1 and parts[1].lower()!="status":return None
  return parts[0]
 except Exception:return None
def queries():
 out=[]
 for c in CHAINS:
  out += [f'site:x.com "{t}" ({c})' for t in LAUNCH]
  out += [f'site:x.com "{t}" ({c})' for t in UTILITY]
 return out+['site:x.com "CA soon" crypto launch','site:x.com "fair launch" memecoin','site:x.com "stealth launch" token','site:x.com "launching soon" crypto project','site:x.com "TGE" token upcoming']
def search(q):
 try:
  r=S.get("https://www.bing.com/search",params={"format":"rss","q":q},timeout=18)
  if r.status_code!=200:return []
  root=ET.fromstring(r.text); out=[]
  for it in root.findall(".//item"):
   out.append({"title":clean(it.findtext("title")),"url":clean(it.findtext("link")),"snippet":clean(it.findtext("description")),"date":clean(it.findtext("pubDate"))})
  return out
 except Exception:return []
def candidate(it):
 h=get_handle(it["url"])
 if not h:return None
 evidence=clean(it["title"]+" "+it["snippet"]); t=evidence.lower()
 if any(x in t for x in NOISE):return None
 launch=[x for x in LAUNCH if x.strip('"') in t]
 utility=[x for x in UTILITY if x.strip('"') in t]
 token=[x for x in ["token","memecoin","meme coin","ticker","contract address","ca soon","presale","tge"] if x in t]
 chains=[x for x in ["solana","base","ethereum","bnb","bsc","sui","ton","arbitrum","optimism","avalanche","polygon","monad","berachain","aptos"] if x in t]
 if not (launch or utility or token) or not any(x in t for x in ["project","token","memecoin","meme coin","protocol","app","platform","community","presale","launch"]):return None
 score=30; reasons=[]
 if launch:score+=min(25,10+5*len(launch));reasons.append("Explicit launch language")
 if utility:score+=12;reasons.append("Utility project mentions planned token/TGE")
 if token:score+=min(15,5*len(token));reasons.append("Token/memecoin terminology")
 if chains:score+=5;reasons.append("Ecosystem: "+", ".join(sorted(set(chains))))
 post=it["url"] if "/status/" in it["url"] else None
 if post:score+=5;reasons.append("Public X post URL")
 return {"id":hashlib.sha256(h.lower().encode()).hexdigest()[:24],"x_handle":h,"x_profile":"https://x.com/"+h,"source_post":post,"evidence":evidence[:700],"search_date":it["date"] or None,"ecosystems":sorted(set(chains)),"launch_signals":launch,"utility_token_signals":utility,"score":min(score,100),"reasons":reasons,"first_seen":now(),"status":"PENDING","note":"Public search-index candidate only. Account age, followers, ownership and launch authenticity are not verified."}
def send(x):
 if not BOT or not CHAT:print("Telegram secrets missing");return False
 msg=("MYSTERIOUS X HUNTER — EARLY TOKEN PROJECT\\n\\n"+f"Priority: {x['score']}/100\\nAccount: @{x['x_handle']}\\nX: {x['x_profile']}\\nPost: {x.get('source_post') or 'Not available'}\\nEcosystem: {', '.join(x['ecosystems']) or 'Unknown'}\\nLaunch signals: {', '.join(x['launch_signals']) or 'None'}\\nUtility-token signals: {', '.join(x['utility_token_signals']) or 'None'}\\nEvidence: {x['evidence']}\\nSearch date: {x.get('search_date') or 'Unavailable'}\\n\\nWhy flagged:\\n- "+"\\n- ".join(x['reasons'])+"\\n\\n"+x['note'])
 try:
  r=S.post(f"https://api.telegram.org/bot{BOT}/sendMessage",json={"chat_id":CHAT,"text":msg,"disable_web_page_preview":True},timeout=20);r.raise_for_status();return r.json().get("ok") is True
 except Exception as e:print("Telegram failed:",e);return False
def main():
 seen=load(SEEN,{}); hist=load(LEADS,[])
 if not isinstance(seen,dict):seen={}
 if not isinstance(hist,list):hist=[]
 old={x.get("id"):x for x in hist if isinstance(x,dict) and x.get("id")}
 found={}
 qs=queries();print("Search queries:",len(qs))
 for i,q in enumerate(qs,1):
  for it in search(q):
   x=candidate(it)
   if x:
    k=x["x_handle"].lower()
    if k not in found or x["score"]>found[k]["score"]:found[k]=x
  if i%10==0:print(f"Queries {i}/{len(qs)}; unique accounts {len(found)}")
  time.sleep(.2)
 fresh=[x for k,x in found.items() if k not in seen]
 for x in fresh:
  old[x["id"]]=x;seen[x["x_handle"].lower()]={"first_seen":x["first_seen"],"sent":False}
 pending=sorted([x for x in old.values() if x.get("status")=="PENDING" and not seen.get(x.get("x_handle","").lower(),{}).get("sent")],key=lambda x:x.get("score",0),reverse=True)
 sent=0
 for x in pending[:MAX]:
  if send(x):x["status"]="SENT";seen.setdefault(x["x_handle"].lower(),{})["sent"]=True;sent+=1
  else:break
 save(SEEN,seen);save(LEADS,list(old.values())[-5000:])
 print(f"Unique accounts: {len(found)} | Fresh: {len(fresh)} | Pending: {len(pending)} | Sent: {sent}")
 print("Public Bing-indexed X pages only; not full X API coverage.")
if __name__=="__main__":main()
