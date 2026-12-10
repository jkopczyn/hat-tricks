# Backlog

Notes from the first deployment of the game, recorded 2026-11-08 for later fixes.

## Rule and process problems found in the first deployment

- The two-hat maximum was a bad idea. The GM wanted to add more hats toward the end of the game.
- Not permitting "null shifts" (shifts where no hat can be stolen and nothing scores) was a bad idea. Null shifts should be allowed.
- Relying on volunteers to register steals was a bad idea. Steals need a registration method that does not depend on volunteers.
- There needs to be a tool for generating shift patterns that are random but mostly balanced.

## Features to add

- Support adding hats to the cycle mid-game, with a score boost for anyone who adds one.
- Selfies to register steals. If possible, a bonus for stealing a hat mid-selfie (while the victim is taking the selfie for their own steal).
- Ransom rules: surrender a hat to the GM and get something else in return. These were described but never implemented; they need to be.

## Display and scoring tweaks (added 2026-11-09)

- Below the rules, show the players who hold the high score for each inactive hat.
- Alongside the active-hat leaderboards, show which players have held a hat the longest (longest holding streaks).
- Grant a point bonus for breaking one of those long holding streaks. The size of the bonus is undetermined.

## Admin tools (added 2026-12-10)

- Merge two player names in the admin, for misspelled self-reports. Wanted, not needed before launch.
