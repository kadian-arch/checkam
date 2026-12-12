// The call meter and the QR reading rules, without a browser. Run: npm run test:call
import assert from "node:assert/strict";
import { callRisk } from "../src/callRisk.ts";
import { webLinks, withLinks } from "../src/qr.ts";

assert.equal(callRisk([]), "none");
for (const a of ["money", "link", "agent"]) assert.equal(callRisk([a]), "careful", a);
for (const a of ["code", "app", "secret"]) assert.equal(callRisk([a]), "stop", a);
assert.equal(callRisk(["money", "link"]), "stop");

assert.deepEqual(webLinks(["https://a.cm/x", " https://a.cm/x ", "WIFI:S:home;P:secret;;", "javascript:alert(1)"]), ["https://a.cm/x"]);
assert.equal(withLinks("", ["https://a.cm"]), "https://a.cm");
assert.equal(withLinks("Pay here", ["https://a.cm"]), "Pay here\nhttps://a.cm");
assert.equal(withLinks("see https://a.cm", ["https://a.cm"]), "see https://a.cm");
console.log("call meter and QR rules: ok");
