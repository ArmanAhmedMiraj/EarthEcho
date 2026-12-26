// Reads the crop knowledge graph (exported from the Kuzu database by data-tools/graph/build_graph.py) and turns the links
// around a crop into short knowledge pieces, so the assistant can answer rotation questions from graph facts and cite them.
import G from "./graph-data.js";

const byId = new Map(G.crops.map((c) => [c.id, c]));
const out = (edges, id) => edges.filter(([a]) => a === id).map(([, b]) => byId.get(b)).filter(Boolean);
const into = (edges, id) => edges.filter(([, b]) => b === id).map(([a]) => byId.get(a)).filter(Boolean);
const names = (list, n = 12) => list.slice(0, n).map((c) => c.en).join(", ") + (list.length > n ? ` and ${list.length - n} more` : "");

export const graphCounts = G.counts;

export function rotationLinks(id) {
  const c = byId.get(id);
  if (!c) return null;
  return {
    crop: c,
    followsWell: out(G.followsWell, id),   // crops that follow this one well
    precededWellBy: into(G.followsWell, id), // crops that this one follows well
    avoidAfter: out(G.avoidAfter, id),     // crops to avoid right after this one
  };
}

const ROTATION_WORDS = /rotat|after|next|before|follow|then|succeed|ঘূর্ণন|আবর্তন|পরে|এরপর|পর/i;

// Knowledge pieces from the graph for the crops named in the question. Same shape as the entries of knowledge.js.
export function graphFacts(question, crops, limit = 2) {
  if (!ROTATION_WORDS.test(question)) return [];
  const q = String(question).toLowerCase();
  const named = crops.filter((c) => new RegExp(`\\b${String(c.en).toLowerCase()}\\b`).test(q) || (c.bn && question.includes(String(c.bn).split(" (")[0]))).slice(0, limit);
  return named.map((c) => {
    const l = rotationLinks(c.id);
    if (!l) return null;
    const parts = [`${c.en} is in the ${c.family} family (${c.group}).`];
    if (l.followsWell.length) parts.push(`Legumes that follow ${c.en} well: ${names(l.followsWell)}.`);
    if (l.precededWellBy.length) parts.push(`${c.en} follows these crops well: ${names(l.precededWellBy)}.`);
    if (l.avoidAfter.length) parts.push(`Avoid growing another ${c.family} crop right after ${c.en}: ${names(l.avoidAfter)}.`);
    return { id: `graph-${c.id}`, title: `Knowledge graph: rotation links for ${c.en}`, url: "https://www.fao.org/conservation-agriculture/en/", text: parts.join(" ") };
  }).filter(Boolean);
}
