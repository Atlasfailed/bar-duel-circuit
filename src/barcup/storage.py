import json, os, time, asyncio, base64
from typing import Any, Dict, List, Optional
from .config import (SUBMISSION_INDEX_PATH, PLAYERS_DB, LEADERBOARD_LOCAL, 
                     GITHUB_AUTO_UPDATE, GITHUB_TOKEN, GITHUB_REPO, GITHUB_BASE_BRANCH)

os.makedirs(os.path.dirname(SUBMISSION_INDEX_PATH) or ".", exist_ok=True)
os.makedirs(os.path.dirname(PLAYERS_DB) or ".", exist_ok=True)
os.makedirs(os.path.dirname(LEADERBOARD_LOCAL) or ".", exist_ok=True)

# ---- Submissions index (replay ID dedupe) ------------------------------------

class SubmissionIndex:
    def __init__(self, path: str = SUBMISSION_INDEX_PATH):
        self.path = path
        self.ids = set()
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self.ids = set(map(str, data))
        except FileNotFoundError:
            self.ids = set()
        except Exception:
            self.ids = set()

    def contains_any(self, ids: List[str]) -> List[str]:
        return [i for i in ids if i in self.ids]

    def add_many(self, ids: List[str]):
        self.ids.update(ids)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(sorted(self.ids), f, indent=2)
        os.replace(tmp, self.path)

INDEX = SubmissionIndex()

# ---- Players DB (event leaderboard) -----------------------------------------

def load_players() -> Dict[str, Any]:
    try:
        with open(PLAYERS_DB, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception:
        return {}

def save_players(db: Dict[str, Any]) -> None:
    tmp = PLAYERS_DB + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PLAYERS_DB)

def ensure_player(db: Dict[str, Any], name: str, player_skill: float = 0.0) -> Dict[str, Any]:
    if name not in db:
        from .scoring import get_starting_score
        starting_score = get_starting_score(player_skill) if player_skill > 0 else 0.0
        db[name] = {
            "player": name,
            "score": starting_score,
            "wins": 0,
            "losses": 0,
            "best_defeated_mu": None,
            "matches": []
        }
    return db[name]

def export_leaderboard_local(rows: List[Dict[str, Any]]) -> None:
    try:
        with open(LEADERBOARD_LOCAL, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=2, ensure_ascii=False)
        
        # Auto-update GitHub if enabled
        if GITHUB_AUTO_UPDATE and GITHUB_TOKEN and GITHUB_REPO:
            try:
                loop = asyncio.get_event_loop()
                if loop.is_running():
                    asyncio.create_task(_update_github_leaderboard(rows))
                else:
                    loop.run_until_complete(_update_github_leaderboard(rows))
            except Exception as e:
                print(f"⚠️ Could not schedule GitHub update: {e}")
    except Exception as e:
        print(f"⚠️ Could not export leaderboard to {LEADERBOARD_LOCAL}: {e}")

async def _update_github_leaderboard(rows: List[Dict[str, Any]]) -> None:
    """Update leaderboard.json on GitHub main branch"""
    try:
        import aiohttp
        
        headers = {
            "Authorization": f"Bearer {GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "bar-league-bot",
        }
        
        owner, repo = GITHUB_REPO.split("/", 1)
        api = "https://api.github.com"
        file_path = "public/data/leaderboard.json"
        
        # Create SSL context that allows unverified certificates for testing
        import ssl
        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE
        
        connector = aiohttp.TCPConnector(ssl=ssl_context)
        async with aiohttp.ClientSession(connector=connector) as session:
            # Get current file SHA (needed for updates)
            async with session.get(
                f"{api}/repos/{owner}/{repo}/contents/{file_path}",
                headers=headers,
                timeout=10
            ) as r:
                if r.status == 200:
                    current_file = await r.json()
                    sha = current_file.get("sha")
                elif r.status == 404:
                    sha = None  # File doesn't exist yet
                else:
                    print(f"⚠️ GitHub API error getting file: {r.status}")
                    return
            
            # Prepare content
            content = json.dumps(rows, indent=2, ensure_ascii=False)
            content_b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
            
            # Commit message with timestamp and player count
            timestamp = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
            message = f"Auto-update leaderboard: {len(rows)} players ({timestamp})"
            
            # Prepare request body
            body = {
                "message": message,
                "content": content_b64,
                "branch": GITHUB_BASE_BRANCH
            }
            if sha:
                body["sha"] = sha
            
            # Update file
            async with session.put(
                f"{api}/repos/{owner}/{repo}/contents/{file_path}",
                headers=headers,
                json=body,
                timeout=10
            ) as r:
                if r.status in (200, 201):
                    print(f"✅ Auto-updated GitHub leaderboard: {len(rows)} players")
                else:
                    error_text = await r.text()
                    print(f"⚠️ GitHub update failed ({r.status}): {error_text}")
                    
    except Exception as e:
        print(f"⚠️ GitHub auto-update error: {e}")