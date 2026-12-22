import base64
import hmac
import re
import json
import queue
import threading
import time

from fastapi.exceptions import RequestValidationError
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .timeline import Timeline
from .trace import public_line
from .access import Account, Perm, EXTERNAL, ROLES, valid_role
from . import access, accuracy, agents, config, dossier, ledger, privacy, reports, retention, security, seed, store, telegram, totp
from . import notifier, storage, crowd, reputation, forensics, notedraft, samestory
from . import backup, merchant, testers, weekly, whatsapp
from .adapters import memory, nvidia, pictures, scout, speech, world
from .adapters.data import data

# the interactive API pages are for developers: off on the live site unless CHECKAM_DOCS is set
_docs = config.flag("CHECKAM_DOCS", False)
app = FastAPI(title="CheckAm", version="0.1.0", description="Before you send, CheckAm.",
              docs_url="/docs" if _docs else None, redoc_url=None, openapi_url="/openapi.json" if _docs else None)
# the web app is served from the same origin; other origins only when listed in CHECKAM_ORIGINS
origins = [o.strip() for o in config.env("CHECKAM_ORIGINS").split(",") if o.strip()]
if origins:
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
app.middleware("http")(security.middleware)
app.add_middleware(security.Compress)


HOST_ACCOUNTS = (("CHECKAM_ADMIN", "Administrator", "CheckAm", "admin"), ("CHECKAM_JUDGE", "Judge", "Open Agent Hackathon", "judge"))


_host_problems: list[str] = []


def host_accounts() -> None:
    """Create or update the accounts the host names. A value that cannot be used is said out loud: ignored in silence, it looks as if
    the new password had been accepted."""
    _host_problems.clear()
    for prefix, name, org, role in HOST_ACCOUNTS:
        if store.host_account(config.env(f"{prefix}_EMAIL"), config.env(f"{prefix}_PASSWORD"), name, org, role) == "short":
            _host_problems.append(f"{prefix}_PASSWORD on the host was not applied: it needs {store.MIN_PASSWORD} characters or more. The old password still works.")
    for p in _host_problems:
        print(f"accounts: {p}", flush=True)


@app.on_event("startup")
def _startup():
    reputation.ensure_schema(store.conn())
    host_accounts()
    if config.env("CHECKAM_ADMIN_EMAIL") and config.flag("CHECKAM_ADMIN_RESET_2FA", False):
        store.twofa_clear(config.env("CHECKAM_ADMIN_EMAIL"))  # remove the variable again after signing in and setting up a new phone
    store.vault_backfill()  # sealed details from before 20 Dec 2026 are tied to their checks once, so retention keeps them correctly

    def warm():
        from .trace import Trace, public_line
        agents._scam_messages(Trace(echo=False))  # data session open and the meaning vectors on their way first
        if config.flag("CHECKAM_SEED_ON_START", True):
            seed.run()
        try:
            retention.sync_trials()  # trials marked while the campaign graph was away leave its campaigns
        except Exception:
            pass

    threading.Thread(target=warm, daemon=True).start()

    def tidy():
        import time
        while True:
            try:
                retention.run(who="schedule")
            except Exception:
                pass  # tidying never takes the service down
            backup.daily()
            try:
                retention.sync_trials()
            except Exception:
                pass
            try:
                weekly.run(tell=_tell)
            except Exception:
                pass
            try:
                backfill_titles()
            except Exception:
                pass
            try:
                missing = bool(store.alerts_missing_title_fr())
            except Exception:
                missing = False
            time.sleep(3600 if missing else 24 * 3600)  # a title that could not be translated is tried again within the hour

    threading.Thread(target=tidy, daemon=True).start()


def translate_title(title: str) -> str:
    """A French title for an English one, when the analyst did not write it. Empty if the model is not available."""
    if not config.MODEL_API_KEY or not title.strip():
        return ""
    # an instruction that only says "keep names" makes the model return the English title untouched, so the rule is stated both ways
    out = nvidia.chat_json([{"role": "system", "content": "You translate short public fraud-alert titles from English into natural French for people in Cameroon. Translate every ordinary word. "
                                                          "Only names of people, companies, brands and websites, and numbers, stay unchanged. "
                                                          "Example: 'Beware of Fake MTN Mobile Money Credit Scams' -> 'Méfiez-vous des fausses arnaques au crédit MTN Mobile Money'. "
                                                          "Reply with JSON only: {\"fr\": \"<the French title>\"}"},
                            {"role": "user", "content": title[:200]}], max_tokens=200, agent="Reporter", action="translate_title") or {}
    fr = str(out.get("fr") or "").strip()
    return fr[:200] if fr and fr.lower() != title.lower() else ""


def backfill_titles() -> int:
    """Give every published alert a French title. The signed English record is never touched."""
    done = 0
    for a in store.alerts_missing_title_fr():
        fr = translate_title(a["title"])
        if fr:
            store.set_title_fr(a["id"], fr)
            done += 1
    return done



@app.exception_handler(RequestValidationError)
async def bad_request(_, exc: RequestValidationError):
    """What is wrong with the request, without echoing what the person typed."""
    return JSONResponse({"detail": [{"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")} for e in exc.errors()]}, status_code=422)


class CheckIn(BaseModel):
    text: str = Field("", max_length=4000)
    sender: str = Field("", max_length=80)
    language: str = Field("", max_length=5)
    context: dict = Field(default_factory=dict)
    follows: str = Field("", max_length=20)


class RunIn(BaseModel):
    mode: str = "check"
    text: str = Field("", max_length=4000)
    sender: str = Field("", max_length=80)
    language: str = ""
    campaign_id: str = ""


def analyst(authorization: str = Header(default="")) -> str:
    email = store.read_token(authorization.removeprefix("Bearer ").strip())
    if not email:
        raise HTTPException(401, "Sign in as an analyst")
    return email


def account(authorization: str = Header(default="")) -> Account:
    """The signed-in account with its role and organisation, read fresh from the account table on every request."""
    email = analyst(authorization)
    row = store.analyst_public(email)
    if not row:
        raise HTTPException(401, "Sign in again")
    return Account(row["email"], row["role"], row["org"] or "")


def need(perm: Perm):
    """A route dependency: the account must hold this permission (access.py says which roles do). Returns the email."""
    def check(acc: Account = Depends(account)) -> str:
        if not acc.can(perm):
            raise HTTPException(403, "Your account does not have this permission")
        return acc.email
    return check


@app.get("/analyst/me")
def me(acc: Account = Depends(account)):
    return {"email": acc.email, "role": acc.role, "label": access.LABEL.get(acc.role, acc.role), "org": acc.org, "operator": acc.operator, "permissions": acc.permissions()}


@app.get("/health")
def health():
    """Alive or not. Counts and engine details are analyst-only (/analyst/stats)."""
    return {"ok": True}


def _is_test(request: Request) -> bool:
    return config.PILOT and request.headers.get(testers.HEADER) == "1"


@app.post("/check")
def check(body: CheckIn, request: Request):
    return agents.run_check(body.text, sender=body.sender, language=body.language, context=body.context, follows=body.follows, test=_is_test(request))


def _ctx(raw: str) -> dict:
    try:
        d = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _stream(run):
    """Server-sent events: every agent step as it happens, then the verdict card."""
    q: queue.Queue = queue.Queue()

    def work():
        try:
            card = run(lambda line: q.put(("step", public_line(line))))
            q.put(("card", card))
        except Exception as e:  # the stream must always end with something the app can show
            import logging
            logging.getLogger("checkam").exception("check stream failed")
            q.put(("error", {"detail": "Something went wrong on our side. Please try again."}))
        q.put(None)

    threading.Thread(target=work, daemon=True).start()

    def events():
        while True:
            item = q.get()
            if item is None:
                return
            kind, payload = item
            yield f"event: {kind}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/check/stream")
def check_stream(body: CheckIn, request: Request):
    test = _is_test(request)
    return _stream(lambda on_line: agents.run_check(body.text, sender=body.sender, language=body.language, on_line=on_line, context=body.context, follows=body.follows, test=test))


async def _image(upload: UploadFile) -> tuple[str, str]:
    """Read at most 6 MB, and only real images: the type comes from the file's first bytes, not its name."""
    raw = await upload.read(6_000_001)
    if len(raw) > 6_000_000:
        raise HTTPException(413, "Image too large (6 MB max)")
    picture = await run_in_threadpool(pictures.load, raw)
    if not picture:
        raise HTTPException(415, "Send a screenshot or a photo")
    return picture


async def _images(uploads: list[UploadFile]) -> list[tuple[str, str]]:
    """One screenshot or several of the same conversation, in the order they were attached."""
    if len(uploads) > agents.MAX_SHOTS:
        raise HTTPException(413, f"Too many screenshots ({agents.MAX_SHOTS} max)")
    return [await _image(u) for u in uploads]


@app.post("/check/image/stream")
async def check_image_stream(request: Request, image: list[UploadFile] = File(...), text: str = Form("", max_length=4000), sender: str = Form("", max_length=80),
                             language: str = Form("", max_length=5), context: str = Form("", max_length=4000), follows: str = Form("", max_length=20)):
    imgs, test = await _images(image), _is_test(request)
    return _stream(lambda on_line: agents.run_check(text, images=imgs, sender=sender, language=language, on_line=on_line, context=_ctx(context), follows=follows, test=test))


