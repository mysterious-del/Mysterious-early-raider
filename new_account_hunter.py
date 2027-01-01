import os, json, re, hashlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
SEEN_FILE = os.path.join(ROOT, "seen_new_accounts.json")
LEADS_FILE = os.path.join(ROOT, "new_account_leads.json")
API = "https://api.sorsa.io/v3"
KEY = os.getenv("SORSA_API_KEY", "").strip()
BOT = os.getenv("BOT_TOKEN", "").strip()
CHAT = os.getenv("CHAT_ID", "").strip()
MAX_FOLLOW_CHECKS = 3
MAX_ALERTS = 5
S = requests.Session()
S.headers.update({"User-Agent": "Mysterious-New-Account-Hunter/1.0"})

# One search-users request per manual run. Rotate ecosystem discovery terms by UTC day.
SEARCH_TERMS = [
    "Solana", "Base", "Ethereum", "BNB Chain", "Sui", "TON", "Arbitrum",
    "Avalanche", "Monad", "Aptos", "Berachain", "Cosmos", "Near", "Polygon", "Optimism"
]
NETWORK_HANDLES = {
    "solana": "Solana", "phantom": "Phantom", "elonmusk": "Elon Musk",
    "ethereum": "Ethereum", "base": "Base", "bnbchain": "BNB Chain",
    "coinbase": "Coinbase", "jupiterexchange": "Jupiter", "pumpfun": "Pump.fun",
    "arbitrum": "Arbitrum", "optimism": "Optimism", "avalancheavax": "Avalanche",
    "sui_network": "Sui", "ton_blockchain": "TON", "0xpolygon": "Polygon",
    "monad": "Monad", "aptos": "Aptos"
}
PROJECT_CUES = [
    "building", "our project", "our app", "our platform", "our protocol",
    "startup", "founder", "launching", "launch soon", "product", "community",
    "ecosystem", "official project", "our team"
]
TOKEN_CUES = [
    "token", "tokenomics", "tge", "presale", "fair launch", "stealth launch",
    "memecoin", "meme coin", "ticker", "contract address", "ca soon"
]
CHAIN_CUES = [
    "solana", "sol", "base", "ethereum", " eth ", "bnb", "bsc", "sui",
    "ton", "arbitrum", "optimism", "polygon", "avalanche", "monad",
    "berachain", "aptos", "cosmos", "near"
]
NOISE_CUES = [
    "signals", "airdrop hunter", "giveaway", "trading signals", "copy trading",
    "course", "tutorial", "sdk", "software engineer", "open source contributor",
    "freelance developer", "hire me", "job seeker", "developer tools",
    "coding", "infrastructure", "tooling", "api documentation", "library"
]

def utcnow():
    return datetime.now(timezone.utc)

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default

def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)

