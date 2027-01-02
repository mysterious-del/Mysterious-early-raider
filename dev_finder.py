import os
import json
import re
import html
import difflib
from collections import Counter
from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
import requests

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()
STATE_FILE = "dev_finder_seen.json"
MAX_ALERTS = int(os.getenv("MAX_ALERTS_PER_RUN", "8"))
MAX_AGE_HOURS = int(os.getenv("MAX_LEAD_AGE_HOURS", "48"))
session = requests.Session()
session.headers.update({"User-Agent": "MysteriousDevFinder/2.0"})

QUERIES = [
    'site:x.com ("looking for a community manager" OR "hiring community manager" OR "community manager wanted") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("looking for a moderator" OR "hiring moderators" OR "need a moderator") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("looking for a KOL" OR "KOL campaign" OR "paid KOL" OR "KOLs wanted") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("ambassador applications open" OR "ambassador program" OR "become an ambassador") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("join our community team" OR "community team hiring" OR "community lead wanted") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("looking for a growth manager" OR "growth contributor" OR "community growth") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("shiller wanted" OR "looking for shillers" OR "raiders wanted" OR "looking for raiders") (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima',
    'site:x.com ("DM me to apply" OR "DM if interested" OR "send your portfolio") (community manager OR moderator OR KOL OR ambassador) (web3 OR crypto OR solana) -"Allweb3jobs" -"Crypto Vazima" -from:crypto_vazima'
]

# Only roles that plausibly match the user's Web3 community and growth work.
# Use word-boundary patterns: the old substring match for "mod" caused false positives.
TARGET_ROLE_PATTERNS = {
    "community manager": r"\bcommunity\s+(?:manager|lead)\b",
    "moderator": r"\b(?:community\s+)?moderator\b|\bmod\b",
    "kol": r"\bkol\b|\bkey opinion leader\b",
    "influencer": r"\binfluencer\b",
    "shiller": r"\bshiller\b",
    "raider": r"\braider\b",
    "ambassador": r"\bambassador(?:s)?\b",
    "community growth": r"\bcommunity\s+growth\b",
    "growth": r"\b(?:growth|user acquisition)\s+(?:manager|lead|specialist|contributor)\b",
    "social media": r"\bsocial\s+media\s+(?:manager|lead|specialist|contributor)\b",
    "content": r"\b(?:content creator|content writer|content lead|content manager)\b",
    "partnerships": r"\bpartnerships?\s+(?:manager|lead|associate|specialist)\b",
    "business development": r"\b(?:business development|bd)\s+(?:manager|lead|associate|representative)\b"
}
AGGREGATOR_TERMS = [
    "allweb3jobs", "web3 jobs", "crypto jobs", "web3job", "cryptojobs",
    "job board", "job listings", "jobs feed", "jobs by"
]
AGGREGATOR_HANDLES = {"crypto_vazima"}

# Catch roundup posts even when they come from a different X account and do
# not contain one of the known aggregator brand names.
ROUNDUP_PATTERNS = [
    r"\b\d+\s+(?:fresh|new|latest)\s+(?:(?:remote|web3|crypto)\s+){0,2}jobs?\b",
    r"\b(?:fresh|latest|new)\s+(?:remote\s+)?(?:web3|crypto)\s+jobs?\b",
    r"\bjobs?\s*(?:&|and)\s*opportunities\b",
    r"\ball found today\b",
    r"\bpart\s+\d+\s*/\s*\d+\b",
    r"\b(?:daily|weekly)\s+(?:web3|crypto\s+)?jobs?\s+(?:roundup|thread|list)\b",
    r"\b\d+\s+(?:web3|crypto)\s+(?:roles|opportunities|openings)\b"
]
HIRING_PATTERNS = [
    r"\bwe are hiring\b", r"\bwe're hiring\b", r"\bnow hiring\b",
    r"\bhiring\b", r"\blooking for (?:a |an |the )?(?:community|moderator|mod|kol|influencer|shiller|raider|ambassador|growth|marketing|content|social|partnership|bd)",
    r"\bseeking (?:a |an )?(?:community|moderator|mod|kol|influencer|shiller|raider|ambassador|growth|marketing|content|social|partnership|bd)",
    r"\bjoin our team\b", r"\bapplications? (?:are )?open\b",
    r"\bapply (?:now|here|today)\b", r"\bsubmit your application\b",
    r"\bopen position\b", r"\bjob opening\b", r"\bvacancy\b",
    r"\b(dm|message) (?:me|us)\b.*\b(role|position|work|team|hire)\b"
]
EDUCATIONAL_PATTERNS = [
    r"\bwhat (?:is|are) (?:a |an )?(?:kol|moderator|community manager)\b",
    r"\bhow to (?:get|find|become|land) (?:a |an )?(?:web3 |crypto )?(?:job|role|kol|moderator)\b",
    r"\bhow to find true experts\b", r"\bcareer advice\b",
    r"\bguide to (?:getting|finding|becoming)\b",
    r"\bwhat are kols in marketing\b"
]
AGGREGATOR_TERMS = [
    "allweb3jobs", "web3 jobs", "crypto jobs", "web3job", "cryptojobs",
    "job board", "job listings", "jobs feed", "jobs by"
]
NOISE_TERMS = ["course", "tutorial", "airdrop", "giveaway", "signals", "salary survey"]

