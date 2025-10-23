import os
from typing import Optional

DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "").strip()
GUILD_ID_ENV = os.getenv("GUILD_ID", "").strip()

# Storage
SUBMISSION_INDEX_PATH = os.getenv("SUBMISSION_INDEX_PATH", "data/submissions_index.json")
PLAYERS_DB = os.getenv("PLAYERS_DB", "data/players.json")
LEADERBOARD_LOCAL = os.getenv("LEADERBOARD_LOCAL", "public/data/leaderboard.json")

# Optional external JSON for /leaderboard fetch (if you host it)
LEADERBOARD_URL = os.getenv("LEADERBOARD_URL", "").strip()

# Leaderboard persistent message
LEADERBOARD_CHANNEL_ID = os.getenv("LEADERBOARD_CHANNEL_ID", "").strip()
LEADERBOARD_MESSAGE_ID = os.getenv("LEADERBOARD_MESSAGE_ID", "").strip()

# Submission rules
TEAM_SIZE = int(os.getenv("TEAM_SIZE", "1"))
MAX_REPLAY_AGE_DAYS = int(os.getenv("MAX_REPLAY_AGE_DAYS", "30"))
MAX_TIME_BETWEEN_REPLAYS_SEC = int(os.getenv("MAX_TIME_BETWEEN_REPLAYS_SEC", str(7 * 24 * 3600)))

# Per-tier channel mapping (preferred). e.g. "Bronze:111,Silver:222"
LEAGUE_CHANNEL_IDS = os.getenv("LEAGUE_CHANNEL_IDS", "").strip()

# Legacy (threads) – disabled by default
LEAGUE_THREADS_CHANNEL_ID = os.getenv("LEAGUE_THREADS_CHANNEL_ID", "").strip()
LEAGUE_THREAD_IDS = os.getenv("LEAGUE_THREAD_IDS", "").strip()

# Scoring
DECAY_SPAN = float(os.getenv("DECAY_SPAN", "20.0"))
DECAY_EXP = float(os.getenv("DECAY_EXP", "1.0"))

# Cache
CACHE_TTL = 30  # seconds

# GitHub auto-update for leaderboard
GITHUB_AUTO_UPDATE = os.getenv("GITHUB_AUTO_UPDATE", "true").strip().lower() == "true"
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_REPO = os.getenv("GITHUB_REPO", "").strip()
GITHUB_BASE_BRANCH = os.getenv("GITHUB_BASE_BRANCH", "main").strip()

def sync_guild_object_or_none(discord) -> Optional[object]:
    if not GUILD_ID_ENV:
        return None
    try:
        return discord.Object(id=int(GUILD_ID_ENV))
    except (TypeError, ValueError):
        return None