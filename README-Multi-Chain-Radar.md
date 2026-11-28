# Mysterious Early Radar — Multi-Chain Discovery

This is a separate module. It does not replace or modify radar.py, research.py, or the existing Solana developer radar.

## Ecosystems
Solana, Ethereum, Base, BNB Chain, Arbitrum, Optimism, Polygon, Avalanche, Sui, TON, Cosmos and Near.

## How it works
- Searches recently created GitHub repositories.
- Looks for project descriptions and early development signals.
- Attempts to find possible X profiles through public search indexing.
- Sends up to eight Telegram alerts per run.
- Stores its own discovery history separately.

## Important limitations
This is not an X API replacement. It cannot search every X post or profile, confirm founders, or guarantee X profile matches. Verify all leads manually before outreach.

No paid X API, account passwords, session cookies or access-control bypasses are used.

## Running it
Open GitHub → Actions → Mysterious Multi-Chain Radar → Run workflow.

It also runs automatically every three hours.