def clean(value):
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()

def load_seen():
    try:
        with open(STATE_FILE, encoding="utf-8") as file:
            data = json.load(file)
        return set(data if isinstance(data, list) else [])
    except (OSError, ValueError):
        return set()

def save_seen(seen):
    with open(STATE_FILE, "w", encoding="utf-8") as file:
        json.dump(sorted(seen), file, indent=2)

def get_handle(url, title="", description=""):
    # Also recover the author handle from an X /i/status link's snippet.
    for value in (url, title, description):
        match = re.search(
            r"(?:https?://)?(?:www\.)?(?:x\.com|twitter\.com)/([A-Za-z0-9_]{1,15})(?:/status/\d+)?",
            value or "", re.I
        )
        if match and match.group(1).lower() not in ("search", "home", "explore", "i", "intent"):
            return match.group(1)
    match = re.search(r"@([A-Za-z0-9_]{1,15})", (title or "") + " " + (description or ""))
    return match.group(1) if match else ""

def is_x_source(url):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com")
    except Exception:
        return False

def search(query):
    headers = {"Content-Type": "application/json"}
    if TAVILY_API_KEY:
        headers["Authorization"] = f"Bearer {TAVILY_API_KEY}"
    else:
        headers["X-Tavily-Access-Mode"] = "keyless"
    payload = {
        "query": query, "search_depth": "basic", "topic": "general",
        "max_results": 20, "time_range": "week", "include_answer": False,
        "include_raw_content": False,
        "include_domains": ["x.com", "twitter.com"],
        "include_domains_mode": "restrict", "language": "en"
    }
    try:
        response = session.post(
            "https://api.tavily.com/search", headers=headers,
            json=payload, timeout=30
        )
        if response.status_code != 200:
            print("Tavily search HTTP", response.status_code, response.text[:240])
            return []
        results = []
        for item in response.json().get("results", []):
            results.append({
                "title": clean(item.get("title", "")),
                "url": clean(item.get("url", "")),
                "description": clean(item.get("content", "")),
                "date": clean(item.get("published_date", "") or "")
            })
        return results
    except (requests.RequestException, ValueError) as error:
        print("Tavily search error:", str(error)[:200])
        return []

