import discord
from discord import app_commands
from dotenv import load_dotenv

# Load environment variables before importing config
load_dotenv()

from .config import DISCORD_TOKEN, sync_guild_object_or_none
from .commands import submit
from .commands import leaderboard_new

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)

@client.event
async def on_ready():
    # register commands globally for faster propagation
    print("Registering BAR Duel Circuit commands globally...")

    try:
        # Register only essential BAR Duel Circuit commands
        submit.register(tree, client, None)
        leaderboard_new.register_new(tree, client, None)
        
        # Sync globally
        synced = await tree.sync()
        print(f"Synced {len(synced)} BAR Duel Circuit command(s) globally")
        print("Available commands: /submit, /leaderboard2")
        
    except Exception as e:
        print(f"Failed to sync commands: {e}")

    user = client.user
    if user:
        print(f"BAR Duel Circuit bot logged in as {user} (ID: {user.id})")
        # Optionally try to change the bot's activity status
        try:
            activity = discord.Activity(type=discord.ActivityType.watching, name="BAR Duel Matches")
            await client.change_presence(activity=activity)
            print("Set bot activity to 'Watching BAR Duel Matches'")
        except Exception as e:
            print(f"Could not set bot activity: {e}")

@tree.error
async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    print(f"Command error: {error}")
    if not interaction.response.is_done():
        await interaction.response.send_message(f"❌ Error: {error}", ephemeral=True)
    else:
        await interaction.followup.send(f"❌ Error: {error}", ephemeral=True)

def run():
    if not DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN environment variable is required.")
    client.run(DISCORD_TOKEN)

if __name__ == "__main__":
    run()