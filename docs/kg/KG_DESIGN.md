# Knowledge graph: point-in-time design

Status: **APPROVED by the owner on 2026-12-15.** Proposals O-1 to O-5 are approved. GAP-2 is investigated below (owner: check data/constituents and v6's notes first). Data row N1 is proposed, not approved. Nothing is built yet.

Authority: the owner's order of 2026-12-15; v6 §7.2-7.3 (extractor and knowledge graph), §8.2 (graph edges); CLAUDE.md:
- no generative judgement in the knowledge graph: every fact is extractive or rule-derived and carries its source;
- no LLM in the decision path;
- missing means NaN, never 0;
- paths only through `config.py`.

**Principle:** the **Parquet tables are the system of record**. Every feature and every graph snapshot used by a model is computed from them, as of a date, with point-in-time filters. Neo4j is a read-only copy for exploration and the demo; no model reads it.

## 1. Storage

`config.KG_DIR = PROCESSED_DATA_DIR / "kg"` (added when built), holding:
- `entities.parquet`
- `events/<model_version>/events.parquet`
- `edges/<edge_type>.parquet`
- `features/<symbol>.parquet`
- `_manifest.json`, with the input hashes, code commit and row counts.

Every write is atomic and versioned. A rebuild with new inputs writes new files; it never edits the rows a past run read.

## 2. Tables

### entities
| column | type | meaning |
|---|---|---|
| entity_id | string | `NSE:<ISIN>`; the ISIN is the stable key, since tickers change |
| symbol | string | the ticker on that row's validity span |
| name | string | the company name as NSE lists it |
| valid_from, valid_to | date | when this symbol and name held, from the ISIN bridge (`data/isin_bridge.py`); valid_to NULL = still valid |
| source | string | `isin_bridge` |

Ordinary shares only (2026-12-22, LEAD's real-data check): an entity is built only from an ISIN matching `INE[A-Z0-9]{4}01\d{3}`. NSE lists bonds, preference shares, IN9 shares, funds and government paper under the same symbols; they are left out, counted by ISIN type in the build log. A symbol with no ordinary-share ISIN has no entity. The overlap check is unchanged.

### events (from the extractor, `docs/llm/LLM_PREREG.md`)
| column | type | meaning |
|---|---|---|
| event_id | string | SHA-256 of (SEQ_ID, model_version) |
| entity_id | string | the announcing company |
| event_type | enum | the 18 guide types |
| polarity | int8 | -1, 0, +1 |
| magnitude | enum | minor, material, transformative |
| horizon | enum | immediate, short, medium, long |
| source_span | string | verbatim from the announcement; non-empty; checked |
| published_at | timestamp (IST) | the announcement's `PUBLISHED_AT` |
| usable_from | date | the first session whose 19:00 IST run may use it (`data/publication.py`) |
| seq_id | string | NSE's SEQ_ID, the link back to the raw row |
| model_version, prompt_id | string | extractor lineage |

No `confidence` column feeds features (O-1). v6 lists confidence, but a self-reported LLM confidence is not validated, so it is stored for analysis only.

### edges (one file per type)
| column | type | meaning |
|---|---|---|
| src, dst | string | entity_id; undirected types are stored once, with src < dst |
| edge_type | enum | below |
| valid_from | date | first day the edge may be used (after its source was published) |
| valid_to | date or NULL | last day it may be used; NULL = open |
| weight | float or NULL | only where the type defines one |
| source | string | URL, file plus row, or SEQ_ID plus source_span |
| verified | bool | for hand-filled rows: a second person checked the source |

## 2a. GAP-2 investigated (owner's instruction, 2026-12-15)

- **`data/constituents/`** exists, and is linked in every worktree, but it is **empty**: 0 files; the folder was created 2026-09-02.
- **v6 notes:**
  - L563, data sources table: "Historical constituents: NSE index-change announcements; assembled by hand. Tedious, and a ...". The source is NSE's index-change announcements, put together by hand.
  - L650: the Stage 5 universe was meant to be "built from historical index constituents ... never today's index projected backwards".
  - L1509: "Walk-forward uses historical constituents only".
  - The project instead built Stage 5 from trailing turnover (top 700), which needs no constituent list, so the hand assembly was never done.
- **`data/raw/indices/`** holds daily index levels only, with no members.
- **Conclusion:** no historical constituent data exists anywhere on disk. **Proposed data row N1 (needs the owner's approval):**
  - hand-assemble, as v6 L563 says, the dated additions and removals of the Nifty-family indices the edge uses, from NSE's index-change announcements;
  - each row is (index, symbol, ISIN, effective_date, action, source URL, verbatim quote), verified by a second person like the promoter CSV;
  - stored under `data/constituents/`;
  - the fetching host must be approved (www.nseindia.in is approved; niftyindices.com is not).
- Until N1 exists, index_comembership is absent (PRISM_PREREG §8, A1, item A1.2a).

**N1 APPROVED by the owner on 2026-12-15 (low priority):**
- **Scope:** Nifty 50, Nifty Next 50, Nifty 100, Nifty 200, Nifty 500, Nifty Midcap 150 and Nifty Smallcap 250, from 2015.
- **Source:** built from NSE's index-change announcements on the approved hosts only. Each row carries its source document (URL plus a verbatim quote).
- **Automatic verification:** on every session date, each index has exactly its official member count (50, 50, 100, 200, 500, 150, 250).
  - Every failing date is listed in the verification report.
  - **A failing date is never patched by hand.**
- **Order:** after L1-L3 and K1-K3; before R23-2b only if DEV-A is free; otherwise DEV-B after PRISM P2.
- **Cut-off:** if N1 is not merged and verified by **2027-01-10**, the R-GAT ships with three edge types, as declared in PRISM_PREREG §8, A1.2a.

## 3. Edge types (owner's list)

**Owner's build order (2026-12-15) asks for index-membership history "from data on disk". It is not on disk.**
- `data/raw/indices/` holds index LEVELS only (close and volume per index per day), not constituents.
- No dated constituent list exists anywhere in the repository; this is why breadth uses a universe proxy (CLAUDE.md).
- So K1/K2 build index_comembership only after a separate data task collects dated constituent changes. Until then the edge is **absent**, never approximated by the current constituent list, which would leak survivorship.
- Recommendation for the owner: approve a small data row "N1: dated Nifty-family constituent history" from NSE Indices' rebalancing notices. It needs the approved NSE host (OWNER AE) or niftyindices.com, which also needs a host approval.

| Type | How it is built | Point in time | Status |
|---|---|---|---|
| same_promoter_group | `docs/kg/PROMOTER_GROUPS_TEMPLATE.csv`, filled by a teammate from public disclosures (guide alongside); only `verified = true` rows are used by a model | valid_from/valid_to from the CSV; a row with an unknown start is used only from the date it was verified, never backdated (O-2) | template ready; data to be filled |
| same_sector | **(O-3)** from the `INDUSTRY` field of each announcement row, which is NSE's industry as shown when the announcement was published, mapped to a fixed list of about 20 sectors committed with the build. A company's sector changes on the first announcement showing a new industry. | as of that announcement's `usable_from` | **GAP-1:** v6 names NIC/GICS, and no point-in-time NIC/GICS history is on disk. The announcement field is the only dated source we hold. A company with no announcement yet has no sector edge (missing, not "other"). |
| index_comembership | two stocks in the same Nifty-family index on that day | constituent lists with their effective dates | **GAP-2:** no historical constituent lists are on disk (CLAUDE.md; the breadth proxy exists for this reason). Needs NSE Indices' rebalancing notices (dated, public) collected into a dated table. Until then this edge is **not built**. A separate data task is proposed, not in this design. |
| supplier, customer, related | from the extractor's `related` field: a co-named company in an announcement (masked `[OTHER_n]` resolved back through the symbol master), with the relation type only when the source_span states it ("supplies", "order from", "related party") | from the announcement's `usable_from`; valid_to NULL, aged out by the decay in section 4 (O-4) | **GAP-3:** announcement text is mostly a subject line (median 151 characters), so these edges will be sparse. Related-party detail lives in PDFs, which are out of scope (LLM_PREREG §7). |

Not built here:
- `corr_knn` is computed from prices, not the knowledge graph (PRISM amendment A1).
- `co_mention` (v6: GDELT) has no data on disk and is out of scope.

## 4. Model features (computed per symbol and session, as of the 19:00 IST run)

All windows count sessions and use only events with `usable_from <= t`.

| Feature | Definition (O-5 for the constants) |
|---|---|
| `ev_count_<type>_hl<H>` | exponentially decayed count of the symbol's events of that type, half-life H sessions, H in {5, 20, 60} (the three horizons) |
| `ev_signed_mag_hl<H>` | decayed sum of polarity × magnitude weight (minor 1, material 2, transformative 3) |
| `days_since_event` | sessions since the last event of any type; **NaN when there has been none**, plus the flag `has_event_history` |
| `days_since_material` | the same for magnitude material or transformative |
| `group_spill_hl<H>` | over the symbol's valid same_promoter_group neighbours on day t: the mean of their `ev_signed_mag_hl<H>`, excluding the symbol itself; NaN when the symbol has no verified group |
| `supply_spill_hl<H>` | the same over supplier/customer neighbours |

A missing source gives NaN plus a flag, never 0. A decayed count of 0 is a real 0 only when the symbol is covered by the extractor for the whole window (coverage flag `kg_covered`).

## 5. Neo4j (exploration and demo only)

- A loader reads the Parquet tables **as of a date** and writes nodes (Company, Event, Group, Sector) and relationships with `valid_from`/`valid_to` properties into the existing `lynx_neo4j` container (127.0.0.1 only; credentials from `.env` via `config.py`).
- The loader is the only writer. The app and demo connect with a **read-only** Neo4j user.
- The database is disposable and rebuilt from Parquet. Nothing reads it back into features, models or the signals table (test: an import-graph invariant, no `neo4j` import under `features/`, `vanta/`, `signals/`, `pitstore/`).

## 6. Leakage tests (written first)

1. No event is visible to a feature at t < its `usable_from`, and `usable_from` is never before its publication date by the 19:00 rule. The boundary is tested for publications at 18:59 and 19:01 IST, a weekend, and a holiday.
2. No edge is visible outside [valid_from, valid_to], at both ends.
3. Truncation: features at t are identical when computed from tables cut at t, at the end of the data, or with extra future rows appended.
4. A hand-filled promoter row with `verified = false` changes no feature.
5. A promoter row whose valid_from was filled after the fact is never used before its verification date (O-2).
6. A sector change shows up only from the announcement that first shows it.
7. Missing is NaN: a symbol with no events and no coverage gives NaN, not 0; with coverage and no events, the decayed counts are 0 and `days_since_event` is NaN.
8. The Neo4j loader as of date D writes no node or edge that is invalid on D.
9. Re-extraction with a new model version leaves the older version's event table byte-identical.

## 7. Build order (when a developer is free; each a reviewed task)

1. Entities and the sector edge from data on disk; leakage tests 1-3, 6 and 7.
2. Promoter-group loader from the verified CSV (tests 4 and 5).
3. Events from the extractor, after LLM_PREREG passes. Event features and spillovers.
4. Neo4j loader and read-only user (test 8).
5. The index-comembership data task (GAP-2), separately.
