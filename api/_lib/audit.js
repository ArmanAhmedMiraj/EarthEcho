// The audit log: one small record for every assistant call, kept 30 days in the same database as accounts.
// It records WHAT happened (which prompt version, which model route, which sources, which guardrail flags, how long),
// never the farmer's identity, and the question is redacted (phone numbers and emails removed) and cut to 140 characters.
// Reading it needs the AUDIT_TOKEN server setting; without that setting the log cannot be read at all.
import { timingSafeEqual, randomBytes } from "node:crypto";
import { getJson, setJson, storeReady } from "./store.js";
import { redact } from "./guardrails.js";

const DAYS = 30;
const MAX_PER_DAY = 300;
const day = (d = new Date()) => d.toISOString().slice(0, 10);

export async function record(entry) {
  try {
    if (!storeReady()) return false;
    const id = `${Date.now().toString(36)}${randomBytes(3).toString("hex")}`;
    const full = { id, t: new Date().toISOString(), ...entry, q: redact(entry.q).slice(0, 140) };
    await setJson(`audit:e:${id}`, full, { ex: DAYS * 86400 });
    const idxKey = `audit:idx:${day()}`;
    const idx = (await getJson(idxKey)) || [];
    idx.push(id);
    await setJson(idxKey, idx.slice(-MAX_PER_DAY), { ex: DAYS * 86400 });
    return true;
  } catch {
    return false; // the audit log must never break an answer
  }
}

export function auditAuthorized(token) {
  const want = process.env.AUDIT_TOKEN || "";
  if (want.length < 8) return false; // not switched on
  const a = Buffer.from(String(token || ""));
  const b = Buffer.from(want);
  return a.length === b.length && timingSafeEqual(a, b);
}

export async function listEntries({ date = day(), limit = 50 } = {}) {
  const idx = (await getJson(`audit:idx:${date}`)) || [];
  const ids = idx.slice(-Math.min(Math.max(limit, 1), 200)).reverse();
  const entries = [];
  for (const id of ids) { const e = await getJson(`audit:e:${id}`); if (e) entries.push(e); }
  return { date, count: idx.length, entries };
}