@app.post("/check/image")
async def check_image(request: Request, image: list[UploadFile] = File(...), text: str = Form("", max_length=4000), sender: str = Form("", max_length=80),
                      language: str = Form("", max_length=5), context: str = Form("", max_length=4000)):
    return agents.run_check(text, images=await _images(image), sender=sender, language=language, context=_ctx(context), test=_is_test(request))


@app.post("/speech")
async def hear(audio: UploadFile = File(...)):
    """A voice note or a recording as text. The person reads it and corrects it before anything is checked, so nothing is judged
    here and nothing is saved."""
    raw = await audio.read(speech.MAX_BYTES + 1)
    if len(raw) > speech.MAX_BYTES:
        raise HTTPException(413, "Recording too large")
    heard = await run_in_threadpool(speech.transcribe, raw)
    return {k: heard[k] for k in ("text", "cut", "problem")}


class AfterIn(BaseModel):
    acted: str = Field("", max_length=20)
    verdict: str = Field("", max_length=20)
    scheme: str = Field("", max_length=40)
    brands: list[str] = Field(default_factory=list, max_length=6)
    why: list[str] = Field(default_factory=list, max_length=4)
    language: str = Field("en", max_length=5)


@app.post("/advice/after")
def advice_after(body: AfterIn):
    """What to do now, given what the person has already done. Fixed official-only steps first; the model may add
    up to two more, kept only if they pass the same checks (no invented number, code or site)."""
    from . import advice
    lang = "fr" if body.language == "fr" else "en"
    if body.acted not in advice.ACTED or body.acted == "nothing":
        return {"steps": []}
    steps = advice.after_action(body.acted, [b for b in body.brands if isinstance(b, str)], lang)
    msgs = [{"role": "system", "content": "You advise a Cameroonian who may have been scammed. Reply with JSON only: {\"steps\": [up to 2 short imperative sentences]}. Never write a phone number, USSD code, website or promise of getting money back. Answer in " + ("French" if lang == "fr" else "English") + "."},
            {"role": "user", "content": json.dumps({"verdict": body.verdict, "kind": body.scheme, "reasons": body.why[:3], "already_done": body.acted, "fixed_steps": steps}, ensure_ascii=False)}]
    extra = (nvidia.chat_json(msgs, max_tokens=200, agent="Reporter", action="tailor") or {}).get("steps", []) if config.MODEL_API_KEY else []
    steps += [x for x in extra if isinstance(x, str) and advice.vetted(x) and x not in steps][:2]
    return {"steps": steps}


@app.post("/run")
def run(body: RunIn, authorization: str = Header(default="")):
    """Programmatic entry point for judges: {"mode": "check"|"investigate", ...}."""
    if body.mode == "investigate":
        acc = account(authorization)  # a dossier joins every operator's checks and spends model calls
        if not acc.can(Perm.READ_CAMPAIGNS):
            raise HTTPException(403, "Your account does not have this permission")
        return dossier.investigate(body.campaign_id or None)
    return agents.run_check(body.text, sender=body.sender, language=body.language)


class Login(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)


def _session(who: dict) -> dict:
    return {"token": store.make_token(who["email"]), "analyst": who}


def needs_second_step(who: dict) -> bool:
    """Which accounts always sign in with a code from the authenticator app. The public judge account is the one exception."""
    judge = (config.env("CHECKAM_JUDGE_EMAIL") or "").lower()
    if judge and who["email"].lower() == judge:
        return False
    if who["role"] == "admin":
        return config.flag("CHECKAM_ADMIN_2FA", True)
    if who["role"] in EXTERNAL:
        return config.flag("CHECKAM_PARTNER_2FA", True)
    return config.flag("CHECKAM_ANALYST_2FA", True)


@app.post("/auth/login")
def login(body: Login):
    who = store.verify_analyst(body.email, body.password)
    if not who:
        raise HTTPException(401, "Wrong email or password")
    if needs_second_step(who):
        # the password alone never opens the administrator account: a code from the authenticator app comes next
        row = store.twofa_get(who["email"])
        enrolled = bool(row and row["enrolled_at"])
        return {"step": "code" if enrolled else "setup", "challenge": totp.challenge(who["email"], "code" if enrolled else "setup"),
                "setup_code_required": (not enrolled) and store.enrol_pending(who["email"])}
    return _session(who)


class TwoStep(BaseModel):
    challenge: str = Field(max_length=300)
    code: str = Field("", max_length=40)
    setup_code: str = Field("", max_length=40)


def _twofa_guard(email: str) -> None:
    ok, wait = security.allowed("2fa:" + email, "login")
    if not ok:
        raise HTTPException(429, f"Too many tries. Try again in {wait} s.")


@app.post("/auth/2fa/start")
def twofa_start(body: TwoStep):
    """Show the secret for the authenticator app. Only after the password, and only while no phone is set up."""
    email = totp.read_challenge(body.challenge, "setup")
    if not email:
        raise HTTPException(401, "Sign in again")
    _twofa_guard(email)
    row = store.twofa_get(email)
    if row and row["enrolled_at"]:
        raise HTTPException(400, "Two-step sign-in is already set up")
    if store.enrol_pending(email) and not store.enrol_ok(email, body.setup_code):
        raise HTTPException(403, "Type the set-up code your administrator gave you")
    secret = None
    if row and row.get("secret_enc"):
        try:
            secret = totp.unseal(row["secret_enc"])  # the pending key stays the same, so a second call never invalidates the first
        except Exception:
            secret = None
    if not secret:
        secret = totp.new_secret()
        store.twofa_start(email, totp.seal(secret))
    return {"secret": secret, "uri": totp.otpauth_uri(email, secret)}


@app.post("/auth/2fa/setup")
def twofa_setup(body: TwoStep):
    """The first code from the phone proves it holds the secret. Recovery codes are shown once, here."""
    email = totp.read_challenge(body.challenge, "setup")
    if not email:
        raise HTTPException(401, "Sign in again")
    _twofa_guard(email)
    row = store.twofa_get(email)
    if not row or row["enrolled_at"]:
        raise HTTPException(400, "Start the set-up first")
    step = totp.verify(totp.unseal(row["secret_enc"]), body.code)
    if step is None:
        raise HTTPException(401, "That code is not right. Check the code in the app and that your phone's clock is correct.")
    codes = totp.new_recovery_codes()
    store.twofa_enroll(email, step, [totp.hash_code(c) for c in codes])
    store.enrol_clear(email)
    store.admin_log(email, "two_step_set_up", "")
    return {**_session(store.analyst_public(email)), "recovery_codes": codes}


@app.post("/auth/2fa/verify")
def twofa_verify(body: TwoStep):
    email = totp.read_challenge(body.challenge, "code")
    if not email:
        raise HTTPException(401, "Sign in again")
    _twofa_guard(email)
    row = store.twofa_get(email)
    if not row or not row["enrolled_at"]:
        raise HTTPException(400, "Two-step sign-in is not set up")
    if totp.is_recovery_code(body.code):
        if not store.twofa_use_recovery(email, totp.hash_code(body.code)):
            raise HTTPException(401, "That recovery code is not valid")
        store.admin_log(email, "recovery_code_used", "")
    else:
        step = totp.verify(totp.unseal(row["secret_enc"]), body.code, row["last_step"])
        if step is None:
            raise HTTPException(401, "That code is not right or was already used. Wait for the next code and try again.")
        store.twofa_step(email, step)
    return _session(store.analyst_public(email))


@app.get("/analyst/campaigns")
def campaigns(_: str = Depends(need(Perm.READ_CAMPAIGNS))):
    return dossier.overview()


@app.get("/analyst/same-story")
def same_story(_: str = Depends(need(Perm.READ_CAMPAIGNS))):
    """Flagged checks close in meaning that no number, link or wording joins. A lead for an analyst, never evidence."""
    return samestory.suggest()


@app.get("/analyst/campaigns/{campaign_id}")
def campaign(campaign_id: str, lang: str = "en", _: str = Depends(need(Perm.READ_CAMPAIGNS))):
    return dossier.investigate(campaign_id, lang)


def scope(email: str) -> str:
    """The operator an account is limited to, or "" for everyone's view."""
    row = store.analyst_public(email)
    return Account(email, row["role"], row["org"] or "").operator if row else ""


def sees_trials(email: str) -> bool:
    """Only the administrator sees the team's own trials; to everyone else they do not exist."""
    row = store.analyst_public(email)
    return bool(row) and Account(email, row["role"], row["org"] or "").can(Perm.ADMIN)


def may_open(email: str, c: dict | None) -> bool:
    """One rule for every place a single check is opened: inside the account's operator scope, and a trial only for the administrator."""
    return bool(c) and store.in_scope(c, scope(email)) and (not c.get("test") or sees_trials(email))


@app.get("/analyst/stats")
def stats(operator: str = "", email: str = Depends(need(Perm.READ_CHECKS))):
    w = world.health() or {}
    operator = scope(email) or operator.lower()  # an operator account always sees its own operator, whatever it asks for
    return {**store.analytics(operator=operator), "world": {"observations": w.get("observations"), "entities": w.get("entities"), "edges": w.get("edges")},
            "data_backend": data().mode,
            # a retired model fails into a fallback without a sound; the administrator is told on the first page they open
            "models_missing": nvidia.missing_models() if sees_trials(email) else []}


def _retention_words() -> dict:
    cfg = store.settings()
    return {"keep_months": round(cfg["check_keep_days"] / 30.4), "archive_months": round(cfg["archive_keep_days"] / 30.4) if cfg["archive_keep_days"] else 0}


