# Connected services

Connect accounts in **Workspace → Services** (Ctrl+Shift+W). Each service is **Off**, **Read only** or
**Read and change**. Nothing is connected until you do it, and every change asks on screen first.

The connectors have been tested against stand-ins and checked against the published API
descriptions, **not against live accounts**. Treat your first sign-in to each as a trial.

## What each one can do

| Service | Reads | Changes (each asks first) |
|---|---|---|
| Gmail | search, read | draft, send, reply |
| Google Calendar | list, free time | create, update, delete an event |
| Google Drive | search, read | create folder, move, rename, move to trash |
| Outlook Mail | search, read | draft, send, reply |
| Microsoft Calendar | list, free time | create, update, delete an event |
| GitHub | repositories, issues, pull requests, commits, read one | open an issue, comment |
| Slack | channels, history, search | post a message |
| Notion | search, read | create a page, append to a page |

Summaries and suggested replies are written by your AI provider from what was read.
Web search and research need no account.

## Google (Gmail, Calendar, Drive)

1. At <https://console.cloud.google.com> make a project.
2. Under **APIs & Services → Library** enable the Gmail API, Google Calendar API and Google Drive API
   (only the ones you want).
3. Set up the **OAuth consent screen** and add your own address as a test user.
4. Under **Credentials** make an **OAuth client ID** of type **Desktop app**.
5. In Services choose **Google**, set the access for each, enter the client ID and client secret,
   and press **Sign in with browser**.

| Service | Read only asks for | Read and change also asks for |
|---|---|---|
| Gmail | `gmail.readonly` | `gmail.compose` |
| Calendar | `calendar.events.readonly` | `calendar.events` |
| Drive | `drive.readonly` | `drive` |

Google warns that your own app is unverified; that is expected for a client only you use. While the
consent screen is in testing, Google ends the sign-in after 7 days and you connect again.

## Microsoft (Outlook Mail and Calendar)

1. In [Microsoft Entra ID](https://entra.microsoft.com) register an application.
2. Under **Authentication** add the platform **Mobile and desktop applications** with the redirect
   `http://localhost`. For **Sign in with a code**, also allow public client flows.
3. Enter the **Application (client) ID** in Services. There is no client secret.

Delegated permissions: `User.Read` and `offline_access`, plus `Mail.Read` and `Calendars.Read`;
changing adds `Mail.ReadWrite`, `Mail.Send` and `Calendars.ReadWrite`. A work account may need an
administrator to approve them.

## GitHub

**Token (recommended).** Under GitHub → Settings → Developer settings make a **fine-grained personal
access token** for only the repositories you want, with Metadata, Contents, Issues and Pull requests
read access (Issues and Pull requests write access to open issues and comment). Paste it and press
**Connect with token**.

**Code.** Make an OAuth app with the device flow enabled, enter its client ID and press **Sign in
with a code**. GitHub's OAuth has no read-only repository permission, so this grants `repo` even for
Read only; only the app holds it to reading. The token is better.

## Slack

1. At <https://api.slack.com/apps> make an app for your workspace.
2. Under **OAuth & Permissions** add these **User Token Scopes**: `channels:read`, `groups:read`,
   `channels:history`, `groups:history`, `search:read`, `users:read`, and `chat:write` to post.
3. Install it to the workspace and paste the **User OAuth Token** (starts `xoxp-`).

Direct messages are not read. A workspace may need an administrator to approve the app.

## Notion

1. At <https://www.notion.so/my-integrations> make an internal integration.
2. On each page or database it may use, open **⋯ → Connections** and add it.
3. Paste the **Internal Integration Secret**.

## Disconnecting

**Disconnect** deletes the stored sign-in. Google is also told to revoke it. For the others, remove
the token or the app's access on their website too.

## Configuration

There is nothing to put in environment variables or in a file: client IDs and tokens are entered in
the app. Do not put them in the repository.

| What | Where |
|---|---|
| Sign-ins (encrypted) | `%LOCALAPPDATA%\AssistantWorker\connections.json` |
| Service log | `%LOCALAPPDATA%\AssistantWorker\service_log.json` |
| Unfinished runs (encrypted) | `%LOCALAPPDATA%\AssistantWorker\unfinished_runs.json` |
| Watch accounts for important mail and meetings | Workspace → Settings, off by default |

## Troubleshooting

| What you see | What to do |
|---|---|
| "… is not connected" | Connect it in Services |
| "connected for reading only" | Choose Read and change, press Save access; if asked, connect again |
| "The sign-in has ended" or "needs attention" | Connect again |
| "Not all permissions were given" | Sign in again and allow them, or choose less |
| Browser sign-in times out | It waits 3 minutes; try again, and let the browser reach `127.0.0.1` / `localhost` |
| 403 from Google | Enable that API in the project; add yourself as a test user |
| 404 from GitHub | The token does not include that repository |
| Slack `missing_scope` or `not_in_channel` | Add the user scope and reinstall; join the channel |
| Notion finds nothing | Add the integration to the page under Connections |
| "may or may not have happened" | A change timed out. Look in the service before asking again |

## Adding a service

Add a file to `core/integrations/services/` that defines `SERVICES`: an `Account` (sign-in methods
and the only hosts its token may go to) and capabilities marked read or write. A write needs a
`prepare` that returns the lines to show and the exact values to send. It is found at start. See
`notion.py` for a short example. A new account also needs a stand-in in `tests/`.
