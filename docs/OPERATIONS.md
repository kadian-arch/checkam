# Running CheckAm

Notes for whoever runs the live site. Everything here is enforced by the code and covered by tests.

## Accounts

- **Citizens** need no account.
- **Analysts** sign in at `/analyst`. They see campaigns, checks and the review desk, and can publish alerts.
- **The administrator** is one account whose email and password come from two secrets on the host:
  `CHECKAM_ADMIN_EMAIL` and `CHECKAM_ADMIN_PASSWORD`. It is created at the first start. It has an extra
  "Administration" tab. The server checks the role on every administrator call, not only in the screen.
- The administrator creates and removes analyst accounts from the Administration tab (password of at least 12
  characters). The administrator account cannot be created or removed from the screen.

One person, one account: an analyst's name goes in the log beside each decision, so a shared password makes the log useless. The optional read-only account is for assessors.

`CHECKAM_ADMIN_PASSWORD` and `CHECKAM_JUDGE_PASSWORD` on the host give these two accounts their first password. A host value is applied once: when the account is new, or when that value changes. A password changed in Administration therefore stays after a restart or a new version. A host value under 12 characters is refused, the old password keeps working, and the reason shows in the log and in Administration.

Accounts are rows in the case store (the SQLite file on the host's disk, or PostgreSQL when `CHECKAM_DATABASE_URL` is set). Only a salted hash of each password is kept, so nobody can read one back.

### Two-step sign-in (administrator)

The administrator signs in with the password and then a 6-digit code from an authenticator app (Google Authenticator,
Microsoft Authenticator, Authy, 1Password). The first sign-in after this was added walks through the set-up: add the key
to the app, type the first code, then save the 8 one-time recovery codes, which are shown only once. A code works once,
and sign-in is limited to 5 tries a minute.

If the phone and the recovery codes are both lost: on the host (Render, Environment) add `CHECKAM_ADMIN_RESET_2FA` with the
value `true`, let it redeploy, sign in with the password and set up a new phone, then delete the variable again. The
variable only clears the set-up; it never lets anyone in without the password. `CHECKAM_ADMIN_2FA=false` turns the second
step off entirely (for local development only).

Use a long passphrase from a password manager, a login email nobody else knows, and never reuse them elsewhere. Sign-in is
limited to 5 tries a minute per address, and a session lasts 12 hours.

## What is kept and for how long

| Record | Default | Then |
|---|---|---|
| Saved check (message with numbers as codes, verdict, kind of scam) | 24 months | Counted into anonymous monthly totals, written to a compressed archive, removed from the database and from the campaign graph |
| Compressed archive (`checks-YYYY-MM.jsonl.gz`) | Up to 6 years after the live period | Deleted |
| Cache of finished answers | 30 days | Deleted |
| Review flags | Until an analyst reads them, then 24 months | Deleted |
| Monthly totals | Kept | They keep the public counter correct |
| Published alerts | Public page shows 90 days | Older alerts leave the page and stay in the signed log |
| Messages people give for the dataset (with their own masked copy of the text) | 3 years | Written to `dataset-contributions-YYYY.jsonl.gz`, then removed; never simply deleted |
| Analysts' decisions on checks (with the masked text) | 3 years | Written to `dataset-decisions-YYYY.jsonl.gz`, then removed |
| Kept copies of signed PDF reports | 3 years | Deleted with their register entry |

The dataset files are kept until the administrator removes them. "Download all labelled messages" in the desk (Contributions), or
`python api/scripts/export_dataset.py out.csv`, gives the decisions and the given messages in the columns `dataset_curate.py` reads.
A person who asks for their check to be deleted takes its contribution and decision with it.

The periods can be changed in the Administration tab (Retention). The cleanup runs by itself every 24 hours and can be
previewed (dry run) or run on demand. The archive is stored beside the database, so on Render it lives on the
persistent disk (`/var/data/archive`) and survives a redeploy.

To read an archive: download it from the Administration tab, then `gzip -dc checks-2026-01.jsonl.gz` gives one JSON
record per line.

## What counts as a check
One message is one check. When a person answers a question, names the sender or adds a detail, the new row continues the earlier one (`superseded_by`) and the database view `cases` leaves the earlier row out. Every figure reads `cases`. Both rows keep their signed answers. On Telegram and WhatsApp a reply to the bot's answer is a follow-up; a message sent on its own is a new check unless it plainly answers a question asked in the last 15 minutes.

## Taking things down

- **An alert**: "Take down" hides it from the public page and keeps its signed record, so the chain of signatures still
  verifies. "Restore" brings it back. The public alerts list is cached for up to a minute.
- **One check**: "Delete one check" removes it from the database, its signed answer, review flags, any contribution or analyst decision on it and the campaign graph.
- Every administrator action is written to the log at the bottom of the tab.

## French alert titles

A French title sits beside the signed record, not inside it, so old signed alerts are untouched. When an analyst leaves
the French title empty it is translated at publish time, and every day any alert without one gets a translation.

## Analyst memory

An analyst's confirm or correct is kept for good and decides the next check of the same message; a similar but different
message gets it only as a reason. A "genuine" decision never overrules a message that asks for a PIN, a code or a transfer
to a person. Published alerts are kept the same way. Once a day, and on "Tidy memory now", the memory engine merges
near-identical notes CheckAm made by itself (same verdict only) and lets unused ones fade; analyst decisions and alerts are
never touched.

## Telegram bot profile

The bot's name, descriptions and command menu live in `api/checkam/telegram.py` with a version, `PROFILE_VERSION`, in
Semantic Versioning: MAJOR when a command is removed or renamed, MINOR when one is added, PATCH for wording. After a
change is deployed, raise the version and run `python api/scripts/telegram_profile.py --dry-run`, then without
`--dry-run`. The version shows at the end of the bot's description and in /about.

## Campaign graph

`POST /forget` on the campaign engine (port 8790, local to the service) removes old citizen-check observations, the links
from them and entities nothing refers to any more. The open dataset is never touched.

A check the team marks as its own trial leaves the campaign graph at once, and **Count again** puts it back as it was made.
Once a day, and at every start, the service also removes from the graph every check still marked as a trial, so a trial
marked while the graph was down cannot keep feeding a campaign.

## Weekly reports and email

Every Monday (Cameroon time) the service makes a signed report for each partner organisation, one in English and one in
French, for the week that ended the day before. An organisation is any authority or operator account with an organisation
name; an operator's report holds only its own records. A report belongs to the organisation and to the account that stands
for it, so renaming an organisation does not start a second report for the same week. An organisation opened during a week
gets its first report the next Monday. If the service was down on Monday, the report is made when it comes back, never twice.

People of that organisation who turned on email and typed the confirmation code receive a notice in the language they chose.
It greets them by the first name on their account, gives the week, the number of messages checked (with the week before),
the number flagged and the most common scheme, and its button opens **Reports** directly (`/analyst?open=reports`). It never
quotes a message. Mail goes out through the SMTP settings (`CHECKAM_SMTP_HOST`, `CHECKAM_SMTP_PORT`, `CHECKAM_SMTP_USER`,
`CHECKAM_SMTP_PASSWORD`, `CHECKAM_MAIL_FROM`), one message per person so nobody sees the other addresses.

The round picture next to the sender in Gmail is the profile photo of the sending Google account, not something the email
carries. To show the CheckAm shield there, sign in to the sending account, open `myaccount.google.com`, then **Personal info**,
**Profile picture**, and upload the square CheckAm icon (`web/public/icon-maskable-512.png`, which survives the round crop).
When mail moves to an address on `checkam.me`, the same picture in Gmail needs BIMI: DMARC at `p=quarantine` or `p=reject`
and a mark certificate, which is paid.

## Backups and long-term data

The masked checks are the project's long-term asset: they are kept live for 24 months, then in a compressed archive for up to 6 years (both periods can be changed by the administrator; a longer archive needs legal review and a clear notice first).

The service makes one backup a day by itself (`api/checkam/backup.py`): the database, the archive, the campaign graph, the analyst memory and the signing key, in one file. The file is encrypted with AES-256-GCM, with a key made from `CHECKAM_SECRET`. Right after writing, it is opened again and SQLite checks the database inside. A copy that fails is thrown away and the administrator gets a notification. The newest 14 are kept in the `backups` folder beside the database.

| To do | How |
|---|---|
| See the copies, make one now, download one | Analyst desk, Administration, Backups |
| Keep one outside the server | Download one each week, or set the `CHECKAM_OBS_*` settings so every copy also goes to cloud storage. A copy on the server's own disk is lost with that disk |
| Make one by hand | `python api/scripts/backup_data.py` |
| Open one | `python api/scripts/backup_data.py --open FILE.backup EMPTY_FOLDER`, with `CHECKAM_SECRET` set to the value it was made with |
| Put the data back | Stop the service, open the copy into an empty folder, put `checkam.db` where `CHECKAM_DB` points and the other files in the data folder, start the service, then compare the number of checks in Administration with the number the script printed |
| Keep the key | `CHECKAM_SECRET` must be set on the host and saved in a password manager. Without it no copy can be opened, and changing it makes the earlier copies unreadable |

With PostgreSQL, use the cloud database's own automatic backups (for example RDS); the daily copy then holds the files around it.

## The team's own tests

Tests must not be counted as public use. There are three ways to switch test mode on:

| Where | On | Off |
|---|---|---|
| Website, once on each phone or computer | open `https://checkam.me/?test=on` | open `https://checkam.me/?test=off` |
| WhatsApp, for 24 hours | send `test on` | send `test off` |
| Telegram, for 24 hours | send `/test on` | send `/test off` |

A check in test mode is answered as usual and left out of the public figures, the campaigns, the reputation of numbers and the review queue. Checks made before, or by someone who forgot, are marked with `python api/scripts/mark_tests.py`: with nothing after it, it lists the last 40 checks with their ids; `--between FROM TO` shows a period (UTC); adding `--mark` leaves them out; `--unmark ID` counts one again. Nothing is deleted.

In the workspace, the administrator can do the same from **Citizen checks**: **Team trial** leaves a check out of every figure and **Count again** undoes it; **Show older checks** pages back through all of them. Each use is written to the admin log.

All of this belongs to the development phase. At launch set `CHECKAM_PILOT=0` on the host: test mode can no longer be switched on, the **Team trial** button and its endpoint disappear, and every check counts.

## Official sites

To find out whose link it is, the service looks at the organisation's own website. When that site is slow, down or refuses programs, it falls back on `api/checkam/data/official_links.json`, the links read earlier with their date. Refresh it every few months from a computer: `python api/scripts/read_official_sites.py`. A site whose certificate has expired is not trusted until it is renewed.

Shared cache and database: set `CHECKAM_REDIS_URL` (for example `redis://:password@host:6379/0`) to share repeat answers and request limits across instances, and `CHECKAM_DATABASE_URL` (for example `postgresql://user:password@host:5432/checkam`) to keep the case store in PostgreSQL. Both are optional. On Render, add them under Environment for the service and redeploy.

## WhatsApp channel

CheckAm answers on WhatsApp through Meta's WhatsApp Cloud API: a person forwards a message or sends a screenshot and gets the same verdict as in the app and on Telegram, in English or French, in a short format with the reasons, what to do, the signed link and buttons. The number is +237 640 95 12 02, live since 13 December 2026. The channel is off until all three settings below exist. `GET /health/channels` shows `"whatsapp": "on"` or `"off"` (and Telegram the same way).

| Setting (Render, Environment) | What it is |
|---|---|
| `WHATSAPP_VERIFY_TOKEN` | Any long random text you choose. You type the same text in Meta when you register the webhook |
| `WHATSAPP_APP_SECRET` | The app secret of the Meta app (App settings, Basic). Every delivery is checked with it: `X-Hub-Signature-256` is the HMAC-SHA256 of the body, and a delivery that does not match is refused with 403 |
| `WHATSAPP_TOKEN` | A permanent access token of a system user that has the WhatsApp Business account. It sends replies and downloads screenshots |
| `WHATSAPP_GRAPH_VERSION` | Optional, default `v25.0` (supported until July 2028). Meta removes each Graph API version about two years after release; raise this before the one in use expires |

The reply goes to the phone number id that received the message, taken from the delivery itself, so no phone number id setting is needed.

Meta setup (done once by the owner):
1. In the Meta app, add the WhatsApp product, and create or pick the business number.
2. WhatsApp, Configuration, Webhook: callback URL `https://checkam.me/whatsapp/webhook`, verify token the same text as `WHATSAPP_VERIFY_TOKEN`. Meta calls `GET /whatsapp/webhook` with `hub.challenge`; the service answers it only for the right token.
3. Subscribe the webhook to the `messages` field.
4. Set the three settings on Render and redeploy. Open `/health/channels` to see `on`.
5. Add the business number in the Meta app (WhatsApp, Step 2. Production setup, Register your WhatsApp phone number) and verify it by SMS. Verifying is not registering: run `python api/scripts/whatsapp_number.py` in the Render shell. It lists the numbers the token can see, then with `--register` it connects the chosen one, links the account to the webhook and fills the business profile.

If it lists no account, that is normal for a system user: copy the ID from Business settings, Messaging accounts, and add `--account ID`. A number Meta already shows as Connected needs `--link` instead of `--register`. `--link` can be run again at any time: it also puts up the logo, the profile text and the suggestions shown in a new chat, so run it after changing `PROFILE` or `SUGGESTIONS` in the script.

Meta shows the number at the top of a chat, not the name, until it has verified the business (Business settings, Security centre). A name saved in someone's contacts always wins. The profile has one description for everybody, so it is in English; the chat itself answers each person in one language: the one they picked with the button, else the one they write in.

Meta limits the free replies a number can send each month, so one check is one message: the questions are part of the answer, and "typing" replaces a "checking" message. A voice note takes two, because the words that were heard are shown first.

People who use a WhatsApp username may arrive without a number. Meta then gives an id made for this business, which the service uses to reply and to count requests, hashed like a number.

How it treats people, the same rules as Telegram: the sender's number is used to send the reply and, as a one-way code, to count requests and remember the language for at most 90 days, in memory or in the shared cache (8 checks a minute and 60 an hour for each person; chat is limited separately). It is never written to the database, a log or a trace. A message id is answered once, so Meta's repeat deliveries do nothing. Status callbacks (sent, delivered, read) and reactions are ignored. Voice notes are heard and checked; other files get a short explanation. A reply to one of CheckAm's questions goes back to the same case. Screenshots are read and never stored.

## Merchant and fintech risk API

A shop, a wallet or a bank asks CheckAm whether what a customer showed them is risky, and gets one word, the reasons and a signature.

Keys. Only an administrator issues and revokes keys, with the existing admin session (Authorization: Bearer token). Keys belong to the `api_client` role in `access.py`, which holds one permission (`risk_api`) and cannot sign in or read anything else.

| Call | What it does |
|---|---|
| `POST /admin/api-clients` with `{"name": "Boutique Mboa", "per_minute": 60}` | Creates a key. The answer holds `id`, `name`, `per_minute` and `key` (starts with `ck_`). The key is shown this once; only its hash is kept |
| `GET /admin/api-clients` | Lists the clients: id, name, first 7 characters of the key, created, created by, revoked at, number of calls, last used |
| `POST /admin/api-clients/{id}/revoke` | Stops the key at once |

Request: `POST /api/v1/risk`, header `X-Api-Key: ck_...`, JSON body, at least one of `message`, `number` and `link`:

```json
{"message": "Congratulations you won 500000 FCFA, send 5000 to 677000123", "number": "677000123", "link": "mtn-win.xyz", "amount_fcfa": 5000, "channel": "sms"}
```

`message` up to 4000 characters, `number` and `link` as the customer wrote them, `amount_fcfa` a whole number from 0 to 50 000 000, `channel` one lowercase word (sms, whatsapp, call, web, ussd, email, other).

Response (200):

```json
{"risk": "high", "verdict": "scam", "reasons": ["It makes a claim you cannot see behind, the kind scams are built on. ..."],
 "evidence_ids": ["message:claim"], "signed": true, "issued_at": "2026-12-04T17:02:11+00:00",
 "algorithm": "Ed25519 over SHA-256 of canonical JSON of risk, verdict, reasons, evidence_ids, issued_at",
 "hash": "<sha256 hex>", "signature": "<base64>", "public_key": "<base64>"}
```

`risk` is `low`, `medium`, `high` or `unknown`. `verdict` is the app's own word (looks_genuine, suspicious, scam, cant_tell). The mapping: scam is high, suspicious is medium, looks_genuine is low, cant_tell (not enough to decide, or nothing to check) is unknown. `high` is only given when the verdict is scam with strong evidence, and the pipeline gives that verdict only for hard evidence (what a message does or what CheckAm's records show, never how it looks). A message that only looks like a scam is `medium`. `evidence_ids` are `table:id` references to the records behind the reasons (reported numbers, campaigns, message facts).

Verifying the signature: take the five fields `risk`, `verdict`, `reasons`, `evidence_ids`, `issued_at`; write them as JSON with keys sorted, no spaces after `:` or `,` and non-ASCII characters left as they are; the SHA-256 of that text in hex must equal `hash`; the Ed25519 `signature` (base64) must verify over those hex characters with `public_key` (the same key as the alerts and receipts, also at `GET /alerts`). Keep the signed answer with the order: it proves what CheckAm said and when.

Errors: 401 missing, unknown or revoked key; 400 none of message, number or link; 422 a field out of range; 429 over the key's allowance (the `Retry-After` header says how many seconds). Each key has its own allowance: `per_minute` calls a minute and 100 times that a day.

Privacy: the check runs without saving. No message, number, link or amount is written to the database, so a customer's number never enters CheckAm's history by being asked about. Only the key's call count and last use are kept. The merchant should send only what it needs: the customer's own phone number is not needed.
