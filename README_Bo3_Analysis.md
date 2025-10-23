# Bo3 Replay Analysis Results

## Summary
Successfully analyzed 20,000 out of 242,151 replay files and found **48 Bo3 candidates** from **3,804 valid 1v1 replays**.

## Script Performance
- **Processing Rate**: ~19% of files are 1v1 matches (3,804 out of 20,000)
- **Bo3 Detection Rate**: ~1.3% of 1v1 matches form Bo3 series (48 out of 3,804)
- **Success Rate**: Found quality testing data from a manageable sample size

## Top Player Pairs with Multiple Games
1. **[HypE]CommanderBrad vs [HypE]RupeDogg**: 17 games
2. **McDontCare vs RetroChannel214**: 13 games  
3. **MaliceStriker vs bot_slayer**: 12 games
4. **eazyr vs hehateme**: 7 games
5. **Kiss_my_dog vs Shadeathsky**: 7 games

## Best Bo3 Matches for Testing

### Competitive Matches (2-1 results)
- **Brogle vs pickled_meepers** (2-1, 202min total)
- **Emibus vs dsouIA** (2-1, 162min total)  
- **Legend1122 vs runforeal** (2-1, 146min total, 12.2h span) ⭐ *Closest in time*

### Sweep Matches (3-0, 2-0 results)
- **McDontCare vs RetroChannel214** (3-0, 225min total)
- **DragonK1ng vs Nikolaj1712** (2-0, 177min total)

## Files Generated
- **`bo3_samples.csv`**: Complete dataset with 15 exported Bo3 matches
- **`test_urls.txt`**: Quick reference with ready-to-use URLs for Discord testing
- **`find_bo3_samples.py`**: Reusable script for finding more matches

## Usage Instructions
1. Copy URLs from `test_urls.txt` 
2. Test in Discord with `/submit <URL>`
3. Vary skill levels and win/loss patterns to test leaderboard logic
4. Script can be re-run with larger sample sizes if more matches needed

## Technical Notes
- Time spans range from 12.2 hours to 118.5 hours between first and last game
- All matches use `https://api.bar-rts.com/replays/{id}` format
- Map names show as "Unknown" (metadata extraction could be improved)
- Winner detection works correctly for competitive analysis