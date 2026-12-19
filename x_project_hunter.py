import os, re, json, hashlib, time, html, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlparse, unquote, parse_qs
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
SEEN = os.path.join(ROOT, "seen_x_projects.json")
LEADS = os.path.join(ROOT, "x_project_leads.json")
BOT = os.getenv("BOT_TOKEN", "")
CHAT = os.getenv("CHAT_ID", "")
MAX = int(os.getenv("MAX_ALERTS_PER_RUN", "8"))
S = requests.Session()
S.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"})

CHAINS = [
    '"Solana" OR "$SOL"', '"Base chain" OR "Base network"', '"Ethereum" OR "$ETH"',
    '"BNB Chain" OR "BSC"', '"Sui" OR "$SUI"', '"TON" OR "The Open Network"',
    '"Arbitrum" OR "Optimism"', '"Avalanche" OR "Polygon"',
    '"Monad" OR "Berachain" OR "Aptos"'
]
LAUNCH_GROUP = '("memecoin" OR "meme coin" OR "fair launch" OR "stealth launch" OR "token launch" OR "CA soon" OR presale OR "launching soon")'
UTILITY_GROUP = '("TGE" OR "tokenomics" OR "utility token" OR "upcoming token" OR "token coming" OR "will launch a token")'
NOISE = ["job", "hiring", "course", "tutorial", "giveaway only", "airdrop checker",
         "price prediction", "signals group", "trading bot", "bounty submission"]
LAUNCH_WORDS = [
    "launching soon", "token launch", "fair launch", "stealth launch", "ca soon",
    "contract address", "presale", "launch date", "memecoin", "meme coin",
    "launching today", "launching this week", "token is live", "token goes live",
    "ticker soon", "coin launch", "coming soon"
]
UTILITY_WORDS = [
    "utility token", "tge", "token generation event", "token coming",
    "token planned", "will launch a token", "tokenomics", "upcoming token"
]
PROJECT_WORDS = ["project", "token", "memecoin", "meme coin", "protocol", "app",
                 "platform", "community", "presale", "launch", "building"]
CHAIN_WORDS = ["solana", "base", "ethereum", "bnb", "bsc", "sui", "ton", "arbitrum",
               "optimism", "avalanche", "polygon", "monad", "berachain", "aptos"]

def now():
    return datetime.now(timezone.utc).isoformat()

def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default

def save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)

def clean(value):
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()

def original_url(raw):
    """Unwrap common search-engine redirects and recover embedded X URLs."""
    raw = html.unescape(raw or "").strip()
    for _ in range(3):
        try:
            parsed = urlparse(raw)
            params = parse_qs(parsed.query)
            candidates = []
            for key in ("url", "u", "uddg", "q"):
                candidates.extend(params.get(key, []))
            embedded = next(
                (unquote(value) for value in candidates
                 if re.search(r"https?://(?:www\.)?(?:x|twitter)\.com/", unquote(value), re.I)),
                None
            )
            if embedded:
                raw = embedded
                continue
            if parsed.netloc.lower().endswith("bing.com"):
                match = re.search(
                    r"https?%3a%2f%2f(?:www\.)?(?:x|twitter)\.com%2f[^&]+",
                    raw, re.I
                )
                if match:
                    raw = unquote(match.group(0))
                    continue
        except Exception:
            pass
        break
    match = re.search(r"https?://(?:www\.)?(?:x|twitter)\.com/[^\s&<>\"']+", raw, re.I)
    return match.group(0).rstrip(").,]") if match else raw

def get_handle(raw_url):
    try:
        parsed = urlparse(original_url(raw_url))
        host = parsed.netloc.lower().replace("www.", "")
        parts = [unquote(part) for part in parsed.path.split("/") if part]
        if host not in ("x.com", "twitter.com") or not parts:
            return None
        if parts[0].lower() in {
            "home", "search", "explore", "i", "intent", "share", "hashtag",
            "login", "settings", "notifications", "messages"
        }:
            return None
        if len(parts) > 1 and parts[1].lower() != "status":
            return None
        if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", parts[0]):
            return None
        return parts[0]
    except Exception:
        return None

