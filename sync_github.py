#!/usr/bin/env python3
"""Manual GitHub sync script"""

import asyncio
import sys
import os
sys.path.insert(0, 'src')

# Load environment variables from .env file
def load_env():
    try:
        with open('.env', 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    os.environ[key] = value
    except FileNotFoundError:
        print("❌ .env file not found")

load_env()

# Set SSL certificate for macOS
os.environ['SSL_CERT_FILE'] = '/opt/homebrew/etc/ca-certificates/cert.pem'

async def sync_real_leaderboard():
    """Sync the real leaderboard data to GitHub"""
    try:
        # Import after path setup
        from barcup.storage import _update_github_leaderboard
        import json
        
        print("🔄 Loading current leaderboard data...")
        
        # Load the current local leaderboard
        with open('public/data/leaderboard.json', 'r') as f:
            leaderboard_data = json.load(f)
        
        print(f"📊 Found {len(leaderboard_data)} players in leaderboard")
        print("🔄 Syncing to GitHub...")
        
        # Sync to GitHub
        await _update_github_leaderboard(leaderboard_data)
        print("✅ Real leaderboard synced to GitHub!")
        
    except Exception as e:
        print(f"❌ GitHub sync failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    try:
        asyncio.run(sync_real_leaderboard())
    except KeyboardInterrupt:
        print("\n⏹️  Sync cancelled")
    except Exception as e:
        print(f"❌ Sync error: {e}")