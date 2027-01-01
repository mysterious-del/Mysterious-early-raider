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
MAX_SEARCH_REQUESTS = 4
MAX_TWEET_SEARCH_REQUESTS = 2
MAX_ALERTS = 5
MAX_ACCOUNT_AGE_DAYS = 30
MAX_FOLLOWERS = 10
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mysterious-New-Account-Scout/2.0"})

# Search user profiles directly: this can surface accounts even when tweets_count is zero.
# Search exact profile phrases: /search-users matches a keyword or phrase in bio, name or handle; it does not interpret Boolean OR queries.
SEARCH_TERMS = [
    "token coming soon", "ticker soon", "CA soon", "upcoming token",
    "token launch", "memecoin launch", "meme coin launch", "launching soon",
    "our token", "our upcoming token", "our presale", "our TGE",
    "launching our token", "we are launching our", "we will launch our",
    "our memecoin", "our meme coin", "our coin", "our community token",
    "official token", "official memecoin", "official project account",
    "Solana token launch", "Base token launch", "BNB token launch",
    "Sui token launch", "TON token launch", "Monad token launch",
    "Aptos token launch", "Arbitrum token launch", "Avalanche token launch",
    "Berachain token launch", "Sei token launch", "Ethereum token launch",
    "token presale", "TGE soon", "fair launch", "stealth launch"
]

TWEET_SEARCH_QUERIES = [
    '("launching our token" OR "our upcoming token" OR "our token launches" OR "our token will launch") (Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Monad) -is:retweet -giveaway -airdrop -signals -news -jobs',
    '("our presale" OR "our TGE" OR "we are preparing our" OR "we will launch our") (token OR memecoin OR crypto OR blockchain) (Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Monad OR Arbitrum OR Avalanche OR Aptos OR Berachain OR Sei OR Near) -is:retweet -giveaway -airdrop -signals -news -jobs',
    '("our contract address" OR "our CA" OR "our fair launch" OR "our stealth launch") (token OR memecoin OR crypto) (Arbitrum OR Avalanche OR Aptos OR Berachain OR Sei OR Near OR Cosmos) -is:retweet -giveaway -airdrop -signals -news -jobs',
    '("token coming soon" OR "ticker soon" OR "CA soon" OR "launching soon") (our OR we OR official OR project) (Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Monad OR Arbitrum OR Avalanche) -is:retweet -giveaway -airdrop -signals -news -jobs',
    '("we are launching" OR "we are launching on" OR "we will launch" OR "we plan to launch") (token OR memecoin OR "meme coin" OR coin) (Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Monad OR Aptos OR Berachain) -is:retweet -giveaway -airdrop -signals -news -jobs',
    '("our memecoin" OR "our meme coin" OR "our coin" OR "our utility token") (launch OR launching OR presale OR TGE OR soon) (Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Monad OR Arbitrum OR Near) -is:retweet -giveaway -airdrop -signals -news -jobs'
]


ECOSYSTEMS = [
    "Solana", "Base", "Ethereum", "BNB Chain", "Arbitrum", "Optimism",
    "Polygon", "Avalanche", "Sui", "TON", "Cosmos", "Near", "Monad",
    "Berachain", "Aptos", "Sei", "Injective", "Celestia", "zkSync",
    "Starknet", "Scroll", "Linea", "Mantle", "Sonic", "Celo", "Tron",
    "Hedera", "Algorand", "Polkadot", "Cardano", "ICP", "Tezos",
    "Kaspa", "Osmosis", "THORChain", "Cronos"
]
PROJECT_NAME_CUES = [
    "official", "token", "coin", "meme", "labs", "protocol", "finance",
    "dao", "app", "network", "chain", "game", "wallet", "pay", "club",
    "studio", "foundation", "ecosystem", "swap", "defi", "launch"
]
PROJECT_BIO_CUES = [
    "official", "our project", "our token", "building", "launching",
    "community", "protocol", "platform", "utility", "memecoin", "meme coin",
    "token", "tokenomics", "presale", "tge", "fair launch", "stealth launch",
    "app", "game", "ecosystem", "web3 project", "crypto project"
]
TOKEN_CUES = [
    "token", "tokenomics", "tge", "presale", "fair launch", "stealth launch",
    "memecoin", "meme coin", "ticker", "contract address", "ca soon"
]
LAUNCH_INTENT_CUES = [
    "launching our token", "our token launch", "our upcoming token",
    "our token launches", "our token will launch", "our presale",
    "our tge", "our contract address", "our ca", "our fair launch",
    "our stealth launch", "we are launching our", "we will launch our",
    "we'll launch our", "we plan to launch our", "we are planning our",
    "we intend to launch our", "token coming soon", "ticker soon", "ca soon",
    "launching soon", "we are launching on", "we are launching",
    "we will launch", "we plan to launch", "our memecoin", "our meme coin",
    "our coin", "our utility token"
]

