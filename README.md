# Lead scouts

Small agents that read public sources (news RSS, podcast titles, public lists and portfolio pages), extract
Indian business people with free AI models, find their public LinkedIn profile via web search, and deliver
results to a private Google Sheet. Runs on GitHub Actions.

All working data lives in `vault.enc`, encrypted with a key held only in the repository's secrets.
Nothing here logs in to any social network or sends any message.
