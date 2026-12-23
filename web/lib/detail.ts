// One row in full. Its address carries only the symbol and the horizon, and both are checked before anything is shown or linked.
// Nothing is requested or calculated here: only fields of the row and of its answer are used.
import { NOT_PUBLISHED_NOTE, type PageModel, publishedText } from "./views.ts";

export type ListName = "signals" | "watchlist";
export type DetailQuery = { symbol: string; horizon: number };
export type Detail = {
  symbol: string; publishedText: string; note: string | null; fields: Array<[string, string]>; disclaimer: string;
};

const SYMBOL_RE = /^[A-Z0-9][A-Z0-9&-]{0,31}$/;
const HORIZON_RE = /^[1-9][0-9]{0,2}$/;

export function detailQuery(params: Record<string, string | string[] | undefined>): DetailQuery | null {
  const { symbol, horizon } = params;
  if (typeof symbol !== "string" || typeof horizon !== "string" || !SYMBOL_RE.test(symbol) || !HORIZON_RE.test(horizon)) return null;
  return { symbol, horizon: Number(horizon) };
}

/** The detail address of a row, or null when the row cannot be addressed (it is then shown without a link). */
export function detailHref(list: ListName, symbol: string, horizon: number): string | null {
  if (detailQuery({ symbol, horizon: String(horizon) }) === null) return null;
  return `/${list}/detail?symbol=${encodeURIComponent(symbol)}&horizon=${horizon}`;
}

/** The one row of the answer with that symbol and horizon; none, or more than one, is null. */
export function detailOf(model: PageModel, q: DetailQuery): Detail | null {
  if (model.kind !== "signals" && model.kind !== "watchlist") return null;
  const rows = model.kind === "signals" ? model.view.signals : model.view.rows;
  const is = (r: { symbol: string; horizon: number }) => r.symbol === q.symbol && r.horizon === q.horizon;
  const at = rows.findIndex(is);
  const row = rows[at];
  if (row === undefined || rows.slice(at + 1).some(is)) return null;
  const v = model.view;
  const fields: Array<[string, string]> = [
    ["Horizon (sessions)", `${row.horizon}`], ["Rank in horizon", `${row.rank}`], ["Percentile", `${row.percentile}`],
  ];
  if (row.entryRule !== null) fields.push(["Entry rule", row.entryRule]);
  if (row.exitRule !== null) fields.push(["Exit rule", row.exitRule]);
  fields.push(["Decision date", v.decisionDate], ["Generated (UTC)", v.generatedAtUtc], ["Model version", v.modelVersion],
    ["Selection gate", `q ${v.gate.q}, cap ${v.gate.cap}, arm ${v.gate.arm}`], ["Source", v.source]);
  return { symbol: row.symbol, publishedText: publishedText(row.published), note: row.published ? null : NOT_PUBLISHED_NOTE, fields, disclaimer: row.disclaimer };
}
