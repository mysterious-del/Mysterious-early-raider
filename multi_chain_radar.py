import os, json, hashlib, time, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlparse
from html.parser import HTMLParser
import requests

CHAINS = {
    "Solana":"solana", "Ethereum":"ethereum", "Base":"base blockchain",
    "BNB Chain":'"BNB Chain"', "Arbitrum":"arbitrum", "Optimism":"optimism",
    "Polygon":"polygon blockchain", "Avalanche":"avalanche blockchain",
    "Sui":"sui blockchain", "TON":"ton blockchain", "Cosmos":"cosmos sdk",
    "Near":"near protocol"
}
ROOT=os.path.dirname(os.path.abspath(__file__))
SEEN=os.path.join(ROOT,"seen_multichain.json")
LEADS=os.path.join(ROOT,"multi_chain_leads.json")
BOT=os.getenv("BOT_TOKEN",""); CHAT=os.getenv("CHAT_ID","")
DAYS=int(os.getenv("LOOKBACK_DAYS","14")); MIN=int(os.getenv("MIN_LEAD_SCORE","45"))
MAX=int(os.getenv("MAX_ALERTS_PER_RUN","8"))
S=requests.Session()
S.headers.update({"User-Agent":"MysteriousEarlyRadar/2.0","Accept":"application/vnd.github+json"})
if os.getenv("GITHUB_TOKEN"): S.headers["Authorization"]="Bearer "+os.environ["GITHUB_TOKEN"]

class LinkParser(HTMLParser):
    def __init__(self): super().__init__(); self.links=[]
    def handle_starttag(self, tag, attrs):
        if tag=="a":
            href=dict(attrs).get("href","")
            if href: self.links.append(href)

def now(): return datetime.now(timezone.utc)
def parse_dt(v):
    try: return datetime.fromisoformat(v.replace("Z","+00:00")) if v else None
    except (ValueError,AttributeError): return None
def load(path, default):
    try:
        with open(path,encoding="utf-8") as f: return json.load(f)
    except (OSError,ValueError): return default
def save(path,data):
    tmp=path+".tmp"
    with open(tmp,"w",encoding="utf-8") as f: json.dump(data,f,indent=2,ensure_ascii=False)
    os.replace(tmp,path)
def x_profile(url):
    try:
        u=urlparse(url); host=u.netloc.lower().replace("www.","")
        parts=[x for x in u.path.split("/") if x]
        if host in ("x.com","twitter.com") and parts and parts[0].lower() not in ("home","search","explore","i","intent","share","hashtag"):
            return "https://x.com/"+parts[0]
    except Exception: pass
    return None

def find_x(owner, project):
    if owner:
        # Public GitHub social links are the strongest free match.
        try:
            r=S.get(f"https://api.github.com/users/{owner}/social_accounts",timeout=15)
            if r.ok:
                for item in r.json():
                    link=x_profile(item.get("url",""))
                    if link: return {"url":link,"confidence":"High","evidence":"Explicit GitHub social-account link"}
        except (requests.RequestException,ValueError): pass
        # Also inspect the public website linked from the GitHub profile.
        try:
            r=S.get(f"https://api.github.com/users/{owner}",timeout=15)
            site=(r.json().get("blog") or "").strip() if r.ok else ""
            if site:
                if not site.startswith(("http://","https://")): site="https://"+site
                page=S.get(site,timeout=12)
                if page.ok and "text/html" in page.headers.get("Content-Type",""):
                    parser=LinkParser(); parser.feed(page.text[:400000])
                    for href in parser.links:
                        link=x_profile(href)
                        if link: return {"url":link,"confidence":"High","evidence":"Explicit X link on GitHub owner's website"}
        except (requests.RequestException,ValueError): pass
    # Search-index matches are only candidates, never verified identities.
    queries=[f'site:x.com/{owner} (web3 OR crypto OR blockchain)',
             f'site:x.com "{project}" (web3 OR crypto OR blockchain)']
    for q in queries:
        try:
            r=S.get("https://www.bing.com/search",params={"format":"rss","q":q},
                    headers={"Accept":"application/rss+xml, application/xml"},timeout=15)
            if r.status_code==200:
                root=ET.fromstring(r.text)
                for item in root.findall(".//item"):
                    link=x_profile(item.findtext("link") or "")
                    if link:
                        return {"url":link,"confidence":"Low",
                                "evidence":(item.findtext("title") or "")[:150]}
        except (requests.RequestException,ET.ParseError,ValueError): pass
        time.sleep(.25)
    return None

def search(chain,expr):
    cutoff=(now()-timedelta(days=DAYS)).date().isoformat()
    try:
        r=S.get("https://api.github.com/search/repositories",
                params={"q":f"{expr} created:>={cutoff} fork:false","sort":"updated","order":"desc","per_page":50},timeout=20)
        if r.status_code==403: print("GitHub rate limit/access restriction:",chain); return []
        r.raise_for_status(); return r.json().get("items",[])
    except (requests.RequestException,ValueError) as e:
        print("GitHub search failed:",chain,e); return []

