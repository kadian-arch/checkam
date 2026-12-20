"""Analyst side: campaigns from the world model, investigated with evidence from Zetaris."""
import json

from . import advice, config, store
from .adapters import nvidia, world
from .adapters.data import data
from .trace import Trace

DB = config.ZETARIS_DB


def _split(member: str) -> tuple[str, str]:
    _, source, ext = member.split(":", 2)
    return source, ext


def graded(c: dict) -> dict:
    """What the desk is told about one group: its grade and the facts the grade rests on (engines/world-model/src/campaigns.ts)."""
    kinds = c.get("kinds", {})
    return {"id": c["id"], "size": len(c["members"]), "kinds": kinds, "numbers": c["numbers"], "scam_types": c["scamTypes"],
            "brands": c["brands"], "first_seen": c["firstSeenAt"], "last_seen": c["lastSeenAt"],
            "citizen_checks": kinds.get("check", 0), "review_pairs": len(c["review"]),
            "tier": c.get("tier", "watch"), "sightings": c.get("sightings", len(c["members"])), "days": c.get("days", 1),
            "sources": c.get("sourceKinds", sorted(kinds)), "fingerprints": c.get("fingerprints", []),
            "signals": sorted({l["why"].split(" ")[0] + " " + l["why"].split(" ")[1] for l in c["links"]})}


def overview() -> dict:
    """Confirmed campaigns first, then likely ones. Groups on watch are counted, not listed: they are not campaigns yet."""
    trace = Trace(echo=False)
    rows = [graded(c) for c in world.campaigns(trace, agent="Planner")]
    out = [c for c in rows if c["tier"] != "watch"]
    out.sort(key=lambda c: (c["tier"] != "confirmed", -c["sightings"], -c["citizen_checks"]))
    return {"campaigns": out, "watching": len(rows) - len(out), "run_id": trace.run_id, "checks": store.check_stats()}


# the sentences CheckAm writes itself when no model answers, and the actions it always recommends
WORDS = {
    "en": {"name": "Campaign {n}", "summary": "{n} records linked by {links}.", "limits": "Linked records show a shared signal, not proof of one person behind them.",
           "ask": "Ask operators to review number {n}", "publish": "Publish the public alert below in English and French",
           "wait": "Hold the public alert until the campaign is confirmed: seen 3 separate times on 2 or more days"},
    "fr": {"name": "Campagne {n}", "summary": "{n} éléments reliés par : {links}.", "limits": "Des éléments reliés montrent un signal commun, pas la preuve qu'une seule personne est derrière.",
           "ask": "Demander aux opérateurs d'examiner le numéro {n}", "publish": "Publier l'alerte ci-dessous en français et en anglais",
           "wait": "Attendre que la campagne soit confirmée avant l'alerte publique : vue 3 fois séparément sur 2 jours ou plus"},
}