_evidence_n: int | None = None


def _evidence_count() -> int | None:
    """Real scam reports plus published alerts in the evidence tables, counted once per process. None if the data is unreachable."""
    global _evidence_n
    if _evidence_n is None:
        try:
            db = config.ZETARIS_DB
            row = data().sql(f"SELECT (SELECT count(*) FROM {db}.reports) + (SELECT count(*) FROM {db}.public_alerts) AS n",
                             agent="Stats", why="evidence count for the home page")[0]
            _evidence_n = int(row["n"])
        except Exception:
            return None
    return _evidence_n


@app.get("/stats/public")
def public_stats():
    s = store.check_stats()
    return {"checks": s["unique"], "repeats": s["total"] - s["unique"], "flagged": s["unique_flagged"],
            "alerts": len(store.alerts(500)), "evidence": _evidence_count(), "radar": store.radar(), "retention": _retention_words()}


def _tell(audience: str, text: str, link: str = "", fr: str = "", mail: str = "", mail_fr: str = "", notices: dict | None = None) -> None:
    """The bell inside the desk, and an email to the same people when a mail channel is set up. mail replaces the text in the email when the
    bell quotes something a person wrote, which an email never carries."""
    store.notify(audience, text, link, fr)
    notifier.dispatch(audience, mail or text, link, fr=mail_fr or fr, notices=notices)


def _audiences(acc: Account) -> list[str]:
    own = ["org:" + acc.org.strip().lower()] if acc.role in access.EXTERNAL and (acc.org or "").strip() else []  # news for this organisation only
    if acc.operator:
        return ["operator:" + acc.operator] + own
    return (["desk"] if acc.desk else []) + (["admin"] if acc.can(Perm.ADMIN) else []) + own  # product feedback goes to the administrators only


@app.get("/analyst/notifications")
def notifications(acc: Account = Depends(account)):
    """What the signed-in team needs to know: an operator hears about alerts that concern its network, the desk and authorities hear when an operator publishes."""
    items = store.notifications_for(acc.email, _audiences(acc))
    return {"unread": sum(1 for n in items if not n["read"]), "items": items}


@app.post("/analyst/notifications/read")
def notifications_read(acc: Account = Depends(account)):
    store.notifications_read(acc.email, _audiences(acc))
    return {"ok": True}


class MailLang(BaseModel):
    lang: str = Field("en", pattern=r"^(en|fr)$")


class MailCode(BaseModel):
    code: str = Field(pattern=r"^\s*\d{6}\s*$")


def own_mailbox(acc: Account = Depends(account)) -> Account:
    """The judge account is shared with the public, so it never switches mail on."""
    if acc.role not in ("admin", "analyst", *EXTERNAL):
        raise HTTPException(403, "Your account does not have this permission")
    return acc


@app.get("/analyst/mail")
def mail_status(acc: Account = Depends(own_mailbox)):
    return {"available": notifier.can_mail(), "email": acc.email, **store.mail_pref(acc.email)}


@app.post("/analyst/mail/code")
def mail_code(body: MailLang, acc: Account = Depends(own_mailbox)):
    """Send a code to the account's own address. Mail starts only when the code comes back."""
    if not notifier.can_mail():
        raise HTTPException(503, "Email is not set up on this service")
    ok, wait = security.allowed("mail:" + acc.email, "feedback")
    if not ok:
        raise HTTPException(429, f"Too many tries. Try again in {wait} s.")
    if not notifier.send_code(acc.email, store.mail_code_issue(acc.email, body.lang), body.lang):
        raise HTTPException(502, "The email could not be sent. Try again later.")
    return {"ok": True}


@app.post("/analyst/mail/confirm")
def mail_confirm(body: MailCode, acc: Account = Depends(own_mailbox)):
    if not store.mail_confirm(acc.email, body.code):
        raise HTTPException(400, "That code is not right or has expired. Ask for a new one.")
    store.admin_log(acc.email, "mail_on")
    return {"ok": True}


@app.post("/analyst/mail/lang")
def mail_language(body: MailLang, acc: Account = Depends(own_mailbox)):
    store.mail_lang(acc.email, body.lang)
    return {"ok": True}


@app.post("/analyst/mail/off")
def mail_off(acc: Account = Depends(own_mailbox)):
    store.mail_off(acc.email)
    store.admin_log(acc.email, "mail_off")
    return {"ok": True}


@app.get("/analyst/alerts")
def analyst_alerts(email: str = Depends(account)):
    """Published alerts for the signed-in account. An operator account gets only the alerts that concern its operator; every other
    kind of account gets all of them. Each alert says which operators it concerns."""
    acc = email
    out = []
    for a in store.alerts(200, display=True):
        ops = store.alert_scope(a["id"])
        if acc.operator and acc.operator not in ops:
            continue
        out.append({**a, "operators": ops, "source": store.alert_source(a["id"])})
    return {"alerts": out}


@app.get("/analyst/reports")
def analyst_reports(acc: Account = Depends(account)):
    """The reports already issued: an operator or authority sees those made by its own organisation, the desk sees all."""
    if not acc.can(Perm.REPORTS):
        raise HTTPException(403, "Your account does not have this permission")
    return {"reports": store.reports_list(_report_org(acc))}


def _report_org(acc: Account) -> str | None:
    """Whose reports an account may see: None for the desk, which sees every one; any other account only its own organisation's."""
    return None if acc.desk else (acc.org or "").strip()


NO_COPY = "No copy was kept for reports issued before 6 December 2026. The signed register entry and its hash are still valid."


@app.get("/analyst/reports/{report_id}/pdf")
def analyst_report_pdf(report_id: str, acc: Account = Depends(account)):
    """Open an issued report again: the exact PDF that was handed out, under the same rule as the list."""
    if not acc.can(Perm.REPORTS):
        raise HTTPException(403, "Your account does not have this permission")
    if not re.fullmatch(r"R-[0-9A-F]{10}", report_id):
        raise HTTPException(404, "No such report")
    row = store.report_get(report_id)
    org = _report_org(acc)
    if not row or (org is not None and (not org or (row.get("issued_org") or "").strip().lower() != org.lower())):
        raise HTTPException(404, "No such report")
    pdf = store.report_file(report_id)
    if pdf is None:
        raise HTTPException(410, NO_COPY)
    store.admin_log(acc.email, "report_download", report_id)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename=CheckAm-{report_id}.pdf", "X-Report-Id": report_id})


@app.get("/analyst/checks")
def checks(before: str = Query("", max_length=40, pattern=r"^[0-9T:.+\-]*$"), email: str = Depends(need(Perm.READ_CHECKS))):
    page = 100
    rows = store.checks_in_scope(scope(email), page + 1, before, trials=sees_trials(email))
    return {"checks": rows[:page], "more": len(rows) > page, "pilot": config.PILOT, "stats": store.check_stats(scope(email))}


class WatchIn(BaseModel):
    kind: str = Field(pattern=r"^(number|link)$")
    code: str = Field(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9_.:/-]+$")
    status: str = Field(max_length=20)
    note: str = Field("", max_length=500)
    operator: str = Field("", max_length=20)
    priority: str = Field("normal", max_length=10)
    owner: str = Field("", max_length=80)
    due: str = Field("", max_length=10, pattern=r"^(\d{4}-\d{2}-\d{2})?$")


class ReportIn(BaseModel):
    kind: str = Field(pattern=r"^(case_file|check|period)$")
    code: str = Field("", max_length=120, pattern=r"^[A-Za-z0-9_.:/-]*$")
    subject: str = Field("number", pattern=r"^(number|link)$")
    days: int = Field(30, ge=1, le=366)
    operator: str = Field("", max_length=20)
    lang: str = Field("en", pattern=r"^(en|fr)$")


@app.post("/analyst/reports")
def make_report(body: ReportIn, email: str = Depends(need(Perm.REPORTS))):
    """A signed PDF for an audit, a legal file or an authority. An operator account only gets its own operator's records."""
    op = scope(email)
    if body.kind == "case_file":
        if len(body.code) < 3:
            raise HTTPException(400, "Say which number code or link")
        rep = reports.case_file(body.code, body.subject, op, body.lang)
    elif body.kind == "check":
        c = store.check_detail(body.code)
        if not may_open(email, c):
            raise HTTPException(404, "No such check")
        rep = reports.check_report(body.code, body.lang)
    else:
        rep = reports.period(body.days, op or (body.operator.lower() if body.operator.lower() in access.OPERATORS else ""), body.lang)
    who = store.analyst_public(email) or {}
    rid, pdf = reports.issue(rep, email, who.get("name", ""), who.get("org", ""), who.get("role", ""), op or "all")
    store.admin_log(email, "report_" + body.kind, rid)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename=CheckAm-{rid}.pdf", "X-Report-Id": rid})