def make_lead(chain,r):
    name=r.get("full_name",""); desc=(r.get("description") or "").strip()
    text=(name+" "+desc).lower()
    if not name or name.lower().endswith("/.github") or r.get("fork") or r.get("archived") or not desc: return None
    if any(w in text for w in ("crack","keygen","free download","course","tutorial","cheat sheet","trading bot download")): return None
    created=parse_dt(r.get("created_at")); pushed=parse_dt(r.get("pushed_at"))
    if not created or created<now()-timedelta(days=DAYS) or (pushed and pushed<now()-timedelta(days=DAYS)): return None
    terms=("app","dapp","protocol","wallet","marketplace","game","defi","exchange","payment","testnet","mainnet","launch","platform","sdk","infrastructure","dashboard","bridge","staking","lending","dex","agent")
    if not any(w in text for w in terms): return None
    score=45; signals=[f"{chain} ecosystem match","Recent repository with a product/build description"]
    if pushed and now()-pushed<=timedelta(days=3): score+=8; signals.append("Updated within 3 days")
    elif pushed and now()-pushed<=timedelta(days=7): score+=4; signals.append("Updated within 7 days")
    stars=int(r.get("stargazers_count") or 0)
    if stars>15: score+=4; signals.append("Some early GitHub interest")
    owner=r.get("owner") or {}; url=r.get("html_url") or ""
    if not url: return None
    return {"id":hashlib.sha256(url.encode()).hexdigest()[:24],"ecosystem":chain,"project":name,
            "description":desc,"github_owner":owner.get("login"),"github_profile":owner.get("html_url"),
            "repository":url,"homepage":r.get("homepage") or None,"created_at":r.get("created_at"),
            "last_updated":r.get("pushed_at"),"stars":stars,"project_score":min(score,100),
            "outreach_score":0,"signals":signals,"possible_x_profile":None,
            "verification":"Potential builder/project lead only. GitHub ownership does not prove founder status; verify before outreach."}

def qualify(x):
    score=x["project_score"]; reasons=[]; match=x.get("possible_x_profile")
    if match:
        if match["confidence"]=="High": score+=12; reasons.append("Explicit X link on public GitHub profile/site")
        else: score+=3; reasons.append("Possible X account found in search index; manually verify")
    if x.get("homepage"): score+=5; reasons.append("Project lists a website/demo to investigate")
    if x["stars"]<=2: reasons.append("Very early GitHub footprint; visibility is not proven")
    x["outreach_score"]=min(score,100)
    x["outreach_signals"]=reasons or ["Manually assess social presence and product progress"]
    return x

def send(x):
    if not BOT or not CHAT: print("Telegram secrets missing"); return False
    m=x.get("possible_x_profile")
    msg=("MYSTERIOUS EARLY RADAR â MULTI-CHAIN LEAD\\n\\n"
         f"Outreach score: {x['outreach_score']}/100 | Project score: {x['project_score']}/100\\n"
         f"Ecosystem: {x['ecosystem']}\\nProject: {x['project']}\\n"
         f"GitHub owner: @{x.get('github_owner') or 'Unknown'}\\nGitHub profile: {x.get('github_profile') or 'Unavailable'}\\n"
         f"Possible X: {m['url'] if m else 'Not found'}\\n"
         f"X confidence: {m['confidence'] if m else 'No match'}\\n"
         f"X evidence: {m['evidence'] if m else 'None'}\\n"
         f"Website/demo: {x.get('homepage') or 'Not listed'}\\n"
         f"Description: {x['description']}\\nRepository: {x['repository']}\\n"
         f"Created: {x.get('created_at')} | Updated: {x.get('last_updated')}\\nStars: {x.get('stars')}\\n\\n"
         "Outreach signals:\\n- "+"\\n- ".join(x["outreach_signals"])+"\\n\\n"+x["verification"])
    try:
        r=S.post(f"https://api.telegram.org/bot{BOT}/sendMessage",
                 json={"chat_id":CHAT,"text":msg,"disable_web_page_preview":True},timeout=20)
        r.raise_for_status(); return r.json().get("ok") is True
    except (requests.RequestException,ValueError) as e: print("Telegram failed:",e); return False

def main():
    seen=load(SEEN,{}); history=load(LEADS,[])
    if not isinstance(seen,dict): seen={}
    if not isinstance(history,list): history=[]
    old={v.get("id"):v for v in history if isinstance(v,dict) and v.get("id")}
    found={}
    for chain,expr in CHAINS.items():
        repos=search(chain,expr); print(chain,"raw repos:",len(repos))
        for repo in repos:
            lead=make_lead(chain,repo)
            if lead and lead["project_score"]>=MIN: found[lead["id"]]=lead
        time.sleep(1)
    ranked=sorted(found.values(),key=lambda v:(v["project_score"],v.get("last_updated") or ""),reverse=True)
    fresh=[v for v in ranked if v["id"] not in old]
    # X lookup is limited to the strongest new leads to respect public free-source limits.
    for lead in fresh[:MAX*2]:
        lead["possible_x_profile"]=find_x(lead.get("github_owner"),lead["project"].split("/",1)[-1])
        qualify(lead)
    for lead in fresh:
        if not lead.get("outreach_score"): qualify(lead)
        lead["first_seen_at"]=now().isoformat(); lead["delivery_state"]="PENDING"; old[lead["id"]]=lead
        seen[lead["id"]]={"sent":False,"first_seen_at":lead["first_seen_at"],"repository":lead["repository"]}
    pending=sorted([v for v in old.values() if v.get("delivery_state")=="PENDING" and not seen.get(v["id"],{}).get("sent")],
                   key=lambda v:v.get("outreach_score",v.get("project_score",0)),reverse=True)
    sent=0
    for lead in pending[:MAX]:
        if send(lead):
            lead["delivery_state"]="SENT"; seen.setdefault(lead["id"],{})["sent"]=True; sent+=1
        else: break
    save(SEEN,seen); save(LEADS,list(old.values())[-5000:])
    print(f"Fresh leads: {len(fresh)} | pending: {len(pending)} | sent: {sent}")
    print("X matches are evidence-labelled. Verify project, founder and outreach fit manually.")

if __name__=="__main__": main()