def investigate(campaign_id: str | None, lang: str = "en") -> dict:
    """lang is the language of the analyst's own page; the public alert is always drafted in both."""
    say = WORDS[lang if lang in WORDS else "en"]
    trace = Trace()
    camps = world.campaigns(trace, agent="Planner")
    if not camps:
        return {"error": "no campaigns yet", "run_id": trace.run_id}
    camp = next((c for c in camps if c["id"] == campaign_id), None) if campaign_id else max([c for c in camps if c.get("tier") != "watch"] or camps, key=lambda c: c.get("sightings", len(c["members"])))
    if not camp:
        return {"error": f"unknown campaign {campaign_id}", "run_id": trace.run_id}
    trace.log("Planner", "plan", input=camp["id"], output={"members": len(camp["members"]), "tools": ["members", "number_stats", "verify_links", "write_dossier"]}, target="Investigator")

    by_src: dict[str, list[str]] = {}
    for m in camp["members"]:
        s, e = _split(m)
        by_src.setdefault(s, []).append(e)
    ids = by_src.get(world.SOURCE, [])
    q = ",".join("'" + i.replace("'", "") + "'" for i in ids) or "''"
    reps = data().sql(f"SELECT id, message_text, call_description, scam_types, region, amount_lost_fcfa, channel FROM {DB}.reports WHERE id IN ({q})", trace, why="campaign reports")
    alr = data().sql(f"SELECT id, title, summary, source, source_url, date_published, impersonated FROM {DB}.public_alerts WHERE id IN ({q})", trace, why="campaign alerts")
    checks = store.cases_by_id(by_src.get(world.CHECKS, []))  # the members themselves; a trial has already left the graph
    members = ([{"kind": "report", "id": r["id"], "text": (r["message_text"] or r["call_description"] or "")[:300], "region": r["region"],
                 "lost_fcfa": r["amount_lost_fcfa"], "scam_types": r["scam_types"]} for r in reps] +
               [{"kind": "alert", "id": a["id"], "text": a["title"], "outlet": a["source"], "url": a["source_url"], "date": a["date_published"],
                 "impersonated": a["impersonated"]} for a in alr] +
               [{"kind": "check", "id": c["id"], "text": c["masked_text"][:300], "date": c["created"][:10], "verdict": c["verdict"]} for c in checks])
    trace.log("Investigator", "members", output=f"{len(reps)} reports, {len(alr)} alerts, {len(checks)} citizen checks", target="Critic", sponsor="zetaris")

    num_stats = []
    for n in camp["numbers"][:6]:
        r = data().sql(f"SELECT phone_id, times_reported, times_in_alerts, top_scam_types, first_seen FROM {DB}.scam_numbers WHERE phone_id = '{n.replace(chr(39), '')}'", trace, why=f"history of {n}")
        num_stats.append(r[0] if r else {"phone_id": n, "times_reported": 0, "note": "only in citizen checks"})

    # Critic: every membership must rest on a link with a reason
    known = {m for l in camp["links"] for m in (l["a"], l["b"])}
    unsupported = [m for m in camp["members"] if m not in known]
    trace.log("Critic", "verify_links", input=f"{len(camp['links'])} links", output="all members supported" if not unsupported else f"unsupported: {unsupported}",
              status="ok" if not unsupported else "rejected", target="Reporter")
    review = [{"a": l["a"].split(":")[-1], "b": l["b"].split(":")[-1], "why": l["why"]} for l in camp["review"]]

    lost = sum(int(m.get("lost_fcfa") or 0) for m in members if m["kind"] == "report")
    g = graded(camp)
    facts = {"members": len(camp["members"]), "reports": len(reps), "alerts": len(alr), "citizen_checks": len(checks),
             "grade": g["tier"], "separate_sightings": g["sightings"], "days_seen": g["days"], "fingerprints": g["fingerprints"],
             "numbers": camp["numbers"], "kinds_of_scam_en": advice.tag_names(camp["scamTypes"], "en"),
             "kinds_of_scam_fr": advice.tag_names(camp["scamTypes"], "fr"), "brands": camp["brands"],
             "first_seen": camp["firstSeenAt"][:10], "last_seen": camp["lastSeenAt"][:10], "reported_loss_fcfa": lost,
             "links": sorted({l["why"] for l in camp["links"]}), "examples": [m["text"][:160] for m in members[:4]]}
    llm = nvidia.chat_json([
        {"role": "system", "content": "You write a fraud-analyst dossier for Cameroon. Use ONLY the facts given; every sentence must trace to them. Reply with JSON only."},
        {"role": "user", "content": json.dumps(facts, ensure_ascii=False) +
         "\nReturn {\"name\": short campaign name, \"summary\": 2-3 sentences, \"how_it_works\": 1-2 sentences, \"limitations\": 1 sentence, "
         "\"alert_title\": max 10 words, \"alert_title_fr\": the same title in French, \"alert_en\": max 60 words for the public, \"alert_fr\": same in French}"
         "\nThe public alert is for ordinary people: name at most the two main kinds of scam, in the words given in kinds_of_scam_en and kinds_of_scam_fr, "
         "never a code-like label. Write the French as natural French, not a word-for-word translation." +
         ("\nWrite name, summary, how_it_works and limitations in natural French." if lang == "fr" else "")},
    ], model=config.MODEL_REASON, trace=trace, agent="Reporter", action="write_dossier", max_tokens=900)
    d = llm or {}
    name = d.get("name") or say["name"].format(n=camp["id"][-6:])
    alert_en = d.get("alert_en") or (f"Warning: {len(camp['members'])} linked scam reports. " +
                                     (f"Numbers {', '.join(camp['numbers'][:3])} are involved. " if camp["numbers"] else "") +
                                     "Never send money or a code to a number in a message. Check with your operator first.")
    dossier = {
        "run_id": trace.run_id, "campaign_id": camp["id"], "name": name,
        "summary": d.get("summary") or say["summary"].format(n=len(camp["members"]), links=", ".join(facts["links"][:2])),
        "how_it_works": d.get("how_it_works", ""), "limitations": d.get("limitations") or say["limits"],
        "tier": g["tier"], "sightings": g["sightings"], "days": g["days"], "sources": g["sources"], "fingerprints": g["fingerprints"],
        "facts": facts, "members": members, "numbers": num_stats, "links": camp["links"], "review": review,
        "recommended_actions": ([say["ask"].format(n=n) for n in camp["numbers"][:3]] + [say["publish"] if g["tier"] == "confirmed" else say["wait"]]),
        "alert": {"title": d.get("alert_title") or name, "title_fr": d.get("alert_title_fr", ""), "body_en": alert_en, "body_fr": d.get("alert_fr", ""),
                  "numbers": camp["numbers"][:5]},
    }
    trace.log("Reporter", "dossier", output={"name": name, "members": len(members)}, sponsor="nvidia" if llm else "none")
    dossier["trace"] = trace.lines
    return dossier
