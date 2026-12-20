# How CheckAm runs

The rules the live service follows. Each one is enforced by the code and covered by tests. Host settings, set-up steps and
recovery procedures are kept in the team's private run-book, not here.

## Accounts

- **Citizens** need no account.
- **Analysts, operators and authorities** sign in at `/analyst`. What each account may see and do is set by its role, and the
  server checks it on every request, not only on the screen. An operator account sees only its own network.
- **The administrator** is a single account created on the host. It cannot be created, removed or reset from the screen.
- One person, one account: each decision is logged under the name of the person who made it, so a shared password would
  make the log useless.

Passwords are kept only as salted hashes. Accounts sign in with a password and a code from an authenticator app, with
one-time recovery codes. Sign-in attempts are limited and sessions expire.

## What is kept and for how long

| Record | Default | Then |
|---|---|---|
| Saved check (message with numbers as codes, verdict, kind of scam) | 24 months | Counted into anonymous monthly totals, written to a compressed archive, removed from the database and from the campaign graph |
| Compressed archive | Up to 6 years after the live period | Deleted |
| Cache of finished answers | 30 days | Deleted |
| Review flags | Until an analyst reads them, then 24 months | Deleted |
| Monthly totals | Kept | They keep the public counter correct |
| Published alerts | Public page shows 90 days | Older alerts leave the page and stay in the signed log |
| Messages people give for the dataset (masked) | 3 years | Moved to a dataset file, never simply deleted |
| Analysts' decisions on checks (masked) | 3 years | Moved to a dataset file |
| Signed PDF reports | 3 years | Deleted with their register entry |
| Sealed details (see below) | As long as the flagged checks that name them | Deleted at the next cleanup |

The administrator can change these periods. The cleanup runs every day and can be previewed first. A person who asks for
their check to be deleted takes its contribution and any decision on it with it.

## Sealed details

Stored messages never show emails, bank accounts, cards or identity numbers. Each is replaced by a token. Phone numbers are
stored only as CheckAm codes.

Only from a real check flagged as a scam or a risk does CheckAm keep the original detail, encrypted, so a fraud team or an
authority can act on a scammer's number or account. Nothing is kept from a message judged genuine or left undecided, because
such details usually belong to the person who checked or to their contacts. Nothing is kept from the team's own trials.

A sealed detail lives exactly as long as the flagged checks that name it. Each new check renews it. When the last of those
checks passes its retention time, is deleted or turns out to be a trial, the detail is deleted at the next cleanup.

Only the administrator can open one, in three steps:

1. **Look it up.** This shows what is held, which checks name it and until when, without opening it.
2. **State why.** Pick one of four purposes (an active campaign, a written request from an operator, a written request from
   an authority or a court, helping a person who lost money), add a reference when there is one, write the reason, and
   confirm that the opening is recorded under your name.
3. **Use it.** The value is shown for one minute and is never kept by the page.

Every look-up and every opening is its own entry in the administration log, with the purpose and the reason. Openings are
limited each day.

## What counts as a check

One message is one check. When a person answers a question, names the sender or adds a detail, the new message continues
the same case, and every figure counts the case once.

## The team's own trials

The team's own tests are never counted as public use. A trial is answered as usual and kept out of everything real: the
public figures, the reports, the campaigns, the reputation of numbers, the review queue, the dataset and the analyst memory.
The administrator can also mark an earlier check as a trial, or count it again. Trials are visible only to the
administrator, and every change is logged. This belongs to the development phase and is switched off at launch.

## Campaigns

A campaign is a claim made to operators and authorities, so a group of records is graded before anyone sees it.

- **Only a fingerprint links two records**: the same phone number, a website of the scammer's own, or nearly the same
  wording about the same kind of scam. A host anyone can post on (WhatsApp, Telegram, Facebook, a link shortener) links
  nothing, and neither does a detail found in a large share of all records.
- **A sighting counts once.** The same message from the same kind of source on the same day is one person checking twice,
  or one story reported twice, never two victims.
- **Confirmed**: seen 3 or more separate times on 2 or more days, tied by a fingerprint or by two kinds of source (citizen
  checks, reports, published warnings).
- **Likely**: seen twice that way, or 3 times by wording alone.
- Anything less is followed quietly and never shown as a campaign.

Only a confirmed campaign that includes outside reports or warnings counts as evidence in a citizen's answer. A public alert
from a campaign that is not confirmed needs the analyst to confirm, on the record, that they read every member themselves.

## Weekly reports

Every Monday, Cameroon time, each partner organisation gets a signed report in English and in French for the week that ended
the day before. An operator's report holds only its own network. Renaming an organisation does not start a second report,
and an organisation opened during a week gets its first report the next Monday. People who turned on email and confirmed
their address get a short notice addressed to them by name, with the main figures and a link to the report. The notice never
quotes a message, and each person gets their own copy.

## Taking things down

- **An alert**: taking it down removes it from the public page and keeps its signed record, so the chain of signatures still
  verifies. It can be restored.
- **One check**: deleting it removes it from the database, its signed answer, review flags, any contribution or decision on
  it, its sealed details and the campaign graph.
- Every administrator action is written to the administration log.

## Analyst memory

An analyst's confirmation or correction is kept and decides the next check of the same message. A similar but different
message gets it only as a reason. A "genuine" decision never overrules a message that asks for a PIN, a code or a transfer to
a person. Corrections cannot be made on a trial.

## French alert titles

A French title sits beside the signed record, not inside it, so old signed alerts are untouched. When an analyst leaves it
empty it is translated at publish time.

## Backups

A full copy of the data is made every day, encrypted, then opened again and checked before it is kept. A copy that fails the
check is discarded and the administrator is told. Because a copy on the server does not survive the loss of that server, the
administrator also downloads one regularly.

## WhatsApp and Telegram

CheckAm answers on WhatsApp at +237 640 95 12 02 (live since 13 December 2026) and on Telegram, with the same verdict as the
website, in English or French. Every WhatsApp delivery is checked against Meta's signature and refused if it does not match.

How people are treated: the sender's number is used to send the reply and, as a one-way code, to limit requests and remember
the chosen language for at most 90 days. It is never written to the database, a log or a trace. Screenshots are read and
never stored. Voice notes are heard and checked. A reply to one of CheckAm's questions goes back to the same case.

## Merchant and fintech risk API

A shop, a wallet or a bank asks whether what a customer showed them is risky, and gets one word, the reasons and a
signature. Keys are issued and revoked by the CheckAm administrator. A key can call this one endpoint and nothing else; it
is shown once and only its hash is kept.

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

`risk` is `low`, `medium`, `high` or `unknown`: scam is high, suspicious is medium, looks_genuine is low, and cant_tell (not
enough to decide) is unknown. `high` is given only for hard evidence, never for how a message looks. `evidence_ids` point to
the records behind the reasons.

Verifying the signature: take the five fields `risk`, `verdict`, `reasons`, `evidence_ids`, `issued_at`; write them as JSON
with keys sorted, no spaces after `:` or `,` and non-ASCII characters left as they are; the SHA-256 of that text in hex must
equal `hash`; the Ed25519 `signature` (base64) must verify over those hex characters with `public_key` (the same key as the
alerts and receipts, also at `GET /alerts`).

Errors: 401 missing, unknown or revoked key; 400 none of message, number or link; 422 a field out of range; 429 over the
key's allowance (the `Retry-After` header gives the wait in seconds).

Privacy: the check runs without saving. No message, number, link or amount is written to the database, so a customer's number
never enters CheckAm's history by being asked about. The merchant should send only what it needs.
