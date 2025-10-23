#!/usr/bin/env python3
"""Test script for GitHub auto-update functionality"""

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

# Test data
test_leaderboard = [
    {
        "player": "TestPlayer1",
        "score": 450.0,
        "wins": 3,
        "losses": 1,
        "tier": "Diamond",
        "sos": 0.75
    },
    {
        "player": "TestPlayer2", 
        "score": 380.0,
        "wins": 2,
        "losses": 2,
        "tier": "Gold",
        "sos": 0.65
    }
]

async def test_github_update():
    """Test the GitHub update functionality"""
    try:
        # Import after path setup
        from barcup.storage import _update_github_leaderboard
        
        print("🧪 Testing GitHub auto-update...")
        print(f"📊 Test data: {len(test_leaderboard)} players")
        
        await _update_github_leaderboard(test_leaderboard)
        print("✅ GitHub update test completed!")
        
    except Exception as e:
        print(f"❌ GitHub update test failed: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    # Check environment
    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    github_repo = os.getenv("GITHUB_REPO", "").strip()
    
    if not github_token or not github_repo:
        print("❌ Missing GITHUB_TOKEN or GITHUB_REPO environment variables")
        print("Make sure your .env file is properly configured")
        sys.exit(1)
    
    print(f"🔧 GitHub repo: {github_repo}")
    print(f"🔐 Token configured: {'Yes' if github_token else 'No'}")
    
    try:
        asyncio.run(test_github_update())
    except KeyboardInterrupt:
        print("\n⏹️  Test cancelled")
    except Exception as e:
        print(f"❌ Test error: {e}")