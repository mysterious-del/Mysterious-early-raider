import os, re, json, hashlib, time, html, xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlparse, unquote, parse_qs
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
SEEN = os.path.join(ROOT, "seen_x_projects.json")
LEADS = os.path.join(ROOT, "x_project_leads.json")
BOT = os.getenv("BOT_TOKEN", "")
CHAT = os.getenv("CHAT_ID", "")
SORSA_API_KEY = os.getenv("SORSA_API_KEY", "").strip()
MAX = int(os.getenv("MAX_ALERTS_PER_RUN", "8"))
S = requests.Session()
S.headers.update({"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"})

NOISE = [
    "job", "hiring", "course", "tutorial", "giveaway only", "airdrop checker",
    "price prediction", "signals group", "trading bot", "bounty submission",
    "sdk", "software library", "developer documentation", "coding tutorial"
]
LAUNCH_WORDS = [
    "launching soon", "token launch", "fair launch", "stealth launch", "ca soon",
    "contract address", "presale", "launch date",
    "launching today", "launching this week", "token is live", "token goes live",
    "ticker soon", "coin launch", "coming soon", "launch soon",
    "just launched", "new token", "token deployed", "contract deployed",
    "telegram is live", "telegram community", "join our telegram",
    "discord is live", "join our discord", "community is live",
    "community now live", "our telegram is live", "our discord is live"
]
UTILITY_WORDS = [
    "utility token", "tge", "token generation event", "token coming",
    "token planned", "will launch a token", "tokenomics", "upcoming token"
]
PROJECT_WORDS = [
    "project", "token", "memecoin", "meme coin", "protocol", "app",
    "platform", "community", "presale", "launch", "building"
]
CHAIN_WORDS = [
    "solana", "base", "ethereum", "bnb", "bsc", "sui", "ton", "arbitrum",
    "optimism", "avalanche", "polygon", "monad", "berachain", "aptos", "cosmos", "near"
]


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
    """Unwrap common search redirects and recover embedded X/Twitter URLs."""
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
    """Small set of high-intent searches; avoid noisy CA acronym and generic launch queries."""
    return [
        'site:x.com ("fair launch" OR "stealth launch" OR "launching soon") (Solana OR Base OR Ethereum OR BNB)',
        'site:x.com ("CA soon" OR "ticker soon" OR "contract address soon") (Solana OR Base OR Ethereum OR BNB)',
        'site:x.com ("our token" OR "our presale" OR "we are launching" OR "we\'re launching") (Sui OR TON OR Arbitrum OR Optimism OR Avalanche)',
        'site:x.com ("TGE" OR "tokenomics" OR "native token") ("we are building" OR "we\'re building" OR "our protocol" OR "our app")',
        'site:twitter.com ("fair launch" OR "stealth launch" OR "ticker soon" OR "CA soon") (Solana OR Base OR Ethereum OR BNB)',
        'site:twitter.com ("our token" OR "our presale" OR "TGE" OR "tokenomics") (Sui OR TON OR Monad OR Berachain OR Aptos)'
    ]


def parse_rss(content):
    try:
        root = ET.fromstring(content)
        results = []
        for item in root.findall(".//item"):
            results.append({
                "title": clean(item.findtext("title")),
                "url": original_url(clean(item.findtext("link"))),
                "snippet": clean(item.findtext("description")),
                "date": clean(item.findtext("pubDate")),
                "source": "Bing RSS"
            })
        return results
    except ET.ParseError:
        return []


def parse_ddg(content):
    """Best-effort parser for DuckDuckGo public HTML search results."""
    results = []
    blocks = re.findall(r'<div class="result[^\"]*"[\s\S]*?</div>\s*</div>', content, re.I)
    if not blocks:
        blocks = re.findall(r'<div class="web-result[^\"]*"[\s\S]*?</div>', content, re.I)
    for block in blocks:
        link = re.search(r'<a[^>]+href="([^\"]+)"[^>]*>([\s\S]*?)</a>', block, re.I)
        if not link:
            continue
        url = original_url(html.unescape(link.group(1)))
        title = clean(re.sub(r"<[^>]+>", " ", link.group(2)))
        snippet_match = re.search(
            r'class="(?:result__snippet|result-snippet)"[^>]*>([\s\S]*?)</',
            block, re.I
        )
        snippet = clean(re.sub(r"<[^>]+>", " ", snippet_match.group(1))) if snippet_match else ""
        results.append({"title": title, "url": url, "snippet": snippet, "date": "", "source": "DuckDuckGo"})
    return results


def search(query, stats):
    """Use Bing first; try DDG whenever Bing supplies no usable X profile/post URL."""
    rows = []
    try:
        response = S.get(
            "https://www.bing.com/search",
            params={"format": "rss", "q": query},
            timeout=18
        )
        code_key = "bing_http_" + str(response.status_code)
        stats[code_key] = stats.get(code_key, 0) + 1
        bing_rows = parse_rss(response.text) if response.status_code == 200 else []
        stats["bing_results"] += len(bing_rows)
        rows.extend(bing_rows)
        if bing_rows and stats.get("debug_samples", 0) < 3:
            for row in bing_rows[:4]:
                print("DEBUG BING:", json.dumps(row, ensure_ascii=False))
            stats["debug_samples"] = stats.get("debug_samples", 0) + 1
    except requests.RequestException as error:
        stats["bing_errors"] += 1
        print("Bing request failed:", str(error)[:180])

    # Do not let unrelated Bing results suppress the free fallback.
    if not any(get_handle(item.get("url", "")) for item in rows):
        try:
            response = S.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                timeout=15
            )
            code_key = "ddg_http_" + str(response.status_code)
            stats[code_key] = stats.get(code_key, 0) + 1
            if response.status_code == 202:
                stats["ddg_challenges"] += 1
            ddg_rows = parse_ddg(response.text) if response.status_code == 200 else []
            stats["ddg_results"] += len(ddg_rows)
            rows.extend(ddg_rows)
        except requests.RequestException as error:
            stats["ddg_errors"] += 1
            print("DuckDuckGo request failed:", str(error)[:180])
    return rows


def sorsa_search(stats):
    """Bounded X-native search; keep each query within practical X operator limits."""
    if not SORSA_API_KEY:
        stats["sorsa_skipped_no_key"] = 1
        return []
    # Preserve the existing two-request-per-day scheduled budget.
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and datetime.now(timezone.utc).hour not in (0, 12):
        stats["sorsa_skipped_schedule_interval"] = 1
        return []

    # Rotate focused searches across the two existing daily Sorsa request slots.
    # This improves discovery variety without increasing API calls or weakening filters.
    group_a = "(Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Arbitrum OR Optimism)"
    group_b = "(Avalanche OR Polygon OR Cosmos OR Near OR Monad OR Berachain OR Aptos)"
    all_chains = "(Solana OR Base OR Ethereum OR BNB OR Sui OR TON OR Arbitrum OR Optimism OR Avalanche OR Polygon OR Cosmos OR Near OR Monad OR Berachain OR Aptos)"

    if os.getenv("GITHUB_EVENT_NAME") == "schedule":
        if datetime.now(timezone.utc).hour == 0:
            # Slot A: direct owner-led launches, presales and contract/ticker announcements.
            query = (
                '("our token" OR "our presale" OR "our launch" OR "launching our" '
                'OR "we are launching" OR "we\'re launching" OR "fair launch" '
                'OR "stealth launch" OR "CA soon" OR "ticker soon") '
                f'{group_a} lang:en -filter:replies'
            )
        else:
            # Slot B: utility projects with explicit token/TGE plans and live communities.
            query = (
                '("tokenomics" OR "native token" OR "upcoming token" OR "token planned" '
                'OR "utility token" OR "token generation event" OR "our TGE" '
                'OR "telegram is live" OR "discord is live") '
                f'{group_b} lang:en -filter:replies'
            )
    else:
        # Manual run: one focused owner-led query across all target ecosystems.
        query = (
            '("our token" OR "our presale" OR "our launch" OR "launching our" '
            'OR "we are launching" OR "we\'re launching" OR "fair launch" '
            'OR "stealth launch" OR "tokenomics" OR "native token" OR "upcoming token") '
            f'{all_chains} lang:en -filter:replies'
        )

    print("Sorsa query characters:", len(query))
    try:
        response = S.post(
            "https://api.sorsa.io/v3/search-tweets",
            headers={"ApiKey": SORSA_API_KEY, "Content-Type": "application/json"},
            json={"query": query, "order": "latest"},
            timeout=25
        )
        code_key = "sorsa_http_" + str(response.status_code)
        stats[code_key] = stats.get(code_key, 0) + 1
        if response.status_code != 200:
            print("Sorsa search response:", response.status_code, response.text[:250])
            if response.status_code in (402, 403):
                print("Sorsa quota/key may be unavailable; no paid fallback is configured.")
            return []

        payload = response.json()
        if not isinstance(payload, dict):
            stats["sorsa_errors"] += 1
            print("Sorsa returned an unexpected response format.")
            return []
        if payload.get("ok") is False:
            stats["sorsa_errors"] += 1
            print("Sorsa API error:", str(payload.get("error", {}))[:250])
            return []

        data = payload.get("data")
        tweets = payload.get("tweets") or (data.get("tweets") if isinstance(data, dict) else []) or []
        if not tweets:
            print("Sorsa returned zero tweets. Response keys:", sorted(payload.keys()))
            if isinstance(data, dict):
                print("Sorsa data keys:", sorted(data.keys()))
        stats["sorsa_tweets_received"] += len(tweets)
        rows = []
        for tweet in tweets:
            user = tweet.get("user") or tweet.get("author") or {}
            handle = user.get("username") or user.get("screen_name") or ""
            tweet_id = tweet.get("id") or tweet.get("id_str")
            if not handle or not re.fullmatch(r"[A-Za-z0-9_]{1,15}", str(handle)):
                continue
            post_url = tweet.get("url") or tweet.get("tweet_url")
            if not post_url and tweet_id:
                post_url = f"https://x.com/{handle}/status/{tweet_id}"
            text = clean(tweet.get("full_text") or tweet.get("text") or "")
            followers = user.get("followers_count", user.get("followers"))
            try:
                followers = int(followers) if followers is not None else None
            except (TypeError, ValueError):
                followers = None
            rows.append({
                "title": text,
                "url": post_url or f"https://x.com/{handle}",
                "snippet": text,
                "date": tweet.get("created_at") or tweet.get("created_at_datetime") or "",
                "followers": followers,
                "profile_description": clean(user.get("description") or user.get("bio") or ""),
                "profile_url": user.get("url") or "",
                "profile_entities": user.get("entities") or {},
                "source": "Sorsa X search"
            })
        stats["sorsa_results"] += len(rows)
        return rows
    except (requests.RequestException, ValueError) as error:
        stats["sorsa_errors"] += 1
        print("Sorsa request failed:", str(error)[:200])
        return []



def sorsa_user_search(stats):
    """Find low-visibility project accounts from profile bios using one Sorsa request."""
    if not SORSA_API_KEY:
        stats["sorsa_skipped_no_key"] = 1
        return []
    if os.getenv("GITHUB_EVENT_NAME") == "schedule" and datetime.now(timezone.utc).hour != 12:
        stats["sorsa_skipped_schedule_interval"] = 1
        return []

    # Search Users returns profiles (including bio and follower count) in one request.
    # This is used for the noon scheduled slot and manual tests; it does not add a call.
    query = "tokenomics"
    print("Sorsa endpoint: search-users")
    print("Sorsa profile query:", query)
    try:
        response = S.post(
            "https://api.sorsa.io/v3/search-users",
            headers={"ApiKey": SORSA_API_KEY, "Content-Type": "application/json"},
            json={"query": query},
            timeout=25
        )
        code_key = "sorsa_user_http_" + str(response.status_code)
        stats[code_key] = stats.get(code_key, 0) + 1
        if response.status_code != 200:
            print("Sorsa user search response:", response.status_code, response.text[:250])
            return []

        payload = response.json()
        if not isinstance(payload, dict) or payload.get("ok") is False:
            stats["sorsa_user_errors"] += 1
            print("Sorsa user search returned an unexpected response.")
            return []

        data = payload.get("data")
        users = payload.get("users") or (data.get("users") if isinstance(data, dict) else []) or []
        stats["sorsa_user_profiles_received"] += len(users)
        rows = []
        for user in users:
            handle = user.get("username") or ""
            if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", str(handle)):
                continue
            bio = clean(user.get("description") or "")
            followers = user.get("followers_count")
            try:
                followers = int(followers) if followers is not None else None
            except (TypeError, ValueError):
                followers = None
            bio_urls = user.get("bio_urls") or []
            rows.append({
                "title": clean((user.get("display_name") or "") + " " + bio),
                "url": "https://x.com/" + handle,
                "snippet": bio,
                "date": None,
                "followers": followers,
                "profile_description": bio,
                "profile_url": " ".join(str(url) for url in bio_urls),
                "profile_entities": user.get("entities") or {},
                "protected": bool(user.get("protected", False)),
                "source": "Sorsa X profile search"
            })
        stats["sorsa_user_results"] += len(rows)
        if not rows:
            print("Sorsa user search returned no usable profiles.")
        return rows
    except (requests.RequestException, ValueError) as error:
        stats["sorsa_user_errors"] += 1
        print("Sorsa user search failed:", str(error)[:200])
        return []



def extract_project_links(text):
    """Extract public project links explicitly included in the discovered X post."""
    links = {"telegram": [], "discord": [], "website": [], "other": []}
    raw_urls = re.findall(r"https?://[^\s<>\"']+", text or "", re.I)
    for raw in raw_urls:
        url = raw.rstrip(").,;!?]}")
        try:
            parsed = urlparse(url)
            host = (parsed.netloc or "").lower().split("@")[-1].split(":")[0]
            if not host:
                continue
            if host in ("t.me", "telegram.me", "telegram.dog") or host.endswith(".t.me"):
                category = "telegram"
            elif host in ("discord.gg", "discord.com", "www.discord.com"):
                category = "discord"
            elif host in ("x.com", "www.x.com", "twitter.com", "www.twitter.com", "t.co"):
                continue
            elif host in ("instagram.com", "www.instagram.com", "youtube.com", "www.youtube.com",
                          "youtu.be", "tiktok.com", "www.tiktok.com", "medium.com",
                          "github.com", "www.github.com", "warpcast.com", "farcaster.xyz"):
                category = "other"
            else:
                category = "website"
            if url not in links[category]:
                links[category].append(url)
        except Exception:
            continue
    return {key: values[:5] for key, values in links.items() if values}


def candidate(item, stats=None):
    def reject(reason):
        if stats is not None:
            counts = stats.setdefault("rejection_reasons", {})
            counts[reason] = counts.get(reason, 0) + 1

            samples = stats.setdefault("rejection_samples", [])
            if len(samples) < 5:
                samples.append({
                    "reason": reason,
                    "handle": get_handle(item.get("url", "")),
                    "evidence": clean(
                        item.get("title", "") + " " + item.get("snippet", "")
                    )[:260]
                })
        return None

    handle = get_handle(item.get("url", ""))
    if not handle:
        return reject("missing_handle")
    if item.get("protected"):
        return reject("protected_account")

    evidence = clean(
        item.get("title", "") + " " + item.get("snippet", "")
    )
    lower = evidence.lower()
    handle_lower = handle.lower()

    # Reject obvious noise and third-party promotion.
    promo_signals = [
        "top crypto projects", "best crypto projects",
        "check out this project", "don't miss this",
        "alpha call", "gem alert", "signals",
        "airdrop hunters", "listing alert",
        "presale list", "launchpad listing",
        "token launches today", "new launches today",
        "retweet to win", "follow and retweet"
    ]

    if any(word in lower for word in NOISE + promo_signals):
        return reject("noise_or_promotion")

    # Avoid major platforms, listing services and news accounts.
    excluded_handles = {
        "gempad_app", "coinradarnews", "solana",
        "ethereum", "base", "bnbchain", "sui",
        "arbitrum", "optimism", "avax", "0xpolygon",
        "pumpfun", "raydium", "jupiterexchange"
    }

    if handle_lower in excluded_handles:
        return reject("excluded_platform_or_news_account")

    followers = item.get("followers")
    if isinstance(followers, int) and followers > 10000:
        return reject("large_account_over_10000_followers")

    launch = [word for word in LAUNCH_WORDS if word in lower]
    # A contract-address marker is useful launch evidence; "memecoin" alone
    # is not proof that a new launch is happening.
    if re.search(r"\bCA\s*:", evidence, re.I):
        launch.append("contract address (CA)")
    utility = [word for word in UTILITY_WORDS if word in lower]

    token_terms = [
        word for word in [
            "token", "memecoin", "meme coin", "ticker",
            "contract address", "ca soon", "presale",
            "tge", "tokenomics"
        ] if word in lower
    ]

    # Match ecosystem names as whole words. This prevents "ton" matching
    # inside unrelated words such as "tokenomics".
    chains = [
        word for word in CHAIN_WORDS
        if re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", lower)
    ]

    if not (launch or utility):
        return reject("no_launch_or_token_plan_signal")

    if not any(word in lower for word in PROJECT_WORDS):
        return reject("no_project_context")

    # Accept varied first-person launch/build language without loosening token evidence.
    profile_description = clean(item.get("profile_description", ""))
    profile_lower = profile_description.lower()

    # Research, news, education and commentary accounts are not project leads.
    # Only override this exclusion when the bio clearly identifies a project
    # founder, creator or core/project team member.
    non_project_profile_signals = [
        "independent research", "crypto research", "blockchain research",
        "research analyst", "market analyst", "crypto analyst",
        "news account", "crypto news", "blockchain news", "web3 news",
        "crypto media", "blockchain media", "journalist", "news reporter",
        "educator", "education", "training", "tutorials",
        "commentary", "commentator", "newsletter",
        "market insights", "daily crypto updates", "data provider"
    ]
    clear_project_role = bool(re.search(
        r"\b(?:founder|co-founder|cofounder|creator|core team|project team|team behind)\b",
        profile_lower
    ))
    if (
        any(signal in profile_lower for signal in non_project_profile_signals)
        and not clear_project_role
    ):
        return reject("research_news_education_or_commentary_account")

    # A generic founder bio is not enough: tie the person to a named project/team,
    # or explicitly identify the account as that project's official account.
    bio_owner_signal = bool(re.search(
        r"\b(?:official (?:project )?account (?:for|of)|founder of|co-founder of|"
        r"cofounder of|creator of|core team (?:at|for)|project team (?:at|for)|"
        r"team behind)\b",
        profile_lower
    ))

    # Require a clear claim of project ownership, not generic first-person
    # wording such as "I launched" or "we are building", which promoters use too.
    explicit_owner_signals = [
        "our token", "our project", "our presale", "our launch",
        "our tge", "our contract", "our tokenomics", "our mainnet",
        "our protocol", "our platform", "our app", "our ecosystem",
        "our testnet", "our dapp", "our game", "our wallet",
        "launching our token", "launching our project",
        "we are launching our", "we're launching our",
        "we will launch our", "we'll launch our",
        "we plan to launch our", "we're planning our",
        "we are planning our", "we intend to launch our",
        "we're preparing our", "we are preparing our",
        "we're developing our", "we are developing our",
        "we've launched our", "we have launched our",
        "our upcoming token", "our upcoming presale",
        "our upcoming launch", "our token is", "our token will",
        "our project will", "we're building our",
        "we are building our", "my token", "my project",
        "my presale", "my launch"
    ]

    first_person_owner_signal = any(
        phrase in lower for phrase in explicit_owner_signals
    )
    # An explicit founder/official/team bio can support a launch post that
    # uses brand-style wording instead of "we" or "our".
    bio_supported_owner_signal = (
        bio_owner_signal and bool(launch or utility) and bool(token_terms)
    )
    owner_signal = first_person_owner_signal or bio_supported_owner_signal
    owner_signal_reason = (
        "First-person project-owner wording"
        if first_person_owner_signal
        else "Founder/official project bio plus token-launch evidence"
    )

    third_party_signals = [
        "they are launching", "they're launching",
        "this project is launching", "check their profile",
        "follow them", "the team announced", "dev announced",
        "another project", "someone launched", "news from @",
        "big news from @", "tge news from @", "update from @",
        "announcement from @", "what makes @", "interesting to me",
        "i'm watching", "my take on", "here's why i'm bullish",
        "project spotlight", "daily crypto news", "morning crypto",
        "weekly roundup", "market update", "watchlist"
    ]

    if any(word in lower for word in third_party_signals):
        return reject("third_party_commentary_or_promotion")

    names_another_account = bool(re.search(
        r"@\w+\s+(?:is|are)\s+(?:preparing|launching|moving closer)",
        lower
    ))

    if names_another_account:
        return reject("post_describes_another_account")

    if not owner_signal:
        return reject("no_first_person_project_owner_evidence")

    crypto_context = bool(chains) or bool(re.search(
        r"\$[A-Za-z][A-Za-z0-9]{1,11}\b|\b(?:crypto|blockchain|on-chain|web3)\b",
        lower
    ))

    if not token_terms or not crypto_context:
        return reject("missing_token_or_crypto_context")


    score = 35
    reasons = [owner_signal_reason]
    if isinstance(followers, int):
        if followers <= 200:
            score += 25
            reasons.append(
                f"Very low visibility: {followers} followers"
            )
        elif followers <= 500:
            score += 18
            reasons.append(
                f"Low visibility: {followers} followers"
            )
        elif followers <= 2000:
            score += 8
            reasons.append(
                f"Smaller account: {followers} followers"
            )

    if launch:
        score += min(25, 10 + 3 * len(launch))
        reasons.append("Token launch evidence detected")

    if utility:
        score += 15
        reasons.append("Possible utility project with token/TGE evidence")

    if token_terms:
        score += min(12, 3 * len(token_terms))
        reasons.append("Token-related evidence detected")

    if chains:
        score += 5
        reasons.append(
            "Ecosystem: " + ", ".join(sorted(set(chains)))
        )

    post_url = original_url(item.get("url", ""))
    profile_link_text = " ".join([
        item.get("profile_description", "") or "",
        item.get("profile_url", "") or "",
        json.dumps(item.get("profile_entities", {}), ensure_ascii=False)
    ])
    project_links = extract_project_links(evidence + " " + profile_link_text)

    if "/status/" in post_url:
        reasons.append("Direct X post evidence")

    return {
        "id": hashlib.sha256(
            handle.lower().encode()
        ).hexdigest()[:24],
        "x_handle": handle,
        "x_profile": "https://x.com/" + handle,
        "source_post": (
            post_url if "/status/" in post_url else None
        ),
        "project_links": project_links,
        "evidence": evidence[:700],
        "search_date": item.get("date") or None,
        "ecosystems": sorted(set(chains)),
        "followers": followers if isinstance(followers, int) else None,
        "discovery_source": item.get("source") or "Public search index",
        "launch_signals": launch,
        "utility_token_signals": utility,
        "score": min(score, 100),
        "reasons": reasons,
        "first_seen": now(),
        "status": "PENDING",
        "note": (
            "Candidate identified through public search/API evidence. "
            "Project ownership, account age, token authenticity and "
            "launch status require manual verification."
        )
    }



