# Connect your Google Calendar

This takes about 10 minutes, once per Google account. You create your own Google Cloud OAuth
client, so your calendar data never passes through anyone else's app, and nothing secret is
shared between people who use this project.

**The short version** (after steps 1-3 below):

```bash
uv run wbcal init        # asks a few questions, signs you in, creates the calendar, checks it all
```

`wbcal init` is safe to run again at any time; it keeps what is already done. The rest of this
page explains each step and the commands it runs, for when you want to do them by hand.

## 1. Create a Google Cloud project and enable the API

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project
   (any name, e.g. `whiteboard-calendar`).
2. In **APIs & Services > Library**, search for **Google Calendar API** and click **Enable**.

## 2. Configure the consent screen (Google Auth platform)

1. Go to **Google Auth platform > Branding**. Enter an app name and your support email.
2. **Audience:**
   - If you use Google Workspace and only you (or your org) will use it, choose **Internal**.
     Tokens don't expire and there's no warning screen.
   - With a personal Gmail account you must choose **External**. Then read the note below.
3. Accept the user data policy and create. You can skip adding scopes here; the app requests
   them at sign-in.

> **External apps in "Testing" status:** you must add your own Google account under
> **Audience > Test users**, and Google expires the authorization **7 days** after you consent,
> after which you'd have to run `wbcal auth google` again. For a long-running Pi, click
> **Publish app** to move it to **In production**. You'll see a "Google hasn't verified this app"
> warning when you sign in (click *Advanced > Go to ... (unsafe)*). That's expected for a
> personal app you created yourself; verification is only needed if you distribute the OAuth
> client to other people, which this project never does.

## 3. Create a Desktop OAuth client

1. **Google Auth platform > Clients > Create client**, type **Desktop app** (not "Web
   application"; `wbcal doctor` tells you if you picked the wrong one).
2. Download the JSON and save it as `secrets/credentials.json` in the repo (that folder is
   git-ignored). Another path works too: set `WBCAL_GOOGLE_CLIENT_SECRETS` in `.env`.

## 4. Sign in

```bash
uv run wbcal auth google
```

A browser opens; sign in and allow access. The refresh token is saved to `secrets/token.json`
(readable by you only). Keep it private: it is what lets the app write to your calendar.

**Which permission does it ask for?** By default only `calendar.app.created`: "create secondary
calendars, and see, change, and delete events on them". The app can't see or change any
calendar it didn't create, and can't even list your other calendars. If you'd rather write into
an existing calendar you own, see [option B](#b-an-existing-calendar-you-own) below.

### Signing in on a headless Raspberry Pi

The sign-in needs a browser that can reach the machine running `wbcal`. Pick one:

- **Sign in on your laptop, copy the token (easiest).** Run `wbcal auth google` in a checkout
  on the laptop (same `secrets/credentials.json`), then
  `scp secrets/token.json pi@<pi-host>:~/llm-real2sim-calendar/secrets/`.
- **SSH port forward.** `ssh -L 8765:localhost:8765 pi@<pi-host>`, then on the Pi run
  `uv run wbcal auth google --no-browser --port 8765` and open the printed link in your
  laptop's browser.

## 5. Choose the target calendar

Events always go to one calendar, the one whose ID is in `WBCAL_CALENDAR_ID` in `.env`. The
commands below set it for you. Whichever calendar you pick, the app only ever changes events
it created itself (they carry a hidden `wbcal` tag), so events you add by hand are never
touched.

### A. A new calendar (recommended)

Works with the default, narrowest permission.

```bash
uv run wbcal calendars create "Whiteboard"   # any name
```

This creates the calendar in your account (in `WBCAL_TIMEZONE`) and saves its ID in `.env`. It
appears in Google Calendar like any other calendar: you can colour it, hide it, or share it
with family. Running `create` again refuses to make a second calendar while the configured one
still works; add `--force` if you really want another.

To use the same calendar on a second machine (say, a laptop for testing and the Pi), copy the
`WBCAL_CALENDAR_ID=...` line and `secrets/token.json` over, or run
`uv run wbcal calendars use <calendar-id>` there after signing in.

### B. An existing calendar you own

Needs the broader `owned` scope mode (`calendar.events.owned`, plus
`calendar.calendarlist.readonly` so the app can find the calendar by name).

```bash
# in .env: WBCAL_GOOGLE_SCOPE_MODE=owned, then sign in again
uv run wbcal auth google --force
uv run wbcal calendars list                  # names, IDs and your role on each
uv run wbcal calendars use "Family"          # saves that calendar's ID in .env
```

`use` refuses calendars you don't own (shared with you, subscribed), because Google won't let
the app write there. Using your main calendar (`wbcal calendars use primary`) works, but a
dedicated calendar is easier to hide, share or delete.

### C. Paste an ID yourself

Google Calendar > Settings > the calendar > *Integrate calendar* > **Calendar ID**, then in
`.env`:

```bash
WBCAL_CALENDAR_ID=abc123@group.calendar.google.com
```

With the default scope this only works for a calendar the app created.

### Switching calendars

Run `calendars create` / `calendars use` again (or edit `WBCAL_CALENDAR_ID`) and restart
`wbcal run`. Events already written to the old calendar stay there; the app keeps its memory of
what it wrote per calendar, so the new calendar gets the whole board on the next reading.

## 6. Check it end to end

```bash
uv run wbcal doctor --online   # signs in, opens the calendar, lists the next 7 days
uv run wbcal run --once tests/data/real/sample_board_2026-11.jpg --dry-run
```

The second command reads a photo with Claude (about $0.01) and prints the events it would
create, without writing anything. Drop `--dry-run` to write them, or run `wbcal run --dry-run`
to watch the camera without writing.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `access_denied` / "app is being tested" | Add your account under **Audience > Test users**, or publish the app |
| `invalid_grant` / "refused to renew the sign-in" after a week | Testing-mode expiry. Publish the app, then `wbcal auth google --force` |
| "is a 'Web application' client" | Create a **Desktop app** client (step 3) and replace `secrets/credentials.json` |
| "no permission to write" / `insufficientPermissions` | The default scope only covers calendars the app created. Use `wbcal calendars create`, or switch to `owned` (option B) |
| "the saved Google sign-in lacks ..." | You changed `WBCAL_GOOGLE_SCOPE_MODE`. Run `wbcal auth google --force` |
| "Google Calendar can't find calendar" (404) | `WBCAL_CALENDAR_ID` is wrong or the calendar was deleted. Run `wbcal calendars create` |
| "Google Calendar API is not enabled" | Step 1.2 |
| Times are off by hours | Set `WBCAL_TIMEZONE` to an IANA name like `America/Phoenix`. `wbcal doctor --online` warns if the calendar's own timezone differs |
| A `[!] Whiteboard sync is down` event appeared | The app couldn't read the board or write for a while; the event's description says why, and `wbcal status` has details. It disappears once things work again |

## Revoking access

Visit <https://myaccount.google.com/permissions>, find your app, and remove access. Delete
`secrets/token.json`. The calendar the app created stays in your account until you delete it in
Google Calendar.
