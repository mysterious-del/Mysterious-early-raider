import os
import json
import re
from collections import Counter
import hashlib
import html
from urllib.parse import urlparse
from datetime import datetime, timezone
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
STATE_FILE = "dev_finder_seen.json"
MAX_ALERTS = int(os.getenv("MAX_ALERTS_PER_RUN", "8"))
session = requests.Session()
session.headers.update({"User-Agent": "MysteriousDevFinder/1.0"})

QUERIES = [
    'site:x.com ("community manager" OR moderator) (crypto OR web3 OR solana) (hiring OR looking OR wanted)',
    'site:x.com (moderator OR "community moderator") (crypto OR web3 OR solana) (hiring OR looking OR team)',
    'site:x.com (KOL OR influencer OR shiller OR raider) (crypto OR web3 OR solana) (campaign OR hiring OR looking OR "DM me")',
    'site:x.com ("ambassador program" OR "community team" OR contributors) (web3 OR crypto OR solana)',
    'site:x.com (Solana OR web3 OR crypto) ("DM me" OR "reach out" OR "looking for") (community OR moderator OR growth)',
    'site:twitter.com ("community manager" OR moderator) (crypto OR web3 OR solana) (hiring OR looking OR wanted)',
    'site:x.com ("we are hiring" OR "join our team" OR "looking for") (crypto OR web3 OR solana) (community OR marketing OR growth)',
    'site:x.com (Solana OR web3 OR crypto) ("looking for moderator" OR "community manager" OR KOL OR ambassador)'
]
INTENT = [
    "looking for", "hiring", "we are hiring", "we're hiring", "join our team",
    "community manager", "community moderator", "moderator", "ambassador",
    "kol", "marketing", "growth partner", "contributors", "shiller",
    "raider", "community team", "dm me", "reach out"
]
NOISE = ["course", "tutorial", "airdrop", "giveaway", "signals", "job board", "salary survey"]

def clean(s):
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()

def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return set(data if isinstance(data, list) else [])
    except (OSError, ValueError):
        return set()

def save_seen(seen):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, indent=2)

def get_handle(url, title="", description=""):
    # Search RSS results sometimes place the X URL in the title/snippet.
    candidates = [url, title, description]
    for value in candidates:
        match = re.search(r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/([A-Za-z0-9_]{1,15})(?:/status/\d+)?", value or "", re.I)
        if match and match.group(1).lower() not in ("search", "home", "explore", "i", "intent"):
            return match.group(1)
    try:
        p = urlparse(url)
        host = p.netloc.lower().replace("www.", "")
        if host not in ("x.com", "twitter.com"):
            return ""
        parts = [x for x in p.path.split("/") if x]
        if parts and parts[0].lower() not in ("search", "home", "explore", "i", "intent"):
            return parts[0] if re.fullmatch(r"[A-Za-z0-9_]{1,15}", parts[0]) else ""
    except Exception:
        pass
    return ""

def search(query):
    """Search using Tavily, restricting results to direct X/Twitter domains."""
    headers = {"Content-Type": "application/json"}
    if TAVILY_API_KEY:
        headers["Authorization"] = f"Bearer {TAVILY_API_KEY}"
    else:
        # Tavily supports limited keyless Search access for testing.
        headers["X-Tavily-Access-Mode"] = "keyless"

    payload = {
        "query": query,
        "search_depth": "basic",
        "topic": "general",
        "max_results": 20,
        "include_answer": False,
        "include_raw_content": False,
        "include_domains": ["x.com", "twitter.com"],
        "include_domains_mode": "restrict",
        "language": "en"
    }
    try:
        r = session.post(
            "https://api.tavily.com/search",
            headers=headers,
            json=payload,
            timeout=30
        )
        if r.status_code != 200:
            print("Tavily search HTTP", r.status_code, r.text[:240])
            return []
        data = r.json()
        rows = []
        for item in data.get("results", []):
            rows.append({
                "title": clean(item.get("title", "")),
                "url": clean(item.get("url", "")),
                "description": clean(item.get("content", "")),
                "date": clean(item.get("published_date", "") or "")
            })
        return rows
    except (requests.RequestException, ValueError) as e:
        print("Tavily search error:", str(e)[:200])
        return []

def is_x_source(url):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com")
    except Exception:
        return False

def score(row):
    text = (row["title"] + " " + row["description"]).lower()
    points = sum(2 for word in INTENT if word in text)
    if any(word in text for word in NOISE):
        points -= 5
    if "web3" in text or "crypto" in text or "solana" in text or "token" in text:
        points += 2
    if get_handle(row["url"]):
        points += 2
    return points

def send(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("Missing BOT_TOKEN or CHAT_ID; printing alert only.")
        print(message)
        return False
    try:
        r = session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": CHAT_ID, "text": message, "disable_web_page_preview": True},
            timeout=20
        )
        print("Telegram:", r.status_code, r.text[:180])
        return r.ok
    except requests.RequestException as e:
        print("Telegram error:", str(e)[:160])
        return False

def main():
    seen = load_seen()
    candidates = {}
    total_results = 0
    direct_x_results = 0
    rejected_hosts = Counter()
    low_score = 0
    query_diagnostics = []
    for query in QUERIES:
        rows = search(query)
        total_results += len(rows)
        query_x_results = sum(1 for row in rows if is_x_source(row["url"]))
        query_diagnostics.append({
            "query": query,
            "results": len(rows),
            "direct_x_results": query_x_results
        })
        for row in rows:
            url = row["url"]
            if not url:
                rejected_hosts["(empty URL)"] += 1
                continue
            if not is_x_source(url):
                host = urlparse(url).netloc.lower() or "(no host)"
                rejected_hosts[host] += 1
                continue
            direct_x_results += 1
            if url in candidates or url in seen:
                continue
            row["score"] = score(row)
            row["handle"] = get_handle(url)
            if row["score"] >= 4:
                candidates[url] = row
            else:
                low_score += 1

    print("Dev Finder query diagnostics:", json.dumps(query_diagnostics, indent=2))
    print("Dev Finder diagnostics:", json.dumps({
        "search_results_total": total_results,
        "direct_x_results": direct_x_results,
        "rejected_result_hosts": dict(rejected_hosts.most_common(10)),
        "direct_x_results_below_score_threshold": low_score
    }, indent=2))

    ranked = sorted(candidates.values(), key=lambda x: x["score"], reverse=True)
    sent = 0
    for row in ranked:
        if sent >= MAX_ALERTS:
            break
        handle = "@" + row["handle"] if row["handle"] else "Not extracted — open the source link"
        msg = (
            "🕵️ MYSTERIOUS DEV FINDER\n\n"
            f"Lead: {row['title']}\n"
            f"X: {handle}\n"
            f"Match score: {row['score']}\n"
            f"Context: {row['description'][:500] or 'No snippet returned'}\n"
            f"Found: {row['date'] or 'Date unavailable'}\n"
            f"Link: {row['url']}"
        )
        if send(msg):
            seen.add(row["url"])
            sent += 1

    save_seen(seen)
    print(json.dumps({
        "checked_queries": len(QUERIES),
        "new_candidates": len(ranked),
        "alerts_sent": sent,
        "seen_total": len(seen),
        "checked_at_utc": datetime.now(timezone.utc).isoformat()
    }, indent=2))

if __name__ == "__main__":
    main()