def send(lead):
    if not BOT or not CHAT:
        print("Telegram secrets missing")
        return False
    message = (
        "MYSTERIOUS X HUNTER - EARLY TOKEN PROJECT\n\n"
        f"Priority: {lead['score']}/100\nAccount: @{lead['x_handle']}\n"
        f"X: {lead['x_profile']}\nPost: {lead.get('source_post') or 'Not available'}\n"
        "Project links:\n" + "\n".join(
            f"{label.title()}: {url}"
            for label, urls in (lead.get("project_links") or {}).items()
            for url in urls
        ) + ("\n" if lead.get("project_links") else "None found in source post\n") +
        f"Followers: {lead.get('followers') if lead.get('followers') is not None else 'Unavailable'}\n"
        f"Source: {lead.get('discovery_source') or 'Unknown'}\n"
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
    stats = {
        "bing_results": 0, "ddg_results": 0, "bing_errors": 0,
        "ddg_errors": 0, "ddg_challenges": 0,
        "sorsa_results": 0, "sorsa_tweets_received": 0, "sorsa_errors": 0,
        "sorsa_user_results": 0, "sorsa_user_profiles_received": 0, "sorsa_user_errors": 0,
        "sorsa_skipped_no_key": 0, "x_urls_extracted": 0, "non_x_results": 0,
        "candidate_rejections": 0, "qualified_candidates": 0, "rejection_samples": []
    }
    search_list = queries()
    print("Search queries:", len(search_list))

    # Keep one Sorsa request per run, but always search X posts rather than profile bios.
    # Scheduled runs retain the existing two daily UTC query slots; manual runs use
    # the focused owner-led launch query. Profile search remains available for a
    # future, separately tested discovery experiment and is not used by this Hunter.
    sorsa_rows = sorsa_search(stats)
    for item in sorsa_rows:
        handle = get_handle(item.get("url", ""))
        if not handle:
            stats["non_x_results"] += 1
            continue
        stats["x_urls_extracted"] += 1
        lead = candidate(item, stats)
        if lead:
            stats["qualified_candidates"] += 1
            key = lead["x_handle"].lower()
            if key not in found or lead["score"] > found[key]["score"]:
                found[key] = lead
        else:
            stats["candidate_rejections"] += 1

    for index, query in enumerate(search_list, 1):
        for item in search(query, stats):
            handle = get_handle(item.get("url", ""))
            if not handle:
                stats["non_x_results"] += 1
                continue
            stats["x_urls_extracted"] += 1
            lead = candidate(item, stats)
            if lead:
                stats["qualified_candidates"] += 1
                key = lead["x_handle"].lower()
                if key not in found or lead["score"] > found[key]["score"]:
                    found[key] = lead
            else:
                stats["candidate_rejections"] += 1
        if index % 10 == 0:
            total = stats["bing_results"] + stats["ddg_results"] + stats["sorsa_results"]
            print(f"Queries {index}/{len(search_list)}; search results {total}; X URLs {stats['x_urls_extracted']}; unique accounts {len(found)}")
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
    print("Public search/API discovery only; not full X API coverage.")


if __name__ == "__main__":
    main()