@app.get("/verify/report/{report_id}")
def verify_report(report_id: str, request: Request, sha: str = "", code: str = ""):
    """Public: is this report one CheckAm issued, with exactly this content? The QR code on the report carries the full fingerprint
    (sha); a person who types the address gives the 16-character verification code printed beside it. With neither, a person is
    asked for the code."""
    lang = "fr" if request.headers.get("accept-language", "").lower().startswith("fr") else "en"
    person = "text/html" in request.headers.get("accept", "")  # a person opened the address; a program gets the plain record
    given = (sha or code).strip().replace("-", "").replace(" ", "").lower()
    if not re.fullmatch(r"R-[0-9A-F]{10}", report_id):
        raise HTTPException(400, "Give the report reference and the verification code from the last page")
    if not given and person:
        return HTMLResponse(reports.ask_code_page(report_id, lang), headers={"Cache-Control": "no-store"})
    if not re.fullmatch(r"[0-9a-f]{16}|[0-9a-f]{64}", given):
        raise HTTPException(400, "Give the report reference and the verification code from the last page")
    found = reports.confirm(report_id, given)
    if person:
        return HTMLResponse(reports.confirm_page(report_id, found, lang), headers={"Cache-Control": "no-store"})
    return found


@app.get("/analyst/oversight")
def oversight(_: str = Depends(need(Perm.OVERSIGHT))):
    """The comparison of operators: checks, flagged ones and case files by status for each. For authorities and the desk."""
    by = store.analytics().get("by_operator", {})
    files: dict[str, dict[str, int]] = {}
    for w in store.watch_list(""):
        files.setdefault(w["operator"], {}).setdefault(w["status"], 0)
        files[w["operator"]][w["status"]] += 1
    rows = [{"operator": o, "checks": by.get(o, {}).get("checks", 0), "flagged": by.get(o, {}).get("flagged", 0), "case_files": files.get(o, {})} for o in access.OPERATORS]
    return {"operators": rows, "shared_case_files": files.get("all", {})}


@app.get("/analyst/watchlist")
def watchlist(email: str = Depends(need(Perm.WATCH_READ))):
    """The fraud team's case files: a status and a note per number or link, each with how often CheckAm has seen it."""
    op = scope(email)
    out = []
    for w in store.watch_list(op):
        rows = store.checks_with_number(w["code"]) if w["kind"] == "number" else store.checks_with_link(w["code"])
        if op:
            rows = [r for r in rows if store.in_scope(store.get_check(r["id"]), op)]
        tl = Timeline.of([r["created"] for r in rows])
        carriers = sorted({c for r in rows for c in store._list((store.get_check(r["id"]) or {}).get("carriers"))})
        out.append({**w, "checks": len(rows), "first_seen": tl.first_seen.isoformat() if tl.first_seen else None, "recent_7d": tl.recent(7), "carriers": carriers,
                    "history": store.watch_history(w["kind"], w["code"], w["operator"], 10)})
    return {"watchlist": out, "statuses": list(store.WATCH_STATUS), "priorities": list(store.WATCH_PRIORITY), "operator": op}


@app.post("/analyst/watchlist")
def watchlist_set(body: WatchIn, email: str = Depends(need(Perm.WATCH_WRITE))):
    op = scope(email) or body.operator.lower()
    try:
        row = store.watch_set(body.kind, body.code, op, body.status, body.note, email, body.priority, body.owner, body.due)
    except ValueError:
        raise HTTPException(400, "Unknown status")
    store.admin_log(email, "watch_" + body.status, f"{body.kind} {body.code}")
    return {"ok": True, "watch": row}


class LookupIn(BaseModel):
    number: str = Field(min_length=6, max_length=30)


@app.post("/analyst/lookup")
def lookup(body: LookupIn, email: str = Depends(need(Perm.READ_CHECKS))):
    """A real number typed by the fraud team: it is turned into CheckAm's code here and never stored, and the history of that code is
    returned. This is how an operator, who knows the real numbers, uses a database that only holds codes."""
    store.admin_log(email, "lookup", "a number was looked up")  # the number itself is never written down
    ex = privacy.extract(body.number)
    code = next((n["code"] for n in ex["numbers"] if n.get("code")), None)
    if not code:
        raise HTTPException(400, "That does not look like a Cameroon phone number")
    return number_detail(code, email)


@app.get("/analyst/watchlist/export")
def watchlist_export(email: str = Depends(need(Perm.WATCH_READ))):
    """The case files as CSV, for the operator's own systems."""
    import csv
    import io
    rows = watchlist(email)["watchlist"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["kind", "code", "operator", "status", "note", "checks", "first_seen", "last_7_days", "updated", "updated_by"])
    safe = lambda v: ("'" + v) if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    for r in rows:
        w.writerow([safe(x) for x in (r["kind"], r["code"], r["operator"], r["status"], r["note"], r["checks"], r["first_seen"] or "", r["recent_7d"], r["updated"], r["updated_by"])])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=checkam-watchlist.csv"})


@app.get("/analyst/numbers/{code}")
def number_detail(code: str, email: str = Depends(need(Perm.READ_CHECKS))):
    """One number code and everything held about it: the dataset's record, the reports and public alerts that name it, and citizen checks."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,40}", code):
        raise HTTPException(400, "That is not a number code")
    d = agents.data()
    q = agents._q(code)
    t = None
    record = d.sql(f"SELECT phone_id, prefix, times_reported, times_in_alerts, top_scam_types, first_seen FROM {agents.DB}.scam_numbers WHERE phone_id = {q}", t, why="number record")
    reports = d.sql(f"SELECT id, submitted_month, channel, scam_types, region FROM {agents.DB}.reports WHERE array_contains(phone_ids, {q})", t, why="reports naming the number")
    alerts_ = d.sql(f"SELECT id, title, date_published, source FROM {agents.DB}.public_alerts WHERE array_contains(phone_ids, {q})", t, why="alerts naming the number")
    mine = store.checks_with_number(code)
    if scope(email):
        mine = [c for c in mine if store.in_scope(store.get_check(c["id"]), scope(email))]
    return {"code": code, "record": record[0] if record else None, "reports": reports, "alerts": alerts_, "checks": mine, "reputation": crowd.standing("number", code).as_dict()}


@app.get("/analyst/checks/{check_id}")
def check_detail(check_id: str, email: str = Depends(need(Perm.READ_CHECKS))):
    """Everything held about one check: the saved record, the review flags on it, the signed answer and the agents' steps."""
    c = store.check_detail(check_id)
    if not may_open(email, c):
        raise HTTPException(404, "No such check")
    p = config.LOG_DIR / f"trace-{c['run_id']}.jsonl" if c.get("run_id") and str(c["run_id"]).isalnum() else None
    trace = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()] if p and p.exists() else []
    image = next((t for t in trace if t.get("action") == "image_forensics"), None)
    return {"check": c, "flags": store.flags_for_check(check_id), "trace": trace, "receipt": store.get_receipt(check_id),
            "reputation": crowd.for_check(check_id), "forensics": {k: image[k] for k in ("signals", "score", "confident")} if image else None}


class AlertIn(BaseModel):
    campaign_id: str = Field("", max_length=80)
    title: str = Field(max_length=160)
    body_en: str = Field(max_length=1500)
    body_fr: str = Field("", max_length=1500)
    body_pcm: str = Field("", max_length=1500)
    title_fr: str = Field("", max_length=200)
    numbers: list[str] = Field([], max_length=20)
    run_id: str = ""
    operators: list[str] = []   # the operators this alert concerns; empty means it is national
    reviewed: bool = False      # the analyst read every member of a campaign that is not yet confirmed


@app.post("/analyst/alerts")
def publish(body: AlertIn, acc: Account = Depends(account)):
    """Publishing to every citizen is high risk: it needs a Scout contract, an operator-review approval
    by the signed-in account, and a verified signature before anything is written. An operator account may publish
    only about its own network: its alert is tied to that network, carries its name as the source, and tells the desk."""
    from .trace import Trace
    email = acc.email
    own_only = not acc.can(Perm.PUBLISH)
    if own_only and not acc.can(Perm.PUBLISH_OWN):
        raise HTTPException(403, "Your account does not have this permission")
    if own_only:
        if any(not re.fullmatch(r"\d{3}-[a-z]{6}", n) for n in body.numbers):
            raise HTTPException(400, "Numbers are given as CheckAm codes, for example 677-abcdef")
        body.operators, body.campaign_id = [acc.operator], ""
    if body.campaign_id and not own_only:
        # a public alert is a claim to everyone: from a campaign the graph has not confirmed, only on an analyst's own reading
        camp = next((c for c in world.campaigns(None, agent="Planner") if c["id"] == body.campaign_id), None)
        tier = (camp or {}).get("tier", "watch")
        if tier != "confirmed" and not body.reviewed:
            raise HTTPException(409, "This campaign is not confirmed yet. Read every member yourself and tick that you did, or wait for it to be confirmed.")
        if tier != "confirmed":
            store.admin_log(email, "publish_unconfirmed", f"{body.campaign_id} was {tier}; the analyst read every member")
    trace = Trace(body.run_id or None)
    d = scout.decide("publish the public alert for this campaign", surface="analyst", role="analyst", trace=trace, agent="Planner", user_id=email)
    contract = (d or {}).get("executionContract")
    if not contract or contract["intent"]["primary"]["id"] != "analyst.publish_alert":
        raise HTTPException(503, "Scout did not issue a publish contract")
    approved = scout.approve(contract, email, trace)
    if not approved or not scout.verify(approved, "alert.publish", trace):
        raise HTTPException(403, "Publish contract failed verification")
    row = store.publish_alert({**{k: v for k, v in body.model_dump().items() if k not in ("title_fr", "operators")}, "published_by": email, "run_id": body.run_id, "contract_id": approved["contractId"]})
    trace.log("Reporter", "alert_published", output={"alert": row["id"], "contract": approved["contractId"], "approvals": approved["risk"]["approvals"]}, sponsor="meterless")
    # what the analyst confirmed becomes memory: later checks of the same scheme start from it
    if not own_only:  # what an operator publishes about itself does not become the system's memory of what a scam is
        memory.remember(f"{body.title}. {body.body_en}", "alert", "scam", f"analyst:{email}", [row["id"], body.campaign_id], trace, label="published alert")
    title_fr = body.title_fr.strip() or translate_title(body.title)
    store.set_title_fr(row["id"], title_fr)
    store.alert_scope_set(row["id"], [o.lower() for o in body.operators], acc.org)
    if own_only:
        _tell("desk", f"{acc.org} published a public alert: {body.title}", row["id"], fr=f"{acc.org} a publié une alerte publique : {title_fr or body.title}")
    for o in {o.lower() for o in body.operators} - {acc.operator}:
        _tell("operator:" + o, f"A new public alert concerns your network: {body.title}", row["id"], fr=f"Une nouvelle alerte publique concerne votre réseau : {title_fr or body.title}")
    store.admin_log(email, "publish_alert", f"{row['id']} for {','.join(body.operators) or 'national'}")
    telegram.push_alert(body.title, body.title_fr)
    store.cache_clear()
    return {**row, "contract": {k: approved[k] for k in ("contractId", "parentId", "expiresAt", "signedBy")}, "approvals": approved["risk"]["approvals"]}