def parse_date(value):
    value = clean(value)
    if not value:
        return None
    # Prefer an explicit ISO date, then common dates appearing in X snippets.
    iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", value)
    if iso:
        try:
            return datetime.strptime(iso.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    patterns = [
        "%B %d, %Y", "%b %d, %Y", "%d %B %Y", "%d %b %Y",
        "%B %d %Y", "%b %d %Y"
    ]
    for pattern in patterns:
        for match in re.finditer(r"\b[A-Za-z]{3,9} \d{1,2},? \d{4}\b", value):
            try:
                return datetime.strptime(match.group(0).replace(",", ""), pattern.replace(",", "")).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None

def extract_post_date(row):
    return parse_date(row.get("date", "")) or parse_date(row.get("title", "") + " " + row.get("description", ""))

def expired_deadline(text, now):
    # Only reject a clearly stated deadline that can be parsed confidently.
    patterns = [
        r"(?:deadline|apply by|applications? close|closes? on|before|until|by)\s*[:\-]?\s*([A-Z][a-z]+\s+\d{1,2},?\s+20\d{2})",
        r"(?:deadline|apply by|applications? close|closes? on|before|until|by)\s*[:\-]?\s*(\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})",
        r"(?:deadline|apply by|applications? close|closes? on|before|until|by)\s*[:\-]?\s*(20\d{2}-\d{2}-\d{2})"
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            deadline = parse_date(match.group(1))
            if deadline and deadline.date() < now.date():
                return deadline
    return None

def opportunity_signature(row):
    """Build a stable content signature so reposts of the same vacancy deduplicate."""
    text = clean(row.get("title", "") + " " + row.get("description", "")).lower()
    # Remove aggregator branding, dates, relative timestamps, links and common boilerplate.
    text = re.sub(r"allweb3jobs|jobs by crypto vazima|crypto vazima|web3 jobs feed", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\b20\d{2}-\d{2}-\d{2}\b", " ", text)
    text = re.sub(r"\b(?:\d{1,2}\s*(?:h|hours|d|days)\s*ago)\b", " ", text)
    text = re.sub(r"\b(found|original post|please verify the original post|dyor)\b", " ", text)
    text = re.sub(r"[^a-z0-9@]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:1800]


def classify(row, now):
    text = (row["title"] + " " + row["description"]).lower()
    handle = get_handle(row["url"], row["title"], row["description"]).lower()

    if handle in AGGREGATOR_HANDLES or any(term in text for term in AGGREGATOR_TERMS):
        return False, "aggregator_or_job_roundup"
    if any(re.search(pattern, text, re.I) for pattern in ROUNDUP_PATTERNS):
        return False, "job_roundup_pattern"
    if any(re.search(pattern, text, re.I) for pattern in EDUCATIONAL_PATTERNS):
        return False, "educational_or_explanatory_post"
    if any(term in text for term in NOISE_TERMS):
        return False, "noise_content"

    role_hits = [
        label for label, pattern in TARGET_ROLE_PATTERNS.items()
        if re.search(pattern, text, re.I)
    ]
    hiring_hits = [pattern for pattern in HIRING_PATTERNS if re.search(pattern, text, re.I)]
    if not role_hits:
        return False, "no_relevant_role"
    if not hiring_hits:
        return False, "no_explicit_hiring_signal"

    # A role keyword in a long job roundup or unrelated corporate vacancy
    # must not be enough. Require a clear Web3/crypto project context.
    web3_context = re.search(
        r"\b(?:web3|crypto|cryptocurrency|blockchain|solana|defi|dao|"
        r"token|on.chain|digital assets|nft)\b", text, re.I
    )
    if not web3_context:
        return False, "no_web3_context"

    deadline = expired_deadline(text, now)
    if deadline:
        return False, "expired_deadline"

    post_date = extract_post_date(row)
    if not post_date:
        return False, "date_unverified"
    age_hours = (now - post_date).total_seconds() / 3600
    if age_hours < -1:
        return False, "future_dated_post"
    if age_hours > MAX_AGE_HOURS:
        return False, "stale_post"

    row["role_hits"] = role_hits[:3]
    row["post_date"] = post_date.isoformat() if post_date else ""
    row["lead_type"] = "DIRECT X OPPORTUNITY"
    row["score"] = 20 + min(len(role_hits), 3) * 3 + min(len(hiring_hits), 2)
    row["handle"] = handle
    row["opportunity_signature"] = opportunity_signature(row)
    return True, "qualified_direct"

def send(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("Missing BOT_TOKEN or CHAT_ID; printing alert only.")
        print(message)
        return False
    try:
        response = session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": CHAT_ID, "text": message, "disable_web_page_preview": True},
            timeout=20
        )
        print("Telegram:", response.status_code, response.text[:180])
        return response.ok
    except requests.RequestException as error:
        print("Telegram error:", str(error)[:160])
        return False

def main():
    now = datetime.now(timezone.utc)
    seen = load_seen()
    candidates = {}
    seen_signatures = {item.split(":", 1)[1] for item in seen if item.startswith("opportunity:")}
    total_results = 0
    direct_x_results = 0
    rejected_hosts = Counter()
    rejected_reasons = Counter()
    rejected_by_handle = Counter()
    rejected_samples = []
    rejected_samples_by_handle = []
    sampled_rejected_handles = set()
    skipped_seen_urls = 0
    skipped_duplicate_candidate_urls = 0
    query_diagnostics = []

    for query in QUERIES:
        rows = search(query)
        total_results += len(rows)
        query_x_results = sum(1 for row in rows if is_x_source(row["url"]))
        query_diagnostics.append({
            "query": query, "results": len(rows),
            "direct_x_results": query_x_results
        })
        for row in rows:
            url = row["url"]
            if not url:
                rejected_hosts["(empty URL)"] += 1
                continue
            if not is_x_source(url):
                rejected_hosts[urlparse(url).netloc.lower() or "(no host)"] += 1
                continue
            direct_x_results += 1
            if url in seen:
                skipped_seen_urls += 1
                continue
            if url in candidates:
                skipped_duplicate_candidate_urls += 1
                continue
            accepted, reason = classify(row, now)
            if accepted:
                signature = row["opportunity_signature"]
                if signature and signature in seen_signatures:
                    rejected_reasons["duplicate_opportunity"] += 1
                    continue
                # Catch near-identical reposts returned by different X accounts in this run.
                duplicate = any(
                    difflib.SequenceMatcher(None, signature, existing).ratio() >= 0.88
                    for existing in seen_signatures
                )
                if not duplicate:
                    duplicate = any(
                        difflib.SequenceMatcher(None, signature, existing["opportunity_signature"]).ratio() >= 0.88
                        for existing in candidates.values()
                    )
                if duplicate:
                    rejected_reasons["duplicate_opportunity"] += 1
                    continue
                candidates[url] = row
                if signature:
                    seen_signatures.add(signature)
            else:
                rejected_reasons[reason] += 1
                rejected_handle = get_handle(
                    row.get("url", ""), row.get("title", ""), row.get("description", "")
                ).lower() or "(unknown)"
                rejected_by_handle[rejected_handle] += 1
                sample = {
                    "title": row.get("title", "")[:220],
                    "handle": rejected_handle,
                    "reason": reason,
                    "url": row.get("url", "")
                }
                if len(rejected_samples) < 12:
                    rejected_samples.append(sample)
                # Keep one example per distinct account so the first noisy
                # account cannot hide other false-positive patterns.
                if rejected_handle not in sampled_rejected_handles and len(rejected_samples_by_handle) < 20:
                    rejected_samples_by_handle.append(sample)
                    sampled_rejected_handles.add(rejected_handle)

    print("Dev Finder query diagnostics:", json.dumps(query_diagnostics, indent=2))
    print("Dev Finder qualification diagnostics:", json.dumps({
        "search_results_total": total_results,
        "direct_x_results": direct_x_results,
        "skipped_seen_urls": skipped_seen_urls,
        "skipped_duplicate_candidate_urls": skipped_duplicate_candidate_urls,
        "rejected_result_hosts": dict(rejected_hosts.most_common(10)),
        "rejected_by_reason": dict(rejected_reasons.most_common()),
        "rejected_by_handle": dict(rejected_by_handle.most_common(30)),
        "rejected_samples_first_12": rejected_samples,
        "rejected_samples_by_distinct_handle_first_20": rejected_samples_by_handle
    }, indent=2))

    ranked = sorted(candidates.values(), key=lambda item: item["score"], reverse=True)
    sent = 0
    for row in ranked:
        if sent >= MAX_ALERTS:
            break
        handle = "@" + row["handle"] if row["handle"] else "Not extracted — open the source link"
        context = row["description"][:650] or "No snippet returned"
        date_label = row["date"] or (row["post_date"][:10] if row["post_date"] else "Date unavailable")
        message = (
            "🕵️ MYSTERIOUS DEV FINDER\n\n"
            f"Lead type: {row['lead_type']}\n"
            f"Lead: {row['title']}\n"
            f"X: {handle}\n"
            f"Match score: {row['score']}\n"
            f"Relevant roles: {', '.join(row['role_hits'])}\n"
            f"Context: {context}\n"
            f"Found: {date_label}\n"
            f"Link: {row['url']}\n\n"
            "Please verify the original post and application status before outreach."
        )
        if send(message):
            seen.add(row["url"])
            if row.get("opportunity_signature"):
                seen.add("opportunity:" + row["opportunity_signature"])
            sent += 1

    save_seen(seen)
    print(json.dumps({
        "checked_queries": len(QUERIES),
        "qualified_candidates": len(ranked),
        "alerts_sent": sent,
        "seen_total": len(seen),
        "checked_at_utc": now.isoformat()
    }, indent=2))

if __name__ == "__main__":
    main()