def parse_date(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        pass
    try:
        dt = parsedate_to_datetime(str(value))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        return None

def api_get(path, params, stats):
    if not KEY:
        stats["missing_api_key"] = 1
        return None
    try:
        r = S.get(API + path, headers={"ApiKey": KEY}, params=params, timeout=25)
        stats["api_calls"] += 1
        stats["http_" + str(r.status_code)] = stats.get("http_" + str(r.status_code), 0) + 1
        if r.status_code != 200:
            print("Sorsa", path, "HTTP", r.status_code, r.text[:220])
            return None
        payload = r.json()
        return payload if isinstance(payload, dict) else None
    except (requests.RequestException, ValueError) as e:
        stats["api_errors"] += 1
        print("Sorsa request failed:", path, str(e)[:180])
        return None

def api_post(path, body, stats):
    if not KEY:
        stats["missing_api_key"] = 1
        return None
    try:
        r = S.post(API + path, headers={"ApiKey": KEY, "Content-Type": "application/json"},
                   json=body, timeout=25)
        stats["api_calls"] += 1
        stats["http_" + str(r.status_code)] = stats.get("http_" + str(r.status_code), 0) + 1
        if r.status_code != 200:
            print("Sorsa", path, "HTTP", r.status_code, r.text[:220])
            return None
        payload = r.json()
        return payload if isinstance(payload, dict) else None
    except (requests.RequestException, ValueError) as e:
        stats["api_errors"] += 1
        print("Sorsa request failed:", path, str(e)[:180])
        return None

def search_accounts(stats):
    term = SEARCH_TERMS[utcnow().timetuple().tm_yday % len(SEARCH_TERMS)]
    query = term
    print("Account discovery query:", query)
    payload = api_post("/search-users", {"query": query}, stats)
    users = payload.get("users", []) if payload else []
    print("Search-users profiles:", len(users))
    return users

def profile_text(user):
    return " ".join([
        str(user.get("display_name") or ""),
        str(user.get("description") or "")
    ]).lower()

def age_days(user):
    created = parse_date(user.get("created_at"))
    if not created:
        return None
    return max(0, (utcnow() - created).total_seconds() / 86400)

def project_score(user):
    text = profile_text(user)
    age = age_days(user)
    followers = user.get("followers_count")
    token_hits = [x for x in TOKEN_CUES if x in text]
    project_hits = [x for x in PROJECT_CUES if x in text]
    chain_hits = [x for x in CHAIN_CUES if re.search(r"(?<![a-z0-9])" + re.escape(x.strip()) + r"(?![a-z0-9])", text)]
    noise_hits = [x for x in NOISE_CUES if x in text]

    score = 0
    reasons = []
    if age is not None and age <= 7:
        score += 25; reasons.append("X account created within 7 days")
    elif age is not None and age <= 30:
        score += 15; reasons.append("X account created within 8–30 days")
    elif age is None:
        reasons.append("Account age unavailable")
    else:
        score -= 15; reasons.append("Account older than 30 days")

    if isinstance(followers, int) and followers <= 200:
        score += 10; reasons.append("Low-visibility account (≤200 followers)")
    if project_hits:
        score += 20; reasons.append("Project/building signal in bio")
    if token_hits:
        score += 20; reasons.append("Explicit token/launch signal in bio")
    if chain_hits:
        score += 10; reasons.append("Target ecosystem mentioned in bio")
    if user.get("bio_urls"):
        score += 5; reasons.append("Profile has an external link")
    if noise_hits and not token_hits:
        score -= 35; reasons.append("Generic developer/tool/noise wording")
    if user.get("protected"):
        score -= 50; reasons.append("Protected account")

    # A bio needs project intent plus a chain or token signal; follows alone never qualify it.
    has_project_identity = bool(project_hits) and bool(chain_hits or token_hits)
    eligible = age is not None and age <= 30 and has_project_identity and not (noise_hits and not token_hits)
    return score, reasons, eligible, token_hits, chain_hits

def inspect_network(username, stats):
    payload = api_get("/follows", {"username": username}, stats)
    users = payload.get("users", []) if payload else []
    matched = []
    for followed in users:
        handle = str(followed.get("username") or "").lower().lstrip("@")
        if handle in NETWORK_HANDLES:
            matched.append(NETWORK_HANDLES[handle])
    return sorted(set(matched)), len(users)

def send_alert(lead):
    age_label = "Unknown" if lead["age_days"] is None else f'{lead["age_days"]:.1f} days'
    token_label = ", ".join(lead["token_signals"]) if lead["token_signals"] else "No token announcement found"
    network = ", ".join(lead["network_matches"]) if lead["network_matches"] else "No target matches"
    msg = (
        "🥷 MYSTERIOUS NEW ACCOUNT HUNTER\n\n"
        f'👤 @{lead["username"]} — {lead.get("display_name") or "Unnamed"}\n'
        f'🕒 Account age: {age_label}\n'
        f'👥 Followers: {lead.get("followers_count", "Unknown")}\n'
        f'🌐 Ecosystem: {", ".join(lead["ecosystem_signals"]) or "Unknown"}\n'
        f'🔗 Crypto network follows: {network}\n'
        f'🧩 Bio: {lead.get("description") or "No bio"}\n'
        f'🚀 Token signals: {token_label}\n'
        f'🎯 Score: {lead["score"]}/100\n'
        f'🔎 https://x.com/{lead["username"]}\n\n'
        "⚠️ Early prospect only. Network follows are supporting clues, not proof. Manually verify the project and token plans before outreach."
    )
    if not BOT or not CHAT:
        print("Telegram secrets missing; alert preview:\n" + msg)
        return False
    try:
        r = S.post(f"https://api.telegram.org/bot{BOT}/sendMessage",
                   json={"chat_id": CHAT, "text": msg, "disable_web_page_preview": True},
                   timeout=20)
        r.raise_for_status()
        return True
    except requests.RequestException as e:
        print("Telegram delivery failed:", str(e)[:180])
        return False

def main():
    print("Mysterious New Account Hunter — MANUAL TEST ONLY")
    print("Request limit: 1 account search + at most 3 following-list checks.")
    if not KEY:
        print("STOP: SORSA_API_KEY is missing.")
        return

    seen = load_json(SEEN_FILE, {})
    leads = load_json(LEADS_FILE, [])
    if not isinstance(seen, dict): seen = {}
    if not isinstance(leads, list): leads = []

    stats = {"api_calls": 0, "api_errors": 0, "profiles": 0, "shortlisted": 0,
             "follow_checks": 0, "qualified": 0, "alerts": 0}
    profiles = search_accounts(stats)
    stats["profiles"] = len(profiles)

    ranked = []
    unique = {}
    for user in profiles:
        username = str(user.get("username") or "").strip().lstrip("@")
        if not username:
            continue
        key = username.lower()
        if key in unique:
            continue
        unique[key] = user
        score, reasons, eligible, token_hits, chain_hits = project_score(user)
        age = age_days(user)
        if eligible and score >= 25 and key not in seen:
            ranked.append({
                "username": username, "display_name": user.get("display_name"),
                "description": user.get("description") or "",
                "followers_count": user.get("followers_count"),
                "age_days": round(age, 2) if age is not None else None,
                "score": min(100, max(0, score)), "reasons": reasons,
                "token_signals": token_hits, "ecosystem_signals": chain_hits,
                "bio_urls": user.get("bio_urls") or []
            })

    ranked.sort(key=lambda x: (x["score"], -(x["age_days"] if x["age_days"] is not None else 999)), reverse=True)
    shortlist = ranked[:MAX_FOLLOW_CHECKS]
    stats["shortlisted"] = len(shortlist)
    print("New project-like profiles shortlisted:", len(shortlist))

    for lead in shortlist:
        stats["follow_checks"] += 1
        matches, following_count = inspect_network(lead["username"], stats)
        lead["network_matches"] = matches
        lead["following_profiles_checked"] = following_count
        # Require both a real project-like bio and at least two target-network connections.
        # Following accounts alone can never turn a personal profile into a lead.
        if len(matches) < 2:
            seen[lead["username"].lower()] = {
                "checked_at": utcnow().isoformat(), "status": "insufficient_network_evidence",
                "network_matches": matches
            }
            print("Not qualified:", lead["username"], "| network matches:", matches)
            continue

        lead["status"] = "EARLY_PROJECT_PROSPECT"
        lead["verification"] = "Manual verification required; token launch not assumed."
        lead["first_seen_at"] = utcnow().isoformat()
        lead["id"] = hashlib.sha256(lead["username"].lower().encode()).hexdigest()[:20]
        leads.append(lead)
        stats["qualified"] += 1
        sent = send_alert(lead)
        if sent:
            stats["alerts"] += 1
        seen[lead["username"].lower()] = {
            "checked_at": utcnow().isoformat(), "status": "alerted",
            "lead_id": lead["id"], "network_matches": matches
        }

    save_json(SEEN_FILE, dict(list(seen.items())[-10000:]))
    save_json(LEADS_FILE, leads[-2000:])
    print("RUN SUMMARY:", json.dumps(stats, ensure_ascii=False))
    print("No schedule is configured. No existing radar files or workflows were changed.")

if __name__ == "__main__":
    main()
