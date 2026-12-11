# Running the game as the admin

## Signing in

There are no user accounts. One shared token is the admin credential, and
anyone who has it can do everything on the admin page.

1. Read the token. On the Cloud Run deployment it is in Secret Manager:

   ```sh
   gcloud secrets versions access latest --secret=hat-tricks-admin-token \
     --project=hat-tricks-cupchinski --account=ja.kopczynski@gmail.com
   ```

   Running locally, it is whatever `HAT_TRICKS_ADMIN_TOKEN` is set to in your
   `.env`. If that variable is unset, the admin page is closed to everyone.

2. Open `/admin/sign-in` and paste the token. The session cookie keeps you
   signed in for 14 days on that browser. "Sign out" is at the bottom of the
   admin page.

To rotate the token, add a new secret version and redeploy (the commands are in
`deploy/cloud-run.md`). Every signed-in session stops working at that point,
because the session stores a hash of the token it was created with.

## What the admin page does

- **Record a steal.** For steals that did not come in through `/report`, or
  that came in wrong. The thief is a free-text name; a new spelling creates a
  new player. Leaving the time blank records "now". If the hat was not on shift
  at that time, the steal is still recorded and you get a warning.
- **Steals.** Every steal, newest first, with its photo, who reported it, and an
  "Off shift" badge if the hat was not stealable at that time according to the
  current schedule. Delete reverses a steal; the rules say off-shift steals are
  punished by reversal, and this is how. Deleting also removes the photo.
- **Mid-selfie claims.** A steal whose thief claimed the victim was taking
  their own selfie shows "Mid-selfie:" and where the claim stands. Pending
  means it is waiting for the victim, provisional means the photo check said
  yes and the two points already count, and confirmed or rejected means it is
  settled. Confirm and Reject set it yourself, whatever it said before,
  including a claim that was refused for being outside the five-minute window.
- **Shift schedule.** Each row is one shift: a start time in Pacific time and
  the hats that can be stolen during it. A shift runs until the next one
  starts; the last one runs until "Last shift ends". A row can have no hats if
  its "No hats this shift" box is ticked; that is a break, nothing can be
  stolen and nothing scores. Scores recalculate from whatever is saved, so
  editing a past shift changes past points. With no schedule saved, only the
  pirate tricorn can be stolen, at any time.

  If the deployment sets `HAT_TRICKS_SCHEDULE`, the editor shows that schedule
  read only and the database copy is ignored.

## What players see

The public page shows only the hats on shift now, when the current shift ends,
and one instant after that (the next shift's end, or when the next shift with
hats starts). The rest of the schedule never reaches the browser, so keeping
it private is a matter of not posting it anywhere else.

## Self-reports

Players report their own steals at `/report` with a photo. Reports are
accepted whether or not the hat was on shift; the badge in the steal log tells
you which ones to look at. A thief can also tick a box to say the victim was
taking a selfie for their own steal at the time. That is worth two points, and
the victim is asked to confirm it on the public page, on the phone they
reported from. A phone can send at most 300 reports in ten minutes
before it is told to wait; the limit is per network address, so a venue's
shared Wi-Fi counts as one phone.
