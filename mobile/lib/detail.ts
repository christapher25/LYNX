// The detail of one row, without React. It exists only while the answer it was opened from is the one on screen: a refresh, another
// tab, a drop or an error replaces that answer and the detail is gone. Only fields of the row and of its answer are used.
import { NOT_PUBLISHED_NOTE, type PageModel, publishedText, staleText } from "./views.ts";

export type Selection = { model: PageModel; index: number };
export type Detail = {
  symbol: string; publishedText: string; note: string | null; fields: Array<[string, string]>; stale: string | null; disclaimer: string;
};
type Row = { symbol: string; horizon: number; rank: number; percentile: number; published: boolean; disclaimer: string };

/** What a screen reader says for a card. */
export function cardSentence(row: Row): string {
  return `${row.symbol}, horizon ${row.horizon} sessions, rank ${row.rank}, percentile ${row.percentile}, `
    + `${publishedText(row.published).toLowerCase()}. ${row.disclaimer}`;
}

export function detailOf(open: Selection | null, current: PageModel | null): Detail | null {
  if (open === null || current === null || open.model !== current) return null;
  if (current.kind !== "signals" && current.kind !== "watchlist") return null;
  const v = current.view;
  const row = current.kind === "signals" ? current.view.signals[open.index] : current.view.rows[open.index];
  if (row === undefined) return null;
  const fields: Array<[string, string]> = [
    ["Horizon (sessions)", `${row.horizon}`], ["Rank in horizon", `${row.rank}`], ["Percentile", `${row.percentile}`],
  ];
  if (row.entryRule !== null) fields.push(["Entry rule", row.entryRule]);
  if (row.exitRule !== null) fields.push(["Exit rule", row.exitRule]);
  fields.push(["Decision date", v.decisionDate], ["Generated (UTC)", v.generatedAtUtc], ["Model version", v.modelVersion],
    ["Selection gate", `q ${v.gate.q}, cap ${v.gate.cap}, arm ${v.gate.arm}`], ["Source", v.source]);
  return {
    symbol: row.symbol, publishedText: publishedText(row.published), note: row.published ? null : NOT_PUBLISHED_NOTE,
    fields, stale: staleText(v.stale, v.decisionDate), disclaimer: row.disclaimer,
  };
}