def queries():
    output = []
    for chain in CHAINS:
        output.append(f"site:x.com {LAUNCH_GROUP} ({chain})")
        output.append(f"site:twitter.com {LAUNCH_GROUP} ({chain})")
        output.append(f"site:x.com {UTILITY_GROUP} ({chain})")
    output.extend([
        'site:x.com crypto ("memecoin" OR "meme coin") ("launching soon" OR presale OR "fair launch")',
        'site:x.com crypto ("CA soon" OR "contract address soon" OR "ticker soon")',
        'site:x.com ("stealth launch" OR "fair launch") token',
        'site:x.com ("TGE" OR "tokenomics") ("upcoming token" OR "token coming")',
        'site:twitter.com crypto ("memecoin" OR "meme coin") launch',
        'site:twitter.com ("CA soon" OR "presale" OR "fair launch") token',
        'site:x.com "launching today" crypto token',
        'site:x.com "launching this week" crypto token'
    ])
    return output

def parse_rss(content):
    try:
        root = ET.fromstring(content)
        results = []
        for item in root.findall(".//item"):
            results.append({
                "title": clean(item.findtext("title")),
                "url": original_url(clean(item.findtext("link"))),
                "snippet": clean(item.findtext("description")),
                "date": clean(item.findtext("pubDate"))
            })
        return results
    except ET.ParseError:
        return []

def parse_ddg(content):
    """Best-effort parser for DuckDuckGo public HTML search results."""
    results = []
    blocks = re.findall(r'<div class="result[^"]*"[\s\S]*?</div>\s*</div>', content, re.I)
    if not blocks:
        blocks = re.findall(r'<div class="web-result[^"]*"[\s\S]*?</div>', content, re.I)
    for block in blocks:
        link = re.search(r'<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>', block, re.I)
        if not link:
            continue
        url = original_url(html.unescape(link.group(1)))
        title = clean(re.sub(r"<[^>]+>", " ", link.group(2)))
        snippet_match = re.search(
            r'class="(?:result__snippet|result-snippet)"[^>]*>([\s\S]*?)</',
            block, re.I
        )
        snippet = clean(re.sub(r"<[^>]+>", " ", snippet_match.group(1))) if snippet_match else ""
        results.append({"title": title, "url": url, "snippet": snippet, "date": ""})
    return results

def search(query, stats):
    # Bing RSS first; DuckDuckGo HTML is a fallback when RSS is empty or blocked.
    try:
        response = S.get(
            "https://www.bing.com/search",
            params={"format": "rss", "q": query},
            timeout=18
        )
        stats["bing_http_" + str(response.status_code)] = stats.get(
            "bing_http_" + str(response.status_code), 0
        ) + 1
        rows = parse_rss(response.text) if response.status_code == 200 else []
                if rows and stats.get("debug_samples", 0) < 5:
            for row in rows[:5]:
                print("DEBUG BING:", json.dumps(row, ensure_ascii=False))
            stats["debug_samples"] = stats.get("debug_samples", 0) + 1
        if rows:
            stats["bing_results"] += len(rows)
            return rows
    except requests.RequestException:
        stats["bing_errors"] += 1
    try:
        response = S.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            timeout=18
        )
        stats["ddg_http_" + str(response.status_code)] = stats.get(
            "ddg_http_" + str(response.status_code), 0
        ) + 1
        rows = parse_ddg(response.text) if response.status_code == 200 else []
        stats["ddg_results"] += len(rows)
        return rows
    except requests.RequestException:
        stats["ddg_errors"] += 1
        return []

