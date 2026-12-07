# PUBG reactions to Telegram

Checks PUBG Clips and PUBG Report directly every five minutes using standard free Ubuntu GitHub Actions runners. GitHub may delay scheduled jobs. Source failures are visible as failed runs and retried by the next schedule; one unavailable source does not prevent delivery from the other.

Clips pagination is scanned in batches of 100. Only kills and deaths with recordings are published, with large clickable previews and watch buttons. The same event from both sources is deduplicated by opponent, event time and direction.

`state/seen.json` contains only keyed HMAC-SHA256 fingerprints. It contains no message texts, player names, match history, URLs or API keys. The bot token is held in GitHub Actions Secrets and is used as the HMAC key. Rotating it requires reseeding these fingerprints first. Never commit a Telegram token, config.json, environment file or database.

State is committed after each delivered post, and after partial runs. Concurrency prevents overlapping scheduled jobs. Missing or invalid state fails closed. Weekly activity checkpoints prevent inactivity-based schedule expiry. The initial baseline was built solely from the public PUBG Clips and PUBG Report profiles at migration time. No private Telegram/Railway database was imported. Existing source records form the baseline; newly discovered source records are delivered.

There is no shared transaction between Telegram and GitHub: a crash after Telegram accepts a message but before its checkpoint is pushed can still cause a repeat. Scheduled execution is not an uptime guarantee. Only one host should publish at a time.

Scheduling is enabled for `@shooookills` with repository variable `BOT_ENABLED=true`; scheduled runs publish automatically. Manual runs default to dry-run mode, so uncheck that option only when testing real delivery. To verify: `python -m unittest test_reactions -v`.

An independent hourly ChatGPT health check verifies recent production logs and, when polling has stalled, updates only `state/check-now.txt`. A main-branch push limited to that path starts another delivery cycle without relying on GitHub's cron dispatcher. This recovery check needs the owner's existing ChatGPT scheduled task and connected GitHub access. Healthy checks stay silent; unresolved recovery failures are reported. Keep the task and GitHub connection enabled for the hourly fallback.