VERDICTS = ("scam", "suspicious", "looks_genuine")


class FlagIn(BaseModel):
    suggested: str = Field("not_sure", max_length=20)
    note: str = Field("", max_length=500)


_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,200}\.[^@\s.]{2,}$")


class FeedbackIn(BaseModel):
    kind: str = Field("idea", pattern=r"^(bug|idea|wrong_answer|other)$")
    message: str = Field(..., min_length=5, max_length=1500)
    contact: str = Field("", max_length=120, description="Optional email, used only to answer this note")
    page: str = Field("", max_length=80)
    device: str = Field("", max_length=160)
    image_b64: str = Field("", max_length=2_200_000)

    @field_validator("contact")
    @classmethod
    def _contact_is_an_email(cls, v: str) -> str:
        v = v.strip()
        if v and not _EMAIL.match(v):
            raise ValueError("Give an email address, or leave this empty")
        return v


_IMAGE_MAGIC = ((bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]), "image/png"), (bytes([0xFF, 0xD8, 0xFF]), "image/jpeg"), (b"RIFF", "image/webp"))


@app.post("/feedback")
def feedback(body: FeedbackIn):
    """Anyone can tell us what is wrong or missing, with an optional screenshot. It reaches the desk; it never changes an answer."""
    import base64
    image, itype = None, ""
    if body.image_b64:
        try:
            image = base64.b64decode(body.image_b64, validate=True)
        except Exception:
            raise HTTPException(400, "The screenshot could not be read")
        itype = next((t for m, t in _IMAGE_MAGIC if image.startswith(m)), "")
        if not itype or len(image) > 1_500_000:
            raise HTTPException(400, "Send a PNG, JPEG or WebP screenshot under 1.5 MB")
    fid = store.feedback_add(body.kind, body.message, body.contact, body.page, body.device, image, itype)
    _tell("admin", f"New feedback ({body.kind.replace('_', ' ')}): {privacy.mask(body.message)[:90]}", fid,
          mail="New feedback is waiting in the workspace.", mail_fr="Un nouvel avis vous attend dans l'espace de travail.")
    return {"ok": True, "id": fid}


@app.get("/analyst/feedback")
def feedback_list(status: str = "open", email: str = Depends(need(Perm.ADMIN))):
    return {"items": store.feedback_list("done" if status == "done" else "open")}


@app.get("/analyst/feedback/{fid}/image")
def feedback_image(fid: str, email: str = Depends(need(Perm.ADMIN))):
    if not re.fullmatch(r"FB-[0-9a-f]{8,16}", fid):
        raise HTTPException(404, "Not found")
    got = store.feedback_image(fid)
    if not got:
        raise HTTPException(404, "No screenshot")
    return Response(got[0], media_type=got[1], headers={"Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'"})


@app.post("/analyst/feedback/{fid}/done")
def feedback_done(fid: str, email: str = Depends(need(Perm.ADMIN))):
    if not store.feedback_done(fid, email):
        raise HTTPException(404, "Not found")
    store.admin_log(email, "feedback_done", fid)
    return {"ok": True}


@app.post("/checks/{check_id}/flag")
def flag(check_id: str, body: FlagIn, request: Request):
    """'This answer looks wrong.' It goes to the analysts' queue; it never changes an answer or the memory by itself."""
    if not re.fullmatch(r"C-[0-9a-f]{8,16}", check_id) or body.suggested not in VERDICTS + ("not_sure",):
        raise HTTPException(400, "Unknown check or suggestion")
    row = store.add_flag(check_id, body.suggested, body.note)
    if not row:
        raise HTTPException(404, "Unknown check")
    if body.suggested == "scam":  # a person marking it a scam is one report on its numbers and links, counted once per person
        crowd.report_check(check_id, security.client_ip(request))
    return {"ok": True, "flag": row["id"]}


class ContributeIn(BaseModel):
    agree: bool = False
    label: str = Field("not_sure", max_length=20)


@app.post("/checks/{check_id}/contribute")
def contribute(check_id: str, body: ContributeIn, request: Request):
    """'You may use this message to improve CheckAm.' It needs the person's yes, and a real check; what they say it was is kept
    beside it for the honest evaluation. It changes no answer."""
    if not re.fullmatch(r"C-[0-9a-f]{8,16}", check_id) or body.label not in ("scam", "genuine", "not_sure"):
        raise HTTPException(400, "Unknown check or label")
    if not body.agree:
        raise HTTPException(400, "The person has not agreed")
    if not store.add_contribution(check_id, body.label):
        raise HTTPException(404, "Unknown check")
    if body.label == "scam":
        crowd.report_check(check_id, security.client_ip(request))
    return {"ok": True}


@app.get("/analyst/contributions")
def contributions_list(_: str = Depends(need(Perm.CONTRIBUTIONS))):
    return {"contributions": store.contributions()}


