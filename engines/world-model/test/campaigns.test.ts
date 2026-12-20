import { test } from "node:test";
import assert from "node:assert/strict";
import { WorldModel } from "../src/index.js";
import { campaigns, grade } from "../src/campaigns.js";

type E = { type: string; name: string };
const obs = (id: string, at: string, text: string, entities: E[], kind = "check", source = "checkam-check") => ({
  externalId: id, text, at, kind, entities, source: { kind: source, at },
});
const BLOCKED = "Your mobile money account is blocked, send the code you received to unlock it today or lose your balance";
const PRIZE = "Congratulations you won a phone in the anniversary promotion, pay the delivery fee first to receive your prize";

test("the same message checked twice the same day is one sighting, never a campaign", async () => {
  const w = new WorldModel();
  await w.ingest([
    obs("C-1", "2026-12-01T10:00:00Z", BLOCKED, [{ type: "number", name: "655-aaaaaa" }]),
    obs("C-2", "2026-12-01T10:05:00Z", BLOCKED, [{ type: "number", name: "655-aaaaaa" }]),
  ]);
  const [c] = campaigns(w);
  assert.equal(c.sightings, 1);
  assert.equal(c.tier, "watch");
});

test("a scammer's number seen on three days is a confirmed campaign, with the number as its reason", async () => {
  const w = new WorldModel();
  await w.ingest(["01", "04", "09"].map((d, i) => obs(`C-${i}`, `2026-12-${d}T10:00:00Z`, BLOCKED + " ".repeat(i), [{ type: "number", name: "655-bbbbbb" }])));
  const [c] = campaigns(w);
  assert.equal(c.tier, "confirmed");
  assert.equal(c.sightings, 3);
  assert.deepEqual(c.fingerprints, ["number 655-bbbbbb"]);
});

test("a host anyone can post on links nothing", async () => {
  const w = new WorldModel();
  await w.ingest([
    obs("C-a", "2026-12-01T10:00:00Z", "Join my group for daily football predictions and fixed odds now", [{ type: "link", name: "chat.whatsapp.com" }]),
    obs("C-b", "2026-12-05T10:00:00Z", "Your parcel is waiting at the depot, confirm your address to receive it", [{ type: "link", name: "chat.whatsapp.com" }]),
  ]);
  assert.equal(campaigns(w).length, 0);
});

test("wording alone does not join two different kinds of scam", async () => {
  const w = new WorldModel();
  const shared = "Dear customer this is an important message from your operator please act quickly ";
  await w.ingest([
    obs("C-x", "2026-12-01T10:00:00Z", shared + "your account is blocked", [{ type: "scam_type", name: "account_blocked" }]),
    obs("C-y", "2026-12-03T10:00:00Z", shared + "you won a prize", [{ type: "scam_type", name: "fake_prize" }]),
  ]);
  assert.equal(campaigns(w).length, 0);
});

test("records set aside as genuine or undecided never join", async () => {
  const w = new WorldModel();
  await w.ingest([
    obs("C-g", "2026-12-01T10:00:00Z", PRIZE, [{ type: "number", name: "677-cccccc" }], "genuine"),
    obs("C-u", "2026-12-02T10:00:00Z", PRIZE, [{ type: "number", name: "677-cccccc" }], "unclear"),
    obs("C-s", "2026-12-03T10:00:00Z", PRIZE, [{ type: "number", name: "677-cccccc" }]),
  ]);
  assert.equal(campaigns(w).length, 0);
});

test("a check and a published alert on the same scam are backed by two kinds of source", async () => {
  const w = new WorldModel();
  await w.ingest([
    obs("C-p", "2026-12-01T10:00:00Z", PRIZE, []),
    obs("A-p", "2026-12-02T10:00:00Z", PRIZE + " beware", [], "alert", "stop-arnaque-237"),
  ]);
  const [c] = campaigns(w);
  assert.equal(c.tier, "likely");
  assert.deepEqual(c.sourceKinds, ["alert", "check"]);
});

test("the grades in one table", () => {
  assert.equal(grade(1, 1, true, 1), "watch");
  assert.equal(grade(2, 1, false, 1), "watch");
  assert.equal(grade(2, 2, true, 1), "likely");
  assert.equal(grade(3, 1, false, 1), "likely");
  assert.equal(grade(3, 1, true, 1), "likely");
  assert.equal(grade(3, 2, true, 1), "confirmed");
  assert.equal(grade(3, 2, false, 2), "confirmed");
});
