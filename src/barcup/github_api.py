import base64, re, time, urllib.parse, aiohttp
from typing import Dict, List
from .config import os

async def create_submission_pr(session: aiohttp.ClientSession, series_payload: dict, ids: List[str]) -> str:
    GH_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
    REPO = os.getenv("GITHUB_REPO", "").strip()
    BASE = os.getenv("GITHUB_BASE_BRANCH", "main").strip()
    if not GH_TOKEN or not REPO:
        raise RuntimeError("Missing GITHUB_TOKEN or GITHUB_REPO env vars")

    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bar-cup-bot",
    }
    owner, name = REPO.split("/", 1)
    api = "https://api.github.com"

    # base ref
    async with session.get(f"{api}/repos/{owner}/{name}/git/ref/heads/{BASE}", headers=headers, timeout=12) as r:
        if r.status != 200:
            raise RuntimeError(f"GitHub: cannot read base branch {BASE} (HTTP {r.status})")
        ref_data = await r.json()
    base_sha = ref_data["object"]["sha"]

    # new branch
    ts = int(time.time())
    pA, pB = series_payload["players"]
    safe_pA = re.sub(r"[^A-Za-z0-9_\-]+", "-", pA)[:24] or "pA"
    safe_pB = re.sub(r"[^A-Za-z0-9_\-]+", "-", pB)[:24] or "pB"
    branch_name = f"submissions/bo3-{ts}-{safe_pA}-vs-{safe_pB}"

    payload_ref = {"ref": f"refs/heads/{branch_name}", "sha": base_sha}
    async with session.post(f"{api}/repos/{owner}/{name}/git/refs", headers=headers, json=payload_ref, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot create branch ({r.status}): {text}")

    # commit contents
    ids_part = "-".join(ids)
    path = f"submissions/bo3/{ts}_{safe_pA}_vs_{safe_pB}_{ids_part}.json"
    content_b64 = base64.b64encode(
        bytes(series_payload if isinstance(series_payload, str) else
              __import__("json").dumps(series_payload, indent=2, ensure_ascii=False), "utf-8")
    ).decode("ascii")

    put_body = {"message": f"Add Bo3: {pA} vs {pB} ({ids_part})", "content": content_b64, "branch": branch_name}
    enc_path = "/".join(urllib.parse.quote(p) for p in path.split("/"))
    async with session.put(f"{api}/repos/{owner}/{name}/contents/{enc_path}", headers=headers, json=put_body, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot add file ({r.status}): {text}")

    # open PR
    pr_body = {
        "title": f"Bo3: {pA} vs {pB} – {ids_part}",
        "head": branch_name,
        "base": BASE,
        "body": "Automated submission from Discord bot.\n\nThis PR adds a normalized Bo3 JSON record.",
    }
    async with session.post(f"{api}/repos/{owner}/{name}/pulls", headers=headers, json=pr_body, timeout=12) as r:
        if r.status not in (200, 201):
            text = await r.text()
            raise RuntimeError(f"GitHub: cannot open PR ({r.status}): {text}")
        pr_data = await r.json()
    return pr_data.get("html_url", "<no url>")