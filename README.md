# PUBG reactions to Telegram

Scheduled checks every five minutes on standard GitHub Actions Ubuntu runners. GitHub may delay scheduled jobs. Only confirmed recordings are posted; ordinary kills without recordings wait in the database.

Secrets: TELEGRAM_BOT_TOKEN, PUBG_API_KEY, STATE_KEY. Delivery history is encrypted with an independent Fernet key and committed after every changed run, including partial failures. Missing or invalid history prevents a fresh start. Runs are serialized. No pull request executes the delivery job. Weekly activity checkpoints keep the repository active.

Telegram and GitHub cannot share a transaction: a crash between sending a message and saving its ID can still cause a repeat. Keep the encrypted history and STATE_KEY for recovery.