def candidate(item):
    handle = get_handle(item.get("url", ""))
    if not handle:
        return None
    evidence = clean(item.get("title", "") + " " + item.get("snippet", ""))
    lower = evidence.lower()
    if any(word in lower for word in NOISE):
        return None
    launch = [word for word in LAUNCH_WORDS if word in lower]
    utility = [word for word in UTILITY_WORDS if word in lower]
    token_terms = [
        word for word in ["token", "memecoin", "meme coin", "ticker", "contract address",
                          "ca soon", "presale", "tge", "tokenomics"] if word in lower
    ]
    chains = [word for word in CHAIN_WORDS if word in lower]
    if not (launch or utility) or not any(word in lower for word in PROJECT_WORDS):
        return None
    score = 30
    reasons = []
    if launch:
        score += min(30, 10 + 4 * len(launch))
        reasons.append("Launch or memecoin language in indexed result")
    if utility:
        score += 15
        reasons.append("Possible utility project with a token/TGE signal")
    if token_terms:
        score += min(15, 4 * len(token_terms))
        reasons.append("Token-related evidence")
    if chains:
        score += 5
        reasons.append("Ecosystem mentioned: " + ", ".join(sorted(set(chains))))
    post_url = original_url(item.get("url", ""))
    if "/status/" in post_url:
        reasons.append("Indexed X post URL")
    return {
        "id": hashlib.sha256(handle.lower().encode()).hexdigest()[:24],
        "x_handle": handle,
        "x_profile": "https://x.com/" + handle,
        "source_post": post_url if "/status/" in post_url else None,
        "evidence": evidence[:700],
        "search_date": item.get("date") or None,
        "ecosystems": sorted(set(chains)),
        "launch_signals": launch,
        "utility_token_signals": utility,
        "score": min(score, 100),
        "reasons": reasons,
        "first_seen": now(),
        "status": "PENDING",
        "note": "Public search-index candidate only. Account age, followers, ownership and launch authenticity are not verified."
    }

def send(lead):
    if not BOT or not CHAT:
        print("Telegram secrets missing")
        return False
    message = (
        "MYSTERIOUS X HUNTER â EARLY TOKEN PROJECT\n\n"
        f"Priority: {lead['score']}/100\nAccount: @{lead['x_handle']}\n"
        f"X: {lead['x_profile']}\nPost: {lead.get('source_post') or 'Not available'}\n"
        f"Ecosystem: {', '.join(lead['ecosystems']) or 'Unknown'}\n"
        f"Launch signals: {', '.join(lead['launch_signals']) or 'None'}\n"
        f"Utility-token signals: {', '.join(lead['utility_token_signals']) or 'None'}\n"
        f"Evidence: {lead['evidence']}\nSearch date: {lead.get('search_date') or 'Unavailable'}\n\n"
        "Why flagged:\n- " + "\n- ".join(lead["reasons"]) + "\n\n" + lead["note"]
    )
    try:
        response = S.post(
            f"https://api.telegram.org/bot{BOT}/sendMessage",
            json={"chat_id": CHAT, "text": message, "disable_web_page_preview": True},
            timeout=20
        )
        response.raise_for_status()
        return response.json().get("ok") is True
    except Exception as error:
        print("Telegram failed:", error)
        return False

def main():
    seen = load(SEEN, {})
    history = load(LEADS, [])
    if not isinstance(seen, dict):
        seen = {}
    if not isinstance(history, list):
        history = []
    old = {item.get("id"): item for item in history
           if isinstance(item, dict) and item.get("id")}
    found = {}
    stats = {"bing_results": 0, "ddg_results": 0, "bing_errors": 0, "ddg_errors": 0}
    search_list = queries()
    print("Search queries:", len(search_list))
    for index, query in enumerate(search_list, 1):
        for item in search(query, stats):
            lead = candidate(item)
            if lead:
                key = lead["x_handle"].lower()
                if key not in found or lead["score"] > found[key]["score"]:
                    found[key] = lead
        if index % 10 == 0:
            total = stats["bing_results"] + stats["ddg_results"]
            print(f"Queries {index}/{len(search_list)}; search results {total}; unique accounts {len(found)}")
        time.sleep(0.25)
    fresh = [lead for key, lead in found.items() if key not in seen]
    for lead in fresh:
        old[lead["id"]] = lead
        seen[lead["x_handle"].lower()] = {"first_seen": lead["first_seen"], "sent": False}
    pending = sorted(
        [lead for lead in old.values()
         if lead.get("status") == "PENDING"
         and not seen.get(lead.get("x_handle", "").lower(), {}).get("sent")],
        key=lambda lead: lead.get("score", 0), reverse=True
    )
    sent = 0
    for lead in pending[:MAX]:
        if send(lead):
            lead["status"] = "SENT"
            seen.setdefault(lead["x_handle"].lower(), {})["sent"] = True
            sent += 1
        else:
            break
    save(SEEN, seen)
    save(LEADS, list(old.values())[-5000:])
    print("Search diagnostics:", json.dumps(stats, sort_keys=True))
    print(f"Unique accounts: {len(found)} | Fresh: {len(fresh)} | Pending: {len(pending)} | Sent: {sent}")
    print("Public search-index discovery only; not full X API coverage.")

if __name__ == "__main__":
    main()
