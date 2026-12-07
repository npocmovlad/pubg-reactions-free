# PUBG reactions to Telegram

Production polls PUBG Clips and PUBG Report every two minutes in the existing Railway service. Each cycle runs in a fresh process, has a 100-second timeout, and cleans up its browser processes and temporary directory. A mounted persistent volume and an exclusive lock preserve delivery state across deployment and prevent overlapping publishers.

Clips pagination is scanned in batches of 100. Kills and deaths with recordings use clickable previews and watch buttons. Cross-source records are deduplicated by opponent, event time and direction. Only the Railway worker publishes to @shooookills; the workflows here cannot send production posts. Their manual source-verification mode is dry-run only.

The public state file contains only version-3 HMAC-SHA256 fingerprints generated from public PUBG Clips and PUBG Report records. It contains no message text, player names, match history, URLs, API keys or private Railway database contents. The bot token stays in existing secret storage. A changed token requires a new validated fingerprint baseline.

An independent hourly ChatGPT operational task triggers the health job by updating state/check-now.txt. This job verifies a recent successful production cycle, including Telegram permissions and both source checks, and backs up only the worker's public fingerprints. It has no Telegram credential. Keep the existing ChatGPT task and GitHub connection enabled; GitHub native cron was not reliably dispatching in this account.

Production health: https://pubg-kill-bot-production.up.railway.app/healthz

The task may request a fresh deployment through the existing private source repository when the worker is stalled. It must respect deliberate pauses and never erase delivery history. Successful checks stay silent.

Railway is restricted to zero-cost operation. The account is currently on Trial; the Free selection becomes available after Trial. The operational task is configured to choose only Free ($0) when available and redeploy if needed, never Hobby/Pro or a paid add-on. This future account transition is pending until Railway exposes that option.

There is no shared transaction between Telegram and a filesystem: a crash immediately after Telegram accepts a message and before its checkpoint can still cause a repeat. Free hosting and external source availability are not uptime guarantees.

Validation: python -m unittest test_reactions -v
