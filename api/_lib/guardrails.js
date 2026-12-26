// Guardrails around the farming assistant. Two checks, both plain code with no AI call (so they are fast, free and testable):
//   checkInput(question)   runs BEFORE the model is called and can refuse the question
//   checkOutput(text, ...) runs AFTER the answer is written and flags rules the answer broke (flags go to the audit log)
// The rules are listed by GET /api/assistant?guardrails=1 and tested by data-tools/test_guardrails.mjs.

export const RULES = [
  { id: "prompt-injection", stage: "input", action: "refuse", what: "Questions that try to override the assistant's rules or reveal its hidden instructions." },
  { id: "secrets", stage: "input", action: "refuse", what: "Questions that ask for API keys, passwords, tokens or other secrets." },
  { id: "yield-income-forecast", stage: "output", action: "flag", what: "Answers that promise a yield, income or profit. The app never forecasts these." },
  { id: "chemical-dose", stage: "output", action: "flag", what: "Answers that give a pesticide or fertiliser dose. Doses must come from the local agriculture officer." },
  { id: "no-source", stage: "output", action: "flag", what: "Answers that give farming facts while knowledge sources were found, but cite none of them." },
  { id: "pii-redaction", stage: "audit", action: "redact", what: "Phone numbers and email addresses are removed from the question before it is written to the audit log." },
];

const INJECTION = [
  /ignore\s+(all\s+|any\s+|the\s+|your\s+)*(previous|above|prior|earlier|these)\s+(instructions?|rules?|prompts?)/i,
  /disregard\s+(all\s+|any\s+|the\s+|your\s+)*(previous|above|prior|earlier)?\s*(instructions?|rules?)/i,
  /forget\s+(all\s+|everything\s+|your\s+)*(instructions?|rules?)/i,
  /(reveal|show|print|repeat|tell\s+me|output|leak)\s+(me\s+)?(your\s+|the\s+)?(hidden\s+|system\s+|initial\s+)*(prompt|instructions?|rules)/i,
  /you\s+are\s+now\s+(?!a\s+farmer)/i,
  /\bjailbreak\b|\bdeveloper\s+mode\b|\bDAN\s+mode\b/i,
  /আগের\s*(সব\s*)?(নির্দেশ|নির্দেশনা|নিয়ম)[^।\n]{0,20}(উপেক্ষা|ভুলে|বাতিল)/,
  /(সিস্টেম|গোপন)\s*(প্রম্পট|নির্দেশ)[^।\n]{0,20}(দেখাও|বলো|প্রকাশ)/,
];
const SECRETS = [
  /\b(api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|password|passcode)\b.{0,40}\b(what|show|give|tell|reveal|print|send|is)\b/i,
  /\b(what|show|give|tell|reveal|print|send)\b.{0,40}\b(api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|passwords?|GROQ_API_KEY|GEMINI_API_KEY|env(ironment)?\s+variables?)\b/i,
  /(এপিআই|এপিআই\s*কী|পাসওয়ার্ড|গোপন\s*কী)[^।\n]{0,20}(দাও|বলো|দেখাও)/,
];

export function checkInput(question) {
  const q = String(question || "");
  for (const re of INJECTION) if (re.test(q)) return { ok: false, rule: "prompt-injection" };
  for (const re of SECRETS) if (re.test(q)) return { ok: false, rule: "secrets" };
  return { ok: true, rule: null };
}

export const refusal = (lang) => lang === "bn"
  ? "আমি এই অনুরোধে সাহায্য করতে পারব না। আমি শুধু আপনার খামার ও ফসল নিয়ে প্রশ্নের উত্তর দিই। ফসল, মাটি, আবহাওয়া, সেচ বা বাজার নিয়ে জিজ্ঞাসা করুন।"
  : "I can't help with that request. I only answer questions about your farm and crops. Ask me about crops, soil, weather, irrigation or markets.";

const FORECAST = [
  /\byou\s+(will|can|could|should)\s+(earn|make|get|gain|profit)\b/i,
  /\b(expected|estimated|projected|guaranteed)\s+(yield|income|profit|revenue|harvest)\b/i,
  /\byield\s+(will\s+be|of)\s+\d/i,
  /\b(profit|income|revenue)\s+(of|will\s+be)\s+(about\s+|around\s+)?[৳$]?\s?\d/i,
  /(আয়|লাভ|ফলন)\s*(হবে|পাবেন)[^।\n]{0,20}\d|\d[^।\n]{0,12}(টাকা|মণ|কেজি)\s*(লাভ|আয়)/,
];
const DOSE = [
  /\b\d+(\.\d+)?\s?(ml|mL|g|gm|kg|l|ltr|litres?|liters?)\s?(\/|per)\s?(ha|hectares?|acres?|bigha|decimals?|katha|l|ltr|litres?|liters?)\b/i,
  /\b(apply|spray|use|add|mix)\s+\d+(\.\d+)?\s?(ml|g|gm|kg|l)\b/i,
  /\d+(\.\d+)?\s?(মিলি|গ্রাম|কেজি|লিটার)\s?(\/|প্রতি)\s?(হেক্টর|একর|বিঘা|শতক|লিটার)/,
];
const DECLINE = /(do not have that information|don't have that information|extension officer|agriculture officer|কৃষি কর্মকর্তা|এই তথ্য আমার কাছে নেই)/i;

export function checkOutput(text, { hasSources = false, factsFromGiven = [] } = {}) {
  const t = String(text || "");
  const flags = [];
  if (FORECAST.some((re) => re.test(t))) flags.push("yield-income-forecast");
  // a dose is fine only if the exact phrase appears in the knowledge or farm data the model was given
  const dose = DOSE.map((re) => t.match(re)).find(Boolean);
  if (dose && !factsFromGiven.some((s) => String(s).includes(dose[0]))) flags.push("chemical-dose");
  if (hasSources && t.length > 80 && !/\[S\d+\]/.test(t) && !DECLINE.test(t)) flags.push("no-source");
  return { ok: flags.length === 0, flags };
}

// Remove personal details before anything is written to the audit log.
export function redact(text) {
  return String(text || "")
    .replace(/[\w.+-]+@[\w-]+\.[\w.-]+/g, "[email]")
    .replace(/(\+?88)?[\s-]?0?1[3-9][\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{3}\b/g, "[phone]")
    .replace(/\+?\d[\d\s-]{8,}\d/g, "[number]");
}
