import os
import re
import json
import hashlib
from datetime import datetime, timezone

import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
SEEN_FILE = os.path.join(ROOT, "seen_free_launches.json")
LEADS_FILE = os.path.join(ROOT, "free_launch_leads.json")
BOT = os.getenv("BOT_TOKEN", "").strip()
CHAT = os.getenv("CHAT_ID", "").strip()
API_URL = "https://api.dexscreener.com/token-profiles/latest/v1"
MAX_ALERTS = 5
TIMEOUT = 25

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mysterious-Free-Launch-Scout/1.0"})

CHAIN_NAMES = {
    "solana": "Solana", "ethereum": "Ethereum", "base": "Base",
    "bsc": "BNB Chain", "arbitrum": "Arbitrum", "optimism": "Optimism",
    "polygon": "Polygon", "avalanche": "Avalanche", "sui": "Sui",
    "ton": "TON", "aptos": "Aptos", "berachain": "Berachain",
    "monad": "Monad", "near": "Near", "cosmos": "Cosmos"
}
# Require an explicit token or launch signal; broad words like
# "ecosystem", "web3", or "utility" alone create irrelevant app matches.
RELEVANCE = re.compile(
    r"\b(token|tokens|coin|coins|memecoin|meme coin|launch|launching|"
    r"presale|tge|ticker|contract address|\$[A-Z]{2,10})\b", re.I
)
NOISE = re.compile(
    r"\b(signal group|price prediction|airdrop checker|trading signals|"
    r"job board|tutorial|course|sdk|developer tool|code library)\b", re.I
)
X_PROFILE = re.compile(
    r"^https?://(?:www\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/?(?:\?.*)?$",
    re.I
)


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, value):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def extract_x_profile(links):
    for item in links or []:
        url = (item.get("url") or "").strip()
        match = X_PROFILE.match(url)
        if match:
            handle = match.group(1)
            if handle.lower() not in {"home", "explore", "search", "i"}:
                return handle, "https://x.com/" + handle
    return None, None


def telegram(message):
    if not BOT or not CHAT:
        print("Telegram credentials missing; alert not sent.")
        return False
    try:
        response = SESSION.post(
            f"https://api.telegram.org/bot{BOT}/sendMessage",
            json={"chat_id": CHAT, "text": message, "disable_web_page_preview": True},
            timeout=TIMEOUT
        )
        print(f"Telegram HTTP {response.status_code}")
        return response.ok
    except requests.RequestException as exc:
        print(f"Telegram error: {exc}")
        return False


def main():
    print("Mysterious Free Launch Scout — DEX Screener public source")
    seen = load_json(SEEN_FILE, {})
    leads = load_json(LEADS_FILE, [])
    if not isinstance(seen, dict):
        seen = {}
    if not isinstance(leads, list):
        leads = []

    try:
        response = SESSION.get(API_URL, timeout=TIMEOUT)
        print(f"DEX Screener HTTP {response.status_code}")
        response.raise_for_status()
        profiles = response.json()
        if not isinstance(profiles, list):
            raise ValueError("Unexpected API response shape")
    except (requests.RequestException, ValueError) as exc:
        print(f"Source unavailable: {exc}")
        return

    print(f"Profiles received: {len(profiles)}")
    candidates = []
    rejected = {"no_x_profile": 0, "missing_description": 0, "weak_project_signal": 0, "unsupported_chain": 0}

    for profile in profiles:
        chain = (profile.get("chainId") or "").lower()
        token = (profile.get("tokenAddress") or "").strip()
        description = re.sub(r"\s+", " ", (profile.get("description") or "")).strip()
        handle, x_url = extract_x_profile(profile.get("links"))
        if not handle:
            rejected["no_x_profile"] += 1
            continue
        if not description:
            rejected["missing_description"] += 1
            continue
        if not RELEVANCE.search(description) or NOISE.search(description):
            rejected["weak_project_signal"] += 1
            continue
        if chain not in CHAIN_NAMES:
            rejected["unsupported_chain"] += 1
            continue
        if not token:
            continue

        key = hashlib.sha256(f"{chain}:{token.lower()}".encode()).hexdigest()
        if key in seen:
            continue
        website = next(
            (x.get("url") for x in (profile.get("links") or [])
             if (x.get("label") or "").lower() == "website" and x.get("url")),
            ""
        )
        candidates.append({
            "id": key,
            "x_handle": handle,
            "x_profile": x_url,
            "chain": CHAIN_NAMES[chain],
            "token_address": token,
            "dexscreener_url": profile.get("url") or "",
            "description": description[:700],
            "website": website,
            "updated_at": profile.get("updatedAt") or "Not provided by source",
            "discovery_source": "DEX Screener latest token profiles",
            "first_seen": datetime.now(timezone.utc).isoformat(),
            "status": "PENDING"
        })

    print(f"Candidates after basic checks: {len(candidates)}")
    print("Rejections: " + json.dumps(rejected, sort_keys=True))
    sent = 0
    for lead in candidates:
        if sent >= MAX_ALERTS:
            break
        lines = [
            "🛰️ MYSTERIOUS FREE-SOURCE LEAD",
            f"X: {lead['x_profile']}",
            f"Network: {lead['chain']}",
            f"Token: {lead['token_address']}",
            f"DEX Screener: {lead['dexscreener_url']}",
            f"Project description: {lead['description']}",
            f"Website: {lead['website'] or 'Not listed'}",
            f"Profile update: {lead['updated_at']}",
            "Followers/account age: NOT VERIFIED",
            "Review the X account, ownership, launch status, contract and whether the project could need community growth. Discovery is not an endorsement."
        ]
        if telegram("\n".join(lines)):
            lead["status"] = "SENT"
            seen[lead["id"]] = lead["first_seen"]
            leads.append(lead)
            sent += 1

    save_json(SEEN_FILE, seen)
    save_json(LEADS_FILE, leads[-1000:])
    print(json.dumps({
        "profiles_received": len(profiles),
        "new_candidates": len(candidates),
        "alerts_sent": sent,
        "tracked_leads": len(leads)
    }, sort_keys=True))


if __name__ == "__main__":
    main()
