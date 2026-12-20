// Campaign clustering over the world model (spec section 4.3, stream-cluster aggregate).
// Coarse bucket: observations that share a signature entity (phone number code, link)
// belong together. Refine: wording similarity (embedding cosine, or shingle Jaccard when
// there are no embeddings). Union-find collapses the buckets into campaigns.
//
// A campaign is a claim made to operators and authorities, so a group is graded before it is shown:
//   * only a fingerprint links two records: a number, or a site of the scammer's own. A host anyone can post on
//     (WhatsApp, Telegram, Facebook, a link shortener) and a signature found in a large share of all records are not;
//   * wording links only records that tell the same kind of scam, so one loose overlap cannot chain two schemes;
//   * a sighting is counted once: the same message from the same place on the same day is one person checking twice,
//     or one story told twice, never two victims;
//   * confirmed = 3 or more separate sightings on 2 or more days, with a fingerprint or two kinds of source;
//     likely    = 2 or more separate sightings with a fingerprint or two kinds of source, or 3 or more on wording alone;
//     watch     = anything less. It is kept for the desk to follow, never presented as a campaign.

import { createHash } from "node:crypto";
import { decide, type Entity, type WorldModel } from "./index.js";

export const SIGNATURE_TYPES = ["number", "link"];
export const SHINGLE_JACCARD = 0.5;
export const SAME_MESSAGE = 0.9;
// records filed as not a scam, or as not decidable, never seed or join a campaign
export const SET_ASIDE = new Set(["genuine", "unclear"]);
// hosts that carry anyone's content: two messages sharing one say nothing about who sent them
export const SHARED_HOSTS =
  /(^|\.)(bit\.ly|tinyurl\.com|cutt\.ly|is\.gd|t\.co|goo\.gl|rebrand\.ly|shorturl\.at|tiny\.cc|wa\.me|whatsapp\.com|t\.me|telegram\.me|telegram\.org|facebook\.com|fb\.com|fb\.me|messenger\.com|instagram\.com|tiktok\.com|youtube\.com|youtu\.be|google\.com|forms\.gle|play\.google\.com|apps\.apple\.com|linktr\.ee|x\.com|twitter\.com|linkedin\.com|gmail\.com|yahoo\.com|yahoo\.fr|outlook\.com|hotmail\.com)$/i;
// a signature in more records than this is a common one (a well-known hotline, a news site), not a fingerprint
export const HUB_MIN = 25;
export const HUB_SHARE = 0.05;

export type Tier = "confirmed" | "likely" | "watch";
export type Link = { a: string; b: string; why: string; score: number; band: "auto-merge" | "review" };

export type Campaign = {
  id: string;
  members: string[];
  links: Link[];
  review: Link[];
  numbers: string[];
  links_: string[];
  brands: string[];
  scamTypes: string[];
  firstSeenAt: string;
  lastSeenAt: string;
  kinds: Record<string, number>;
  tier: Tier;
  sightings: number;
  days: number;
  sourceKinds: string[];
  fingerprints: string[];
};

const sha = (s: string) => createHash("sha256").update(s).digest("hex");

function cosine(a: number[], b: number[]): number {
  let dot = 0, na = 0, nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  return na && nb ? dot / Math.sqrt(na * nb) : 0;
}

