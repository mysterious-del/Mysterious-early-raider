# Mysterious X Hunter

Separate X-first discovery workflow for early token launches, memecoins, presales, fair launches, CA announcements and utility products explicitly planning a token.

Upload the script, workflow, `seen_x_projects.json` (contents `{}`), and `x_project_leads.json` (contents `[]`). It uses existing GitHub Actions secrets `BOT_TOKEN` and `CHAT_ID`; no paid X API key is required.

Limitations: this first version searches public X pages indexed by Bing RSS. It is not the official X API and cannot guarantee every new account or post. Follower counts and account creation dates are not reliably available, so they are not invented. Search result dates are not account creation dates. Verify project identity, token plans and launch claims before outreach. This workflow does not replace existing radars.
