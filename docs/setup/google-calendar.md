# Connect your Google Calendar

This takes about 10 minutes, once. You create your own Google Cloud OAuth client, so your
calendar data never passes through anyone else's app.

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

1. **Google Auth platform > Clients > Create client**, type **Desktop app**.
2. Download the JSON and save it as `secrets/credentials.json` in the repo (that folder is
   git-ignored).

## 4. Authorize

```bash
uv run wbcal auth google
```

A browser opens; sign in and allow access. A refresh token is saved to `secrets/token.json`.

**Which permission does it ask for?** By default only
`calendar.app.created`: "create secondary calendars, and see, change, and delete events on
them". The app can't see or change any calendar it didn't create. If you'd rather write into an
existing calendar you own, set `WBCAL_GOOGLE_SCOPE_MODE=owned` (requests
`calendar.events.owned`), delete `secrets/token.json`, and authorize again.

### Authorizing a headless Raspberry Pi

The OAuth flow needs a browser on the same machine. Pick one:

- **Authorize on your laptop, copy the token (easiest).** Run `wbcal auth google` on the laptop,
  then `scp secrets/token.json pi@<pi-host>:~/llm-real2sim-calandar/secrets/`.
- **SSH port forward.** `ssh -L 8765:localhost:8765 pi@<pi-host>`, then on the Pi run
  `wbcal auth google --no-browser --port 8765` and open the printed URL in your laptop browser.

## 5. Create the Whiteboard calendar

```bash
uv run wbcal calendars create "Whiteboard"   # writes WBCAL_CALENDAR_ID to .env
uv run wbcal doctor                          # checks everything end to end
```

The calendar shows up in Google Calendar like any other; you can share it with family.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `access_denied` / "app is being tested" | Add your account under **Audience > Test users**, or publish the app |
| `invalid_grant` after a week | Testing-mode expiry. Publish the app, then `wbcal auth google` again |
| `insufficientPermissions` writing to a calendar | Default scope only covers calendars the app created. Use `wbcal calendars create` or switch scope mode to `owned` |
| Times are off by hours | Set `WBCAL_TIMEZONE` to an IANA name like `America/Phoenix` |

## Revoking access

Visit <https://myaccount.google.com/permissions>, find your app, and remove access. Delete
`secrets/token.json`.