export function shingles(text: string, k = 5): Set<string> {
  const t = text
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\[[a-z_]+(:[^\]]*)?\]/g, " ")
    .replace(/\d+/g, "#")
    .replace(/[^a-z#]+/g, " ")
    .trim();
  const out = new Set<string>();
  for (let i = 0; i + k <= t.length; i++) out.add(t.slice(i, i + k));
  return out;
}

function jaccard(a: Set<string>, b: Set<string>): number {
  if (!a.size || !b.size) return 0;
  let inter = 0;
  for (const x of a) if (b.has(x)) inter++;
  return inter / (a.size + b.size - inter);
}

class UnionFind {
  private p = new Map<string, string>();
  find(x: string): string {
    if (!this.p.has(x)) this.p.set(x, x);
    let r = x;
    while (this.p.get(r) !== r) r = this.p.get(r)!;
    this.p.set(x, r);
    return r;
  }
  union(a: string, b: string): void {
    const ra = this.find(a), rb = this.find(b);
    if (ra !== rb) this.p.set(ra < rb ? rb : ra, ra < rb ? ra : rb);
  }
}

function textOf(o: Entity): string {
  const a = o.attrs as Record<string, any>;
  return [a.text, a.example].filter(Boolean).join(" ");
}

const kindOf = (o: Entity) => String((o.attrs as any).kind ?? "other");
const dayOf = (o: Entity) => String((o.attrs as any).at ?? o.firstSeenAt).slice(0, 10);

/** Is this signature a fingerprint of the sender, or something many unrelated messages carry? */
export function isFingerprint(sig: Entity, sharedBy: number, total: number): boolean {
  if (sig.type === "link" && SHARED_HOSTS.test(String(sig.name ?? ""))) return false;
  return sharedBy <= Math.max(HUB_MIN, HUB_SHARE * total);
}

/** Separate sightings in a group: the same message from the same kind of source on the same day counts once. */
export function sightings(ents: Entity[], sh: Map<string, Set<string>>): Entity[][] {
  const groups: Entity[][] = [];
  for (const e of [...ents].sort((a, b) => dayOf(a).localeCompare(dayOf(b)))) {
    const g = groups.find((g) => kindOf(g[0]) === kindOf(e) && dayOf(g[0]) === dayOf(e) && jaccard(sh.get(g[0].id)!, sh.get(e.id)!) >= SAME_MESSAGE);
    if (g) g.push(e);
    else groups.push([e]);
  }
  return groups;
}

export function grade(seen: number, days: number, fingerprint: boolean, sourceKinds: number): Tier {
  const backed = fingerprint || sourceKinds >= 2;
  if (seen >= 3 && days >= 2 && backed) return "confirmed";
  if ((seen >= 2 && backed) || seen >= 3) return "likely";
  return "watch";
}

export function campaigns(world: WorldModel, opts: { minWords?: number } = {}): Campaign[] {
  const minWords = opts.minWords ?? 8;
  const graph = world.view("graph");
  const counts = (o: Entity) => !SET_ASIDE.has(kindOf(o));
  const obs = world.entities("observation").filter(counts);
  const uf = new UnionFind();
  const links: Link[] = [];
  const review: Link[] = [];
  const types = new Map(obs.map((o) => [o.id, new Set(graph.neighborsOf(o.id, { via: "mentions" }).filter((e) => e.type === "scam_type").map((e) => e.name ?? e.id))]));

  // coarse bucket: shared fingerprints
  for (const sig of world.entities().filter((e) => SIGNATURE_TYPES.includes(e.type))) {
    const members = graph.neighborsOf(sig.id, { via: "mentions", direction: "in" }).filter((m) => m.type === "observation" && counts(m));
    if (members.length < 2 || !isFingerprint(sig, members.length, obs.length)) continue;
    for (let i = 1; i < members.length; i++) {
      uf.union(members[0].id, members[i].id);
      links.push({ a: members[0].id, b: members[i].id, why: `same ${sig.type} ${sig.name}`, score: 1, band: "auto-merge" });
    }
  }

  // refine: wording similarity, only between records that tell the same kind of scam
  const sh = new Map(obs.map((o) => [o.id, shingles(textOf(o))]));
  const words = (o: Entity) => textOf(o).split(/\s+/).filter(Boolean).length;
  const sameKind = (a: Entity, b: Entity) => {
    const ta = types.get(a.id)!, tb = types.get(b.id)!;
    return !ta.size || !tb.size || [...ta].some((t) => tb.has(t));
  };
  for (let i = 0; i < obs.length; i++) {
    for (let j = i + 1; j < obs.length; j++) {
      const a = obs[i], b = obs[j];
      if (words(a) < minWords || words(b) < minWords || !sameKind(a, b)) continue;
      const ea = (a.attrs as any).embedding as number[] | undefined;
      const eb = (b.attrs as any).embedding as number[] | undefined;
      // spec 4.3: co-cluster when overlap Jaccard >= 0.5 OR embedding cosine >= 0.85 (0.82 goes to review)
      const lex = jaccard(sh.get(a.id)!, sh.get(b.id)!);
      const cos = ea && eb && ea.length === eb.length ? cosine(ea, eb) : 0;
      let score: number, band: ReturnType<typeof decide>, why: string;
      if (lex >= SHINGLE_JACCARD) {
        score = lex;
        band = "auto-merge";
        why = `wording overlap ${lex.toFixed(3)}`;
      } else {
        score = cos;
        band = decide(cos);
        why = `meaning similarity ${cos.toFixed(3)} (Nemotron embeddings)`;
      }
      if (band === "auto-merge") {
        uf.union(a.id, b.id);
        links.push({ a: a.id, b: b.id, why, score, band });
      } else if (band === "review") {
        review.push({ a: a.id, b: b.id, why, score, band });
      }
    }
  }

  const groups = new Map<string, string[]>();
  for (const o of obs) {
    const r = uf.find(o.id);
    groups.set(r, [...(groups.get(r) ?? []), o.id]);
  }

  const out: Campaign[] = [];
  for (const members of groups.values()) {
    if (members.length < 2) continue;
    members.sort();
    const set = new Set(members);
    const mentioned = members.flatMap((m) => graph.neighborsOf(m, { via: "mentions" }));
    const names = (t: string) => [...new Set(mentioned.filter((e) => e.type === t).map((e) => e.name ?? e.id))].sort();
    const ents = members.map((m) => world.entity(m)!);
    const ats = ents.map((e) => String((e.attrs as any).at ?? e.firstSeenAt)).sort();
    const kinds: Record<string, number> = {};
    for (const e of ents) kinds[kindOf(e)] = (kinds[kindOf(e)] ?? 0) + 1;
    const own = links.filter((l) => set.has(l.a) && set.has(l.b));
    const fingerprints = [...new Set(own.filter((l) => l.why.startsWith("same ")).map((l) => l.why.slice(5)))].sort();
    const seen = sightings(ents, sh);
    const sourceKinds = Object.keys(kinds).sort();
    out.push({
      id: `cmp_${sha(members[0]).slice(0, 12)}`,
      members,
      links: own,
      review: review.filter((l) => set.has(l.a) || set.has(l.b)),
      numbers: names("number"),
      links_: names("link"),
      brands: names("brand"),
      scamTypes: names("scam_type"),
      firstSeenAt: ats[0],
      lastSeenAt: ats[ats.length - 1],
      kinds,
      tier: grade(seen.length, new Set(ents.map(dayOf)).size, fingerprints.length > 0, sourceKinds.length),
      sightings: seen.length,
      days: new Set(ents.map(dayOf)).size,
      sourceKinds,
      fingerprints,
    });
  }
  const rank: Record<Tier, number> = { confirmed: 0, likely: 1, watch: 2 };
  return out.sort((a, b) => rank[a.tier] - rank[b.tier] || b.sightings - a.sightings || a.id.localeCompare(b.id));
}

// Context builder (spec section 8.2): what the world knows that is relevant to one observation.
export function contextFor(world: WorldModel, observationId: string, all?: Campaign[]) {
  const camp = (all ?? campaigns(world)).find((c) => c.members.includes(observationId));
  const graph = world.view("graph");
  const mentioned = graph.neighborsOf(observationId, { via: "mentions" });
  const alsoSeen = mentioned
    .filter((e) => SIGNATURE_TYPES.includes(e.type))
    .map((e) => ({
      entity: { type: e.type, name: e.name },
      seenIn: graph.neighborsOf(e.id, { via: "mentions", direction: "in" }).filter((o) => o.id !== observationId).map((o) => o.id),
    }));
  return { observationId, campaign: camp ?? null, mentioned: mentioned.map((e) => ({ type: e.type, name: e.name })), alsoSeen };
}