CHAIN_CUES = [
    "solana", "base", "ethereum", "bnb", "bsc", "arbitrum", "optimism",
    "polygon", "avalanche", "sui", "ton", "cosmos", "near", "monad",
    "berachain", "aptos", "sei", "injective", "celestia", "zksync",
    "starknet", "scroll", "linea", "mantle", "sonic", "celo", "tron",
    "hedera", "algorand", "polkadot", "cardano", "internet computer",
    "tezos", "kaspa", "osmosis", "thorchain", "cronos"
]
NOISE_CUES = [
    "signals", "airdrop hunter", "giveaway", "trading signals", "copy trading",
    "course", "tutorial", "sdk", "software engineer", "open source contributor",
    "freelance developer", "hire me", "job seeker", "developer tools",
    "coding", "infrastructure", "api documentation", "library", "recruiter"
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

def api_search_users(query, stats):
    try:
        response = SESSION.post(
            API + "/search-users",
            headers={"ApiKey": KEY, "Content-Type": "application/json"},
            json={"query": query},
            timeout=25
        )
        stats["api_calls"] += 1
        stats["http_" + str(response.status_code)] = stats.get("http_" + str(response.status_code), 0) + 1
        if response.status_code != 200:
            print("Sorsa /search-users HTTP", response.status_code, response.text[:180])
            return []
        payload = response.json()
        users = payload.get("users") or (payload.get("data") or {}).get("users") or []
        print("Profile results for", query, ":", len(users))
        return users if isinstance(users, list) else []
    except (requests.RequestException, ValueError, AttributeError) as error:
        stats["api_errors"] += 1
        print("Profile search failed:", str(error)[:180])
        return []

def api_info_batch(usernames, stats):
    usernames = list(dict.fromkeys(name for name in usernames if name))[:100]
    if not usernames:
        return []
    try:
        response = SESSION.get(
            API + "/info-batch",
            headers={"ApiKey": KEY},
            params=[("usernames", name) for name in usernames],
            timeout=25
        )
        stats["api_calls"] += 1
        stats["http_" + str(response.status_code)] = stats.get("http_" + str(response.status_code), 0) + 1
        if response.status_code != 200:
            print("Sorsa /info-batch HTTP", response.status_code, response.text[:180])
            return []
        payload = response.json()
        users = payload.get("users") or []
        print("Profile hydration results:", len(users))
        return users if isinstance(users, list) else []
    except (requests.RequestException, ValueError, AttributeError) as error:
        stats["api_errors"] += 1
        print("Profile hydration failed:", str(error)[:180])
        return []

def api_search_tweets(query, stats):
    try:
        response = SESSION.post(
            API + "/search-tweets",
            headers={"ApiKey": KEY, "Content-Type": "application/json"},
            json={"query": query, "order": "latest"},
            timeout=25
        )
        stats["api_calls"] += 1
        stats["http_" + str(response.status_code)] = stats.get("http_" + str(response.status_code), 0) + 1
        if response.status_code != 200:
            print("Sorsa /search-tweets HTTP", response.status_code, response.text[:180])
            return []
        payload = response.json()
        tweets = payload.get("tweets") or (payload.get("data") or {}).get("tweets") or []
        print("Latest tweet results:", len(tweets))
        return tweets if isinstance(tweets, list) else []
    except (requests.RequestException, ValueError, AttributeError) as error:
        stats["api_errors"] += 1
        print("Latest tweet search failed:", str(error)[:180])
        return []

def whole_word_hits(text, cues):
    return [cue for cue in cues if re.search(r"(?<![a-z0-9])" + re.escape(cue) + r"(?![a-z0-9])", text)]

def assess(user, evidence_text=""):
    username = str(user.get("username") or "").strip().lstrip("@")
    display = str(user.get("display_name") or "").strip()
    bio = str(user.get("description") or "").strip()
    combined = (display + " " + username + " " + bio).lower()
    bio_lower = bio.lower()
    created = parse_date(user.get("created_at"))
    age = max(0, (utcnow() - created).total_seconds() / 86400) if created else None
    followers = user.get("followers_count")
    try:
        followers = int(followers) if followers is not None else None
    except (TypeError, ValueError):
        followers = None
    tweets = user.get("tweets_count")
    try:
        tweets = int(tweets) if tweets is not None else None
    except (TypeError, ValueError):
        tweets = None

    avatar = str(user.get("profile_image_url") or "").strip()
    avatar_is_default = (not avatar) or ("default_profile_images" in avatar.lower())
    # Handles often combine project words without spaces (e.g. shibagoldcoin).\n    name_hits = whole_word_hits(display.lower(), PROJECT_NAME_CUES) + [\n        cue for cue in PROJECT_NAME_CUES if cue in username.lower()\n    ]
    bio_hits = whole_word_hits(bio_lower, PROJECT_BIO_CUES)
    evidence_lower = str(evidence_text or "").lower()
    token_hits = [cue for cue in TOKEN_CUES if cue in (combined + " " + evidence_lower)]
    launch_text = combined + " " + evidence_lower
    launch_hits = [cue for cue in LAUNCH_INTENT_CUES if cue in launch_text]
    chain_hits = whole_word_hits(combined + " " + evidence_lower, CHAIN_CUES)
    noise_hits = [cue for cue in NOISE_CUES if cue in combined]

    reasons = []
    score = 0
    if age is not None and age <= 7:
        score += 35
        reasons.append("Account created within 7 days")
    elif age is not None and age <= MAX_ACCOUNT_AGE_DAYS:
        score += 20
        reasons.append("Account created within 8–30 days")
    if followers is not None and followers <= MAX_FOLLOWERS:
        score += 20
        reasons.append("0–10 followers")
    if name_hits:
        score += 15
        reasons.append("Project-style username/display name")
    if bio_hits:
        score += 15
        reasons.append("Project identity in bio")
    if token_hits:
        score += 10
        reasons.append("Token/launch clue")
    if chain_hits:
        score += 5
        reasons.append("Target ecosystem clue")
    if avatar and not avatar_is_default:
        score += 5
        reasons.append("Custom profile image is present")

    # Do not require posts: a zero-post profile can qualify.
    reject = None
    if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", username):
        reject = "invalid_username"
    elif user.get("protected"):
        reject = "protected_account"
    elif age is None:
        reject = "account_age_unknown"
    elif age > MAX_ACCOUNT_AGE_DAYS:
        reject = "older_than_30_days"
    elif followers is None:
        reject = "follower_count_unknown"
    elif followers > MAX_FOLLOWERS:
        reject = "over_10_followers"
    elif avatar_is_default:
        reject = "missing_or_default_avatar"
    elif not name_hits:
        reject = "no_project_branding_in_name"
    elif not bio_hits:
        reject = "no_project_identity_in_bio"
    elif not (token_hits or chain_hits):
        reject = "no_crypto_token_or_chain_signal"
    elif noise_hits and not launch_hits:
        reject = "developer_tool_or_noise_profile"
    elif not launch_hits:
        reject = "no_specific_launch_intent"

    return {
        "eligible": reject is None,
        "rejection": reject,
        "username": username,
        "display_name": display or "Unnamed",
        "description": bio,
        "age_days": round(age, 2) if age is not None else None,
        "followers_count": followers,
        "tweets_count": tweets,
        "profile_image_url": avatar or None,
        "avatar_check": "Custom image URL present; visual identity still needs manual review" if not avatar_is_default else "Missing/default image",
        "token_signals": token_hits,
        "launch_intent_signals": launch_hits,
        "ecosystem_signals": chain_hits,
        "score": min(100, score),
        "reasons": reasons,
        "bio_urls": user.get("bio_urls") or [],
        "discovery_evidence": None
    }

def send_alert(lead):
    age = f'{lead["age_days"]:.1f} days' if lead["age_days"] is not None else "Unknown"
    posts = lead["tweets_count"] if lead["tweets_count"] is not None else "Unknown"
    msg = (
        "🥷 MYSTERIOUS NEW ACCOUNT SCOUT\n\n"
        f'👤 @{lead["username"]} — {lead["display_name"]}\n'
        f'🕒 Account age: {age}\n'
        f'👥 Followers: {lead["followers_count"]}\n'
        f'📝 Posts: {posts} (zero posts is allowed)\n'
        f'🌐 Ecosystem clues: {", ".join(lead["ecosystem_signals"]) or "None"}\n'
        f'🚀 Token clues: {", ".join(lead["token_signals"]) or "None"}\n'
        f'📣 Launch intent: {", ".join(lead.get("launch_intent_signals", [])) or "None"}\n'
        f'🧩 Bio: {lead["description"] or "No bio"}\n'
        f'🖼️ Profile image: {lead["profile_image_url"] or "Unavailable"}\n'
        f'🎯 Score: {lead["score"]}/100\n'
        f'🧾 Evidence: {lead.get("discovery_evidence") or "Profile keyword match; verify manually"}\n'
        f'🔎 https://x.com/{lead["username"]}\n\n'
        "Why flagged:\n- " + "\n- ".join(lead["reasons"]) + "\n\n"
        "⚠️ Prospect, not confirmed launch. Check the avatar visually and verify the project before outreach."
    )
    if not BOT or not CHAT:
        print("Telegram secrets missing; alert preview:\n" + msg)
        return False
    try:
        response = SESSION.post(
            f"https://api.telegram.org/bot{BOT}/sendMessage",
            json={"chat_id": CHAT, "text": msg, "disable_web_page_preview": True},
            timeout=20
        )
        response.raise_for_status()
        return response.json().get("ok") is True
    except (requests.RequestException, ValueError) as error:
        print("Telegram delivery failed:", str(error)[:180])
        return False

def main():
    print("Mysterious New Account Scout — MANUAL TEST")
    print("Rules: account age 0–30 days; 0–10 followers; project name + bio; crypto/token clue; custom avatar URL.")
    print("Discovery combines rotating launch-intent profile searches (including zero-post accounts) with two rotating latest-first launch searches limited to the last 30 days; X does not expose a public global feed of every newly created account.")
    print("No-post accounts are allowed. Profile-picture meaning is flagged for human visual review.")
    if not KEY:
        print("STOP: SORSA_API_KEY is missing.")
        return

    seen = load_json(SEEN_FILE, {})
    leads = load_json(LEADS_FILE, [])
    if not isinstance(seen, dict):
        seen = {}
    if not isinstance(leads, list):
        leads = []

    meta = seen.get("_meta", {}) if isinstance(seen.get("_meta"), dict) else {}
    rotation = int(meta.get("search_rotation", 0)) % len(SEARCH_TERMS)
    selected = [SEARCH_TERMS[(rotation + i) % len(SEARCH_TERMS)] for i in range(MAX_SEARCH_REQUESTS)]
    queries = selected
    stats = {"api_calls": 0, "api_errors": 0, "profiles_received": 0,
             "unique_profiles": 0, "shortlisted": 0, "qualified": 0,
             "alerts_sent": 0, "rejections": {}}
    profiles = []
    source_query_by_user = {}
    for query in queries:
        print("Profile search query:", query)
        found_profiles = api_search_users(query, stats)
        profiles.extend(found_profiles)
        for found_user in found_profiles:
            if isinstance(found_user, dict):
                found_username = str(found_user.get("username") or "").strip().lower().lstrip("@")
                if found_username:
                    source_query_by_user.setdefault(found_username, query)

    # Use two of three launch-intent searches per run, rotating by two so all
    # query families are covered across consecutive runs. Profile searches
    # remain active so zero-post accounts can still qualify.
    evidence_by_user = {}
    tweet_authors = {}
    tweet_searches = 0
    from datetime import timedelta
    since = (utcnow() - timedelta(days=MAX_ACCOUNT_AGE_DAYS)).date().isoformat()
    tweet_rotation = int(meta.get("tweet_rotation", 0)) % len(TWEET_SEARCH_QUERIES)
    selected_tweet_queries = [
        TWEET_SEARCH_QUERIES[(tweet_rotation + i) % len(TWEET_SEARCH_QUERIES)]
        for i in range(MAX_TWEET_SEARCH_REQUESTS)
    ]
    for base_query in selected_tweet_queries:
        query = f"{base_query} since:{since}"
        print("Launch tweet search query:", query)
        for tweet in api_search_tweets(query, stats):
            tweet_searches += 1
            if not isinstance(tweet, dict):
                continue
            author = tweet.get("user") or {}
            username = str(author.get("username") or "").strip().lower().lstrip("@")
            if not username:
                continue
            tweet_text = re.sub(r"\s+", " ", str(tweet.get("full_text") or "")).strip()
            tweet_id = str(tweet.get("id") or "")
            source_query_by_user.setdefault(username, query)
            if username not in evidence_by_user and tweet_text:
                evidence_by_user[username] = {
                    "text": tweet_text[:320],
                    "url": f"https://x.com/{username}/status/{tweet_id}" if tweet_id else f"https://x.com/{username}",
                    "query": query
                }
            profiles.append(author)
            tweet_authors[username] = author

    # Some search-tweet responses may omit profile fields. Hydrate those
    # authors in one batch so account-age checks remain evidence-based.
    missing_profile_data = [
        username for username, author in tweet_authors.items()
        if not author.get("created_at") or author.get("followers_count") is None
        or not author.get("profile_image_url")
    ]
    hydrated = api_info_batch(missing_profile_data, stats)
    hydrated_by_user = {
        str(user.get("username") or "").strip().lower().lstrip("@"): user
        for user in hydrated if isinstance(user, dict) and user.get("username")
    }
    profiles = [
        hydrated_by_user.get(
            str(user.get("username") or "").strip().lower().lstrip("@"), user
        ) if isinstance(user, dict) else user
        for user in profiles
    ]

    stats["profiles_received"] = len(profiles)
    stats["latest_tweets_received"] = tweet_searches

    unique = {}
    for user in profiles:
        if not isinstance(user, dict):
            continue
        username = str(user.get("username") or "").strip().lower().lstrip("@")
        if username and username not in unique:
            unique[username] = user
    stats["unique_profiles"] = len(unique)

    ranked = []
    print("CANDIDATE DIAGNOSTICS (max 40):")
    for index, (username, user) in enumerate(unique.items()):
        if username in seen:
            continue
        evidence_record = evidence_by_user.get(username) or {}
        lead = assess(user, evidence_record.get("text", ""))
        lead["discovery_evidence"] = evidence_by_user.get(username)
        source_query = source_query_by_user.get(username, "unknown")
        evidence = lead.get("discovery_evidence") or {}
        snippet = re.sub(r"\s+", " ", str(evidence.get("text") or ""))[:180]
        print(json.dumps({
            "username": username,
            "age_days": lead["age_days"],
            "followers": lead["followers_count"],
            "source_query": source_query,
            "tweet_evidence": snippet or "No matching tweet evidence; profile search candidate",
            "launch_intent": lead["launch_intent_signals"],
            "rejection": lead["rejection"] or "qualified"
        }, ensure_ascii=False))
        if not lead["eligible"]:
            reason = lead["rejection"]
            stats["rejections"][reason] = stats["rejections"].get(reason, 0) + 1
            continue
        ranked.append(lead)

    ranked.sort(key=lambda item: (item["score"], -(item["age_days"] if item["age_days"] is not None else 999)), reverse=True)
    stats["shortlisted"] = len(ranked)
    for lead in ranked[:MAX_ALERTS]:
        lead["id"] = hashlib.sha256(lead["username"].lower().encode()).hexdigest()[:20]
        lead["status"] = "EARLY_PROJECT_PROSPECT"
        lead["first_seen_at"] = utcnow().isoformat()
        lead["verification"] = "Manual review required; avatar content and token plans are not automatically confirmed."
        if send_alert(lead):
            stats["alerts_sent"] += 1
            stats["qualified"] += 1
            leads.append(lead)
            seen[lead["username"].lower()] = {
                "checked_at": utcnow().isoformat(),
                "status": "alerted",
                "lead_id": lead["id"]
            }
        else:
            print("Not marked seen because alert delivery failed:", lead["username"])

    seen["_meta"] = {
        "search_rotation": (rotation + MAX_SEARCH_REQUESTS) % len(SEARCH_TERMS),
        "last_search_terms": selected,
        "last_tweet_searches": selected_tweet_queries,
        "tweet_rotation": (tweet_rotation + MAX_TWEET_SEARCH_REQUESTS) % len(TWEET_SEARCH_QUERIES),
        "updated_at": utcnow().isoformat()
    }
    save_json(SEEN_FILE, seen)
    save_json(LEADS_FILE, leads[-2000:])
    print("RUN SUMMARY:", json.dumps(stats, ensure_ascii=False))
    print("No schedule configured. Existing X Hunter and all other radar workflows remain separate and unchanged.")

if __name__ == "__main__":
    main()
