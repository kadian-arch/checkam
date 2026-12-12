// The call meter's rules, without a browser. Run: npm run test:call
import assert from "node:assert/strict";
import { callRisk } from "../src/callRisk.ts";

assert.equal(callRisk([]), "none");
for (const a of ["money", "link", "agent"]) assert.equal(callRisk([a]), "careful", a);
for (const a of ["code", "app", "secret"]) assert.equal(callRisk([a]), "stop", a);
assert.equal(callRisk(["money", "link"]), "stop");
console.log("call meter rules: ok");