@app.get("/analyst/dataset.csv")
def dataset_export(email: str = Depends(need(Perm.CONTRIBUTIONS))):
    """Analysts' decisions and the checks people gave, merged one row per check, ready for dataset_curate.py."""
    rows = store.dataset_records()
    body = store.contributions_csv(rows, excel_safe=True)
    store.admin_log(email, "dataset_export", f"{len(rows)} rows")
    return Response(body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=checkam-labelled-messages.csv"})


@app.get("/analyst/contributions.csv")
def contributions_export(email: str = Depends(need(Perm.CONTRIBUTIONS))):
    """The contributed checks in the columns the dataset curation step reads. Masked text only; UTF-8 with a byte order mark for Excel."""
    rows = store.contribution_records()
    body = store.contributions_csv(rows, excel_safe=True)
    store.admin_log(email, "contributions_export", f"{len(rows)} rows")
    return Response(body.encode("utf-8"), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=checkam-contributions.csv"})


@app.get("/analyst/flags")
def flags(_: str = Depends(need(Perm.REVIEW))):
    return {"flags": store.open_flags()}


class ReviewIn(BaseModel):
    action: str = Field(max_length=10)
    verdict: str = Field("", max_length=20)
    note: str = Field("", max_length=500)


def _correct(check_id: str, verdict: str, note: str, email: str, refs: list[str]) -> dict:
    c = store.get_check(check_id)
    if not may_open(email, c) or verdict not in VERDICTS:
        raise HTTPException(400, "Unknown check or verdict")
    if store.is_trial(check_id):
        # a correction teaches the memory and reaches the dataset; a trial must do neither
        raise HTTPException(409, "This check is a team trial. A trial teaches CheckAm nothing; count it again first if it was real.")
    content = f"{c['masked_text'][:600]}" + (f" | Analyst note: {privacy.mask(note)}" if note else "")
    m = memory.remember(content, "correction", verdict, f"analyst:{email}", refs, label=f"correction of {check_id}")
    if not m:
        raise HTTPException(503, "Memory engine unavailable")
    store.cache_clear()  # the next check of a similar message must hear the correction
    store.record_decision(check_id, verdict, email)  # and the next dataset release must get it
    return m["memory"]


@app.post("/analyst/flags/{flag_id}")
def review_flag(flag_id: str, body: ReviewIn, email: str = Depends(need(Perm.REVIEW))):
    if body.action not in ("confirm", "dismiss"):
        raise HTTPException(400, "action is confirm or dismiss")
    row = store.close_flag(flag_id, "confirmed" if body.action == "confirm" else "dismissed", email)
    if not row:
        raise HTTPException(404, "Unknown flag")
    store.admin_log(email, "flag_" + body.action, flag_id)
    final = body.verdict or row["suggested"]
    mem = _correct(row["check_id"], final, body.note or row["note"], email, [row["check_id"], flag_id]) if body.action == "confirm" else None
    # an analyst's word on the numbers and links: confirmed as a scam, or rejected (a confirmed genuine message, or a dismissed "it is a scam" flag)
    if body.action == "confirm" and final == "scam":
        crowd.analyst_decision(row["check_id"], email, "confirm")
    elif (body.action == "confirm" and final == "looks_genuine") or (body.action == "dismiss" and row["suggested"] == "scam"):
        crowd.analyst_decision(row["check_id"], email, "reject")
    return {"flag": row, "memory": mem}


@app.post("/analyst/checks/{check_id}/correct")
def correct(check_id: str, body: ReviewIn, email: str = Depends(need(Perm.REVIEW))):
    mem = _correct(check_id, body.verdict, body.note, email, [check_id])
    if body.verdict in ("scam", "looks_genuine"):
        crowd.analyst_decision(check_id, email, "confirm" if body.verdict == "scam" else "reject")
    return {"memory": mem}


class DraftIn(BaseModel):
    verdict: str = Field(max_length=20)
    lang: str = Field("en", pattern=r"^(en|fr)$")


@app.post("/analyst/checks/{check_id}/draft-note")
def draft_note(check_id: str, body: DraftIn, email: str = Depends(need(Perm.REVIEW))):
    """A first draft of the analyst's note, from what the case holds. Nothing is saved and no answer changes."""
    c = store.check_detail(check_id)
    if not may_open(email, c):
        raise HTTPException(404, "No such check")
    if body.verdict not in notedraft.DECISION:
        raise HTTPException(400, "Unknown verdict")
    seen = {n: len(store.checks_with_number(n, exclude=c.get("case_id") or check_id)) for n in (c.get("numbers") or [])[:3]}
    return notedraft.draft(c, body.verdict, store.flags_for_check(check_id), seen, body.lang)


@app.get("/analyst/memory")
def memory_view(_: str = Depends(need(Perm.MEMORY))):
    return {"health": memory.health(), "memories": memory.memories(50)}


@app.post("/analyst/memory/sleep")
def memory_sleep(_: str = Depends(need(Perm.MEMORY))):
    out = memory.sleep()
    if out is None:
        raise HTTPException(503, "Memory engine unavailable")
    return out


# ======================= administrator =======================
def admin(authorization: str = Header(default="")) -> str:
    """Only an account with the administrator role. Analysts sign in the same way and do not get these."""
    email = analyst(authorization)
    if store.analyst_role(email) != "admin":
        raise HTTPException(403, "Administrator only")
    return email


@app.get("/admin/overview")
def admin_overview(_: str = Depends(admin)):
    return {"settings": store.settings(), "counts": store.counts(), "archive": retention.archive_files(), "backups": {"last": backup.last(), "copies": backup.copies(), "secret_set": bool(config.env("CHECKAM_SECRET")), "cloud": bool(storage.cloud_store())}, "last_retention": retention.last_run(),
            "engine": world.health(), "audit": store.admin_audit(20), "retention_preview": store.purge_preview(),
            "warnings": _host_problems}


class SettingsIn(BaseModel):
    check_keep_days: int | None = None
    archive_keep_days: int | None = None
    answer_keep_days: int | None = None
    alert_show_days: int | None = None


@app.post("/admin/settings")
def admin_settings(body: SettingsIn, who: str = Depends(admin)):
    changes = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        out = store.update_settings(changes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    store.admin_log(who, "settings", json.dumps(changes))
    return {"settings": out}


class RetentionIn(BaseModel):
    dry_run: bool = True


@app.post("/admin/retention")
def admin_retention(body: RetentionIn, who: str = Depends(admin)):
    """Run the cleanup now. Defaults to a dry run that only says what would happen."""
    out = retention.run(dry_run=body.dry_run, who=who)
    store.admin_log(who, "retention_dry_run" if body.dry_run else "retention_run", json.dumps({k: out.get(k) for k in ("checks_due", "deleted")}, default=str))
    return out


class DeleteCheckIn(BaseModel):
    check_id: str = Field(pattern=r"^C-[0-9a-f]{8,16}$")


class TestCheckIn(BaseModel):
    check_id: str = Field(pattern=r"^C-[0-9a-f]{8,16}$")
    test: bool = True


@app.post("/admin/checks/test")
def admin_test_check(body: TestCheckIn, who: str = Depends(admin)):
    """The team's own trial: left out of every public figure and of the evidence, but kept, so it can be counted again.
    Development phase only: with CHECKAM_PILOT=0 the switch is gone."""
    if not config.PILOT:
        raise HTTPException(404, "Not found")
    before = store.check_stats()
    n = store.mark_tests([body.check_id], body.test)
    if not n:
        raise HTTPException(404, "No check has that id")
    store.admin_log(who, "mark_test" if body.test else "unmark_test", body.check_id)
    retention.trial_switched(body.check_id, body.test)
    after = store.check_stats()
    return {"changed": n, "checks_before": before["total"], "checks_after": after["total"]}


@app.post("/admin/checks/delete")
def admin_delete_check(body: DeleteCheckIn, who: str = Depends(admin)):
    return retention.forget_check(body.check_id, who)


@app.get("/admin/alerts")
def admin_alerts(_: str = Depends(admin)):
    return {"alerts": store.all_alerts_for_admin(), "show_days": store.settings()["alert_show_days"]}


class RetractIn(BaseModel):
    reason: str = Field("", max_length=300)


@app.post("/admin/alerts/{alert_id}/retract")
def admin_retract(alert_id: str, body: RetractIn, who: str = Depends(admin)):
    if not store.retract_alert(alert_id, body.reason, who):
        raise HTTPException(404, "No such alert")
    store.admin_log(who, "retract_alert", f"{alert_id}: {body.reason}")
    return {"ok": True}


@app.post("/admin/alerts/{alert_id}/restore")
def admin_restore(alert_id: str, who: str = Depends(admin)):
    if not store.restore_alert(alert_id):
        raise HTTPException(404, "That alert is not retracted")
    store.admin_log(who, "restore_alert", alert_id)
    return {"ok": True}


class NewAnalyst(BaseModel):
    email: str = Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=1, max_length=80)
    org: str = Field("", max_length=80)
    password: str = Field(min_length=12, max_length=200)
    role: str = Field("analyst", pattern=r"^(analyst|operator|regulator)$")


@app.get("/admin/organisations")
def admin_organisations(_: str = Depends(admin)):
    """The choices the account form offers, so an organisation is picked from a list and never typed differently twice."""
    return {"operator": [{"key": k, "name": access.OPERATOR_NAMES[k]} for k in access.OPERATORS], "regulator": list(access.AUTHORITIES), "analyst": ["CheckAm"]}


@app.get("/admin/analysts")
def admin_analysts(_: str = Depends(admin)):
    return {"analysts": store.list_analysts()}


@app.post("/admin/analysts")
def admin_add_analyst(body: NewAnalyst, who: str = Depends(admin)):
    """New accounts are analysts. The administrator account comes only from the host's secrets."""
    if store.analyst_role(body.email):
        raise HTTPException(409, "That email already has an account")
    if body.role == "operator" and not access.valid_org("operator", body.org):
        raise HTTPException(400, "An operator account needs an operator as its organisation: MTN, Orange, Nexttel, Camtel or Other")
    if body.role == "regulator" and not body.org.strip():
        raise HTTPException(400, "An authority account needs the authority as its organisation, for example ANTIC")
    store.add_analyst(body.email, body.password, body.name.strip(), body.org.strip(), role=body.role)
    store.twofa_clear(body.email)
    store.admin_log(who, "add_" + body.role, body.email.lower())
    return {"ok": True, "setup_code": store.enrol_issue(body.email)}


class EnrolReset(BaseModel):
    email: str = Field(max_length=200)


@app.post("/admin/analysts/setup-code")
def admin_setup_code(body: EnrolReset, who: str = Depends(admin)):
    """A new set-up code for an account that lost its phone or never finished. The old phone stops working at once."""
    target = body.email.lower()
    if not store.analyst_role(target):
        raise HTTPException(404, "No such account")
    if store.analyst_role(target) == "admin" and target != who.lower():
        raise HTTPException(403, "An administrator account is reset only from its own host settings")
    store.twofa_clear(target)
    store.admin_log(who, "setup_code_issued", target)
    return {"ok": True, "setup_code": store.enrol_issue(target)}


TOKEN = r"^(\[(EMAIL|ACCOUNT|CARD|ID):[0-9a-f]{8}\]|\d{3}-[a-z]{6})$"
# why an administrator may open a sealed detail; anything else is not a reason to open it
PURPOSES = {"campaign": "Following an active scam campaign", "operator": "A written request from an operator's fraud team",
            "authority": "A written request from an authority or a court", "victim": "Helping a person who lost money to this scam"}
REVEALS_PER_DAY = 10
SHOW_SECONDS = 60


class VaultLookIn(BaseModel):
    token: str = Field(pattern=TOKEN)


class VaultIn(BaseModel):
    token: str = Field(pattern=TOKEN)
    purpose: str = Field(pattern=r"^(campaign|operator|authority|victim)$")
    reference: str = Field("", max_length=80, pattern=r"^[A-Za-z0-9 _./:#-]*$")
    reason: str = Field(min_length=15, max_length=300)


@app.post("/admin/vault/lookup")
def admin_vault_lookup(body: VaultLookIn, who: str = Depends(admin)):
    """Before anything is opened: is a value held under this token, which checks hold it and until when. Nothing secret is returned."""
    st = store.vault_status(body.token)
    store.admin_log(who, "vault_lookup", body.token + ("" if st["held"] else f" | {st['why']}"))
    return {**st, "opened_today": store.reveals_today(who), "per_day": REVEALS_PER_DAY, "purposes": PURPOSES}


@app.post("/admin/vault/reveal")
def admin_vault_reveal(body: VaultIn, who: str = Depends(admin)):
    """Break-glass: open what masking hid, for a stated purpose, a written reason and a reference when there is one. Each opening
    is its own entry in the administration log, the value is shown for a minute and never kept by the page, and a day allows
    a few openings only, so a mistake or a stolen session cannot empty the vault."""
    st = store.vault_status(body.token)
    if not st["held"]:
        store.admin_log(who, "vault_reveal", f"{body.token} | {body.purpose} | {body.reference or '-'} | {body.reason} | refused: {st['why']}")
        raise HTTPException(404, {"why": st["why"]})
    if store.reveals_today(who) >= REVEALS_PER_DAY:
        raise HTTPException(429, f"{REVEALS_PER_DAY} openings in a day is the limit. The next one is possible tomorrow.")
    r = store.vault_reveal(body.token)
    store.admin_log(who, "vault_reveal", f"{body.token} | {body.purpose} | {body.reference or '-'} | {body.reason}")
    value = "+237 " + r["value"] if r["kind"] == "NUMBER" else r["value"]
    return {"kind": r["kind"], "value": value, "show_seconds": SHOW_SECONDS, "kept_until": st["kept_until"], "checks": st["checks"]}


@app.post("/admin/analysts/reset-code")
def admin_reset_code(body: EnrolReset, who: str = Depends(admin)):
    """A one-time code for someone who forgot their password. Administrator accounts are not reset this way: their password is a host secret."""
    target = body.email.lower()
    role = store.analyst_role(target)
    if not role:
        raise HTTPException(404, "No such account")
    if role == "admin":
        raise HTTPException(403, "An administrator password is changed in the host settings")
    store.admin_log(who, "reset_code_issued", target)
    return {"ok": True, "reset_code": store.reset_issue(target), "valid_hours": 24}


class ResetIn(BaseModel):
    email: str = Field(max_length=200)
    reset_code: str = Field(max_length=40)
    new_password: str = Field(min_length=12, max_length=200)
    second_code: str = Field("", max_length=40)


@app.post("/auth/reset")
def reset_password(body: ResetIn):
    """Forgotten password. Needs the one-time code from the administrator and, when the account has an authenticator, a current code from
    it. Every failure gives the same answer so nothing says which part was wrong or whether the account exists. A new password ends every
    session of the account."""
    email = body.email.lower()
    _twofa_guard("reset:" + email)
    fail = HTTPException(401, "Those details are not right. Ask your administrator for a new reset code.")
    if not store.analyst_role(email) or store.analyst_role(email) == "admin" or not store.reset_ok(email, body.reset_code):
        raise fail
    row = store.twofa_get(email)
    if row and row["enrolled_at"]:
        if totp.is_recovery_code(body.second_code):
            if not store.twofa_use_recovery(email, totp.hash_code(body.second_code)):
                raise fail
        else:
            step = totp.verify(totp.unseal(row["secret_enc"]), body.second_code, row["last_step"])
            if step is None:
                raise fail
            store.twofa_step(email, step)
    store.update_analyst(email, None, None, body.new_password)
    store.reset_clear(email)
    store.admin_log(email, "password_reset", "")
    return {"ok": True}


class RemoveAnalyst(BaseModel):
    email: str = Field(max_length=200)


@app.post("/admin/analysts/delete")
def admin_remove_analyst(body: RemoveAnalyst, who: str = Depends(admin)):
    target = body.email.lower()
    if target == who.lower():
        raise HTTPException(400, "You cannot remove your own account")
    if store.analyst_role(target) == "admin":
        raise HTTPException(400, "The administrator account is removed from the host's secrets, not here")
    if not store.delete_analyst(target):
        raise HTTPException(404, "No such account")
    store.admin_log(who, "remove_analyst", target)
    return {"ok": True}


class UpdateAnalyst(BaseModel):
    email: str = Field(max_length=200)
    name: str | None = Field(None, min_length=1, max_length=80)
    org: str | None = Field(None, max_length=80)
    password: str | None = Field(None, min_length=12, max_length=200)


@app.post("/admin/analysts/update")
def admin_update_analyst(body: UpdateAnalyst, who: str = Depends(admin)):
    """Change a name, an organisation or a password (for example the old judge account's). The role never changes here, and a new
    organisation passes the same check as when the account was opened."""
    role = store.analyst_role(body.email)
    if role and body.org is not None and not access.valid_org(role, body.org):
        raise HTTPException(400, "An operator account needs an operator as its organisation: MTN, Orange, Nexttel, Camtel or Other"
                            if role == "operator" else "This account needs the name of its organisation")
    if not store.update_analyst(body.email, body.name, body.org, body.password):
        raise HTTPException(404, "No such account")
    store.admin_log(who, "update_analyst", body.email.lower() + (" (password changed)" if body.password else ""))
    return {"ok": True}


@app.post("/admin/backup")
def admin_backup(who: str = Depends(admin)):
    """One copy now, opened again to prove it."""
    try:
        out = backup.make()
    except Exception as e:
        raise HTTPException(500, f"The backup failed: {type(e).__name__}. Nothing was changed.")
    store.admin_log(who, "backup", out["name"])
    return out


@app.get("/admin/backup/{name}")
def admin_backup_file(name: str, who: str = Depends(admin)):
    f = backup.folder() / name
    if not backup.NAME.fullmatch(name) or not f.is_file():
        raise HTTPException(404, "No such backup")
    store.admin_log(who, "download_backup", name)
    return FileResponse(f, media_type="application/octet-stream", filename=name)  # locked: useless without CHECKAM_SECRET


@app.get("/admin/archive/{name}")
def admin_archive(name: str, who: str = Depends(admin)):
    if not re.fullmatch(r"checks-\d{4}-\d{2}\.jsonl\.gz|dataset-(contributions|decisions)-\d{4}\.jsonl\.gz", name):
        raise HTTPException(404, "No such archive")
    f = retention.archive_dir() / name
    if not f.is_file():
        raise HTTPException(404, "No such archive")
    store.admin_log(who, "download_archive", name)
    return FileResponse(f, media_type="application/gzip", filename=name)


@app.get("/alerts")
def public_alerts():
    return {"alerts": store.alerts(50, display=True), "public_key": ledger.public_key_b64()}


@app.get("/alerts/verify")
def verify_ledger():
    """Anyone can check the whole published chain: signatures, contents and order."""
    return {"chain": ledger.verify_chain(store.alerts(10_000, oldest_first=True)), "public_key": ledger.public_key_b64(), "algorithm": "Ed25519 over SHA-256 of canonical JSON"}


@app.get("/alerts/verify/{alert_id}")
def verify_alert(alert_id: str):
    a = next((x for x in store.alerts(10_000) if x["id"] == alert_id), None)
    if not a:
        raise HTTPException(404, "No such alert")
    return {"alert": a, **ledger.verify(a), "public_key": ledger.public_key_b64()}


@app.post("/telegram/{secret}")
def telegram_webhook(secret: str, update: dict, x_telegram_bot_api_secret_token: str = Header(default="")):
    # two checks: the secret path and the header Telegram sends back, both set when the webhook is registered
    if not telegram.enabled() or not hmac.compare_digest(secret, telegram.SECRET) or not hmac.compare_digest(x_telegram_bot_api_secret_token, telegram.SECRET):
        raise HTTPException(404)
    telegram.handle(update)
    return {"ok": True}


@app.get("/health/channels")
def health_channels():
    """Which optional channels are switched on. A channel with missing settings is off, and this says so."""
    return {"whatsapp": whatsapp.status(), "telegram": "on" if telegram.enabled() else "off"}


@app.get("/whatsapp/webhook")
def whatsapp_verify(request: Request):
    """Meta's one-time handshake when the webhook is registered: echo hub.challenge if the verify token is ours."""
    q = request.query_params
    if not whatsapp.enabled() or q.get("hub.mode") != "subscribe" or not hmac.compare_digest(q.get("hub.verify_token", ""), whatsapp.verify_token()):
        raise HTTPException(403)
    return Response(q.get("hub.challenge", ""), media_type="text/plain")


@app.post("/whatsapp/webhook")
async def whatsapp_webhook(request: Request, background: BackgroundTasks, x_hub_signature_256: str = Header(default="")):
    raw = await request.body()
    if not whatsapp.enabled():
        raise HTTPException(404)
    if not whatsapp.verify_signature(raw, x_hub_signature_256):
        raise HTTPException(403, "Bad signature")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Not JSON")
    # Meta wants the 200 at once and sends the delivery again if it waits; a check takes seconds and, run here, would
    # also hold the whole server while it reads. It runs after the answer, in the worker threads
    background.add_task(whatsapp.handle, payload if isinstance(payload, dict) else {})
    return {"ok": True}


# ======================= merchant and fintech risk API =======================
@app.post("/api/v1/risk")
def risk_api(body: merchant.RiskIn, x_api_key: str = Header(default="")):
    """One answer for a shop, a wallet or a bank: low, medium, high or unknown, with reasons, evidence ids and an Ed25519 signature."""
    status, out, headers = merchant.serve(x_api_key, body)
    return JSONResponse(out, status_code=status, headers={"Cache-Control": "no-store", **headers})


class NewApiClient(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    per_minute: int = Field(merchant.DEFAULT_PER_MINUTE, ge=1, le=1000)


@app.get("/admin/api-clients")
def admin_api_clients(_: str = Depends(admin)):
    return {"clients": merchant.clients()}


@app.post("/admin/api-clients")
def admin_new_api_client(body: NewApiClient, who: str = Depends(admin)):
    """A new key for the risk API. It is in this answer once; only its hash is kept."""
    out = merchant.create(body.name, who, body.per_minute)
    store.admin_log(who, "add_api_client", f"{out['id']} {out['name']}")
    return out


@app.post("/admin/api-clients/{client_id}/revoke")
def admin_revoke_api_client(client_id: str, who: str = Depends(admin)):
    if not re.fullmatch(r"K-[0-9a-f]{10}", client_id) or not merchant.revoke(client_id):
        raise HTTPException(404, "No such API client")
    store.admin_log(who, "revoke_api_client", client_id)
    return {"ok": True}


class Match(BaseModel):
    text: str = Field(max_length=4000)


@app.get("/receipts/{rid}")
def receipt(rid: str):
    """Is this CheckAm answer real? Anyone can ask; the answer says only the verdict, the kind of scam and when."""
    r = store.get_receipt(rid) if re.fullmatch(r"C-[0-9a-f]{8,16}", rid) else None
    if not r:
        raise HTTPException(404, "No CheckAm answer has this number")
    return {"receipt": {k: r[k] for k in ("id", "created", "verdict", "confidence", "scheme")}, "measured": accuracy.measured(r["verdict"]), **ledger.verify_receipt(r),
            "public_key": ledger.public_key_b64()}


@app.post("/receipts/{rid}/match")
def receipt_match(rid: str, body: Match):
    """Paste the message you were shown: is it the one CheckAm checked?"""
    r = store.get_receipt(rid) if re.fullmatch(r"C-[0-9a-f]{8,16}", rid) else None
    if not r:
        raise HTTPException(404, "No CheckAm answer has this number")
    return {"same_message": ledger.text_fingerprint(body.text) == r["text_sha256"]}


@app.get("/traces/{run_id}")
def get_trace(run_id: str, authorization: str = Header(default="")):
    """The steps of one run. Everyone sees what happened and how long it took; analysts, signed in, see every detail."""
    p = config.LOG_DIR / f"trace-{run_id}.jsonl"
    if not run_id.isalnum() or not p.exists():
        raise HTTPException(404, "No such run")
    lines = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines()]
    who = store.read_token(authorization.removeprefix("Bearer ").strip())
    row = store.analyst_public(who) if who else None
    if not row or row["role"] not in ("admin", "analyst"):
        lines = [public_line(x) for x in lines]
    return {"run_id": run_id, "lines": lines}


LEGAL_PARTS = {"privacy": 7, "terms": 9}   # sections per page, the same count the site's own components show
I18N = config.ROOT / "web" / "src" / "i18n"

def legal_html(name: str, lang: str) -> str:
    """The policy text itself, from the site's own strings, so a reader without JavaScript sees the same words the app shows."""
    import html as _html
    words = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))
    r = _retention_words()
    vals = {"keep": r["keep_months"], "archive": r["archive_months"], "years": round(r["archive_months"] / 12)}
    fill = lambda s: re.sub(r"\{(\w+)\}", lambda m: str(vals.get(m.group(1), "")), s)
    esc = lambda s: _html.escape(s, quote=False)
    parts = []
    for n in range(1, LEGAL_PARTS[name] + 1):
        key = "privacy_p4_none" if name == "privacy" and n == 4 and not r["archive_months"] else f"{name}_p{n}"
        parts.append(f"<h2>{esc(words[f'{name}_h{n}'])}</h2><p>{esc(fill(words[key]))}</p>")
    return (f'<main style="max-width:40rem;margin:0 auto;padding:24px;font-family:system-ui,sans-serif">'
            f"<h1>{esc(words[f'{name}_title'])}</h1><p>{esc(words[f'{name}_intro'])}</p>{''.join(parts)}"
            f'<p><a href="/">{esc(words["privacy_back"])}</a></p></main>')


WEB = config.ROOT / "web" / "dist"
if WEB.exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    ROOT_WEB = WEB.resolve()

    VERDICT_WORDS = {
        "en": {"scam": "Scam", "suspicious": "Be careful", "looks_genuine": "Looks genuine", "cant_tell": "Needs a closer look"},
        "fr": {"scam": "Arnaque", "suspicious": "Attention", "looks_genuine": "Semble authentique", "cant_tell": "À vérifier de plus près"},
    }

    def _share_page(rid: str, request: Request):
        """The app page with this answer's verdict in the link preview (WhatsApp, Telegram, Facebook read these tags)."""
        import html as _html
        from . import advice
        page = (WEB / "index.html").read_text(encoding="utf-8")
        rec = store.get_receipt(rid) if re.fullmatch(r"C-[0-9a-f]{8,16}", rid) else None
        if not rec:
            return HTMLResponse(page)
        fr = request.headers.get("accept-language", "").lower().startswith("fr")
        lang = "fr" if fr else "en"
        word = VERDICT_WORDS[lang].get(rec.get("verdict"), "CheckAm")
        kind = advice.label(rec.get("scheme"), lang) if rec.get("scheme") and rec.get("verdict") in ("scam", "suspicious") else ""
        title = f"CheckAm : {word}" if fr else f"CheckAm: {word}"
        desc = ((f"CheckAm a trouvé : {kind}. " if kind else "") + "Ouvrez pour voir la réponse signée.") if fr else ((f"CheckAm found {kind}. " if kind else "") + "Open to see the signed answer.")
        t, d = _html.escape(title, quote=True), _html.escape(desc, quote=True)
        if fr:
            page = page.replace('<html lang="en">', '<html lang="fr">', 1)
        page = re.sub(r"<title>.*?</title>", f"<title>{t}</title>", page, count=1, flags=re.S)
        page = re.sub(r'(<meta property="og:title" content=")[^"]*(")', lambda m: m.group(1) + t + m.group(2), page, count=1)
        page = re.sub(r'(<meta property="og:description" content=")[^"]*(")', lambda m: m.group(1) + d + m.group(2), page, count=1)
        page = re.sub(r'(<meta name="description" content=")[^"]*(")', lambda m: m.group(1) + d + m.group(2), page, count=1)
        page = re.sub(r'(<meta property="og:url" content=")[^"]*(")', lambda m: m.group(1) + _html.escape(f"https://checkam.me/v/{rid}", quote=True) + m.group(2), page, count=1)
        return HTMLResponse(page, headers={"Cache-Control": "no-store"})

    # the pages of the public site; any other path still opens the app but answers 404 to a search engine
    PUBLIC_PAGES = ("", "privacy", "terms", "pay", "call", "paid", "library")
    def _legal_page(name: str, request: Request):
        """Privacy and terms arrive with their text in the HTML. Meta's app review, search engines and link previews
        read the page without running JavaScript, and an empty app shell is not a readable policy."""
        lang = "fr" if request.headers.get("accept-language", "").lower().startswith("fr") else "en"
        page = (WEB / "index.html").read_text(encoding="utf-8")
        page = re.sub(r'<div id="root">.*?</main>\s*</div>', lambda m: f'<div id="root">{legal_html(name, lang)}</div>', page, count=1, flags=re.S)
        if lang == "fr":
            page = page.replace('<html lang="en">', '<html lang="fr">', 1)
        title = json.loads((I18N / f"{lang}.json").read_text(encoding="utf-8"))[f"{name}_title"]
        page = re.sub(r"<title>.*?</title>", lambda m: f"<title>{title} · CheckAm</title>", page, count=1, flags=re.S)
        return HTMLResponse(page)

    @app.get("/.well-known/security.txt", include_in_schema=False)
    def security_txt():
        """Where to report a weakness (RFC 9116). The date moves with the calendar, so it never goes stale."""
        until = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() + 180 * 86400))
        return Response(f"Contact: mailto:groundtruth.cm@gmail.com\nExpires: {until}\nPreferred-Languages: en, fr\nCanonical: https://checkam.me/.well-known/security.txt\n"
                        "Policy: https://github.com/kadian-arch/checkam/blob/main/SECURITY.md\n", media_type="text/plain")

    # HEAD as well as GET: link checkers (Meta's app review among them) ask HEAD first and read 405 as a broken URL
    @app.api_route("/{path:path}", methods=["GET", "HEAD"])
    def spa(path: str, request: Request):
        if path in ("docs", "redoc", "openapi.json") and not _docs:
            raise HTTPException(404, "Not found")
        # only files inside the built web folder; anything else ("../.env" included) gets the app page
        f = (WEB / path).resolve()
        inside = f == ROOT_WEB or ROOT_WEB in f.parents
        if path and inside and f.is_file():
            return FileResponse(f)
        if "." in path.rsplit("/", 1)[-1]:
            raise HTTPException(404, "Not found")  # a missing file is not the app page
        if path.startswith("v/"):
            r = _share_page(path[2:], request)
            r.headers["X-Robots-Tag"] = "noindex"   # a private answer is shared by link, never listed
            return r
        if path.startswith("analyst"):
            return FileResponse(WEB / "index.html", headers={"X-Robots-Tag": "noindex"})
        if path.rstrip("/") not in PUBLIC_PAGES:
            return FileResponse(WEB / "index.html", status_code=404)   # the app still opens, but a search engine is told the page does not exist
        if path.rstrip("/") in LEGAL_PARTS:
            return _legal_page(path.rstrip("/"), request)
        return FileResponse(WEB / "index.html")
