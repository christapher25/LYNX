# Labelling guide: NSE announcements

For the teammates who label announcements by hand. The 500 labels are the test the extraction model is judged against (precision and recall per event type; v6 L1320 and L1992-1994), so consistency between people matters more than speed.

"v6 Lnnn" means line nnn of `docs/LYNX-v6-Final-Architecture-and-Setup-Documentation.txt`. Items marked **(owner-approved)** are not fixed by v6; the owner approved them on 2026-12-10 (the 18 event types, the polarity, magnitude and horizon scales and their rules, and the kappa rule).

## The one rule

**Label only what the text in front of you says.** Do not open the attachment, search the web, use what you know about the company, or look at what the share price did later. v6 L759-767: facts must be extractive and verifiable.

## What you record

| Field | Values | Source |
|---|---|---|
| is it an event? | yes / no | |
| event_type | one of the 18 below | v6 L741-746 |
| polarity | `-` negative, `0` neutral, `+` positive | v6 L748 |
| magnitude | minor, material, transformative | v6 L750 |
| horizon | immediate, short, medium, long | v6 L752 |
| source_span | words copied exactly from the text | v6 L756 |
| flag, note | a doubt, and why | |

The company comes with the item, so you do not enter it. v6 also lists `confidence` and `related` (L754, L758); hand labellers do not record them.

## Is it an event?

**Yes** if the text states that something happened, was decided or was announced that could change how a reader values the company.

**No** for routine paperwork and for text that only says a document exists:

- trading window closure;
- loss or duplicate of share certificates;
- copy of a newspaper publication;
- schedules of analyst or investor meetings, record-keeping certificates;
- "has informed the Exchange about Press Release / Financial Results / Updates" with no content;
- a clarification the Exchange asked for, where the reply is not given in the text.

Examples of "no":

- FIBERWEB, 2023-12-28: > Fiberweb (India) Limited has informed the Exchange regarding the Trading Window closure pursuant to SEBI (Prohibition of Insider Trading) Regulations, 2015
- AKZOINDIA, 2024-09-20: > Akzo Nobel India Limited has informed the Exchange about Loss of Share Certificates

If the text names the kind of event but gives no detail ("Release of Pledge on shares of the Company"), it **is** an event: label it, usually as minor.

## The 18 event types

Each example is quoted from the NSE archive; `span` is a good source_span for it.

### results_beat
Reported results that are better. **(owner-approved)** NSE text rarely mentions expectations, so "better" means the text states growth over the comparison period. Use profit if it is given; revenue or sales only if profit is not.
Include: profit or revenue growth stated with a figure or in words. Exclude: a bare "results are enclosed"; forecasts (guidance).
- DABUR, 2021-01-29: > Dabur India Limited has informed the Exchange regarding a press release dated January 29, 2021, titled "Dabur Q3 Consolidated Revenue up 16%, net profit surges 18.5%, India FMCG Volume Growth at 18.1%".
  span: `net profit surges 18.5%`

### results_miss
Reported results that are worse (same rule, decline instead of growth).
Include: falls in profit, wider losses, falls in sales. Exclude: warnings about a period not yet reported (guidance_down).
- JAGRAN, 2011-07-28: > Jagran Prakashan Limited has informed the Exchange regarding a press release dated July 28, 2011, titled "Q1FY12 Operating Revenues up by 12.91% to Rs. 304.65 crores; Net profit at Rs. 49.72 crores, down by 10.58%".
  span: `Net profit at Rs. 49.72 crores, down by 10.58%` (profit decides, although revenue rose)

### guidance_up
The company raises its own forecast. Include: raised revenue, volume or margin guidance. Exclude: a rating outlook (rating_upgrade); general optimism with no forecast.
- SMARTWORKS, 2026-10-30: > Smartworks Coworking Spaces Limited has informed the Exchange regarding a press release dated October 30, 2026, titled "Smartworks Raises FY27 Revenue Growth Guidance after Strong Q2 FY27 Performance".
  span: `Raises FY27 Revenue Growth Guidance`

### guidance_down
The company lowers its forecast or warns that a coming period will be weaker. This is rare.
- MANAPPURAM, 2013-03-19: > Manappuram Finance Limited has informed the Exchange regarding impact on revenues of the Company as follows:  "We expect an under recovery of revenue on certain gold loan portfolios due to correction in the gold price. This may result in reduction in profit numbers for the 4th quarter ending 31st March 2013." (Source MSE)
  span: `This may result in reduction in profit numbers for the 4th quarter`

### order_win
A new order or contract received. Include: orders, work awards, letters of award, purchase orders. Exclude: an order **of a court or authority** (regulatory_action or litigation); a memorandum of understanding with no order (other).
- NCC, 2019-11-01: > NCC Limited has informed the Exchange regarding a press release dated November 01, 2019, titled "NCC has received three new orders totaling to Rs.973.22 crore (exclusive of GST) in the month of October, 2019".
  span: `received three new orders totaling to Rs.973.22 crore`
- SURYAROSNI, 2024-06-29: > Surya Roshni Limited has informed the Exchange regarding 'Received order amounted Rs. 53 crores (with GST)'.
  span: `Received order amounted Rs. 53 crores`

### capex_announcement
Spending on capacity: new plants, expansions, approved capital expenditure. Exclude: buying another company (mna); an environmental clearance with no stated plan is a flagged case.
- SONACOMS, 2023-04-08: > Sona Blw Precision Forgings Limited has informed the Exchange regarding 'Intimation for capacity expansion in the Pune plant'.
  span: `capacity expansion in the Pune plant`

### rating_upgrade
A credit rating or its outlook improves. Exclude: a reaffirmed rating with no change (other); equity research opinions.
- JKTYRE, 2023-06-21: > JK Tyre & Industries Limited has informed the Exchange regarding a press release dated Jun 21, 2023, titled "JK Tyre rating upgraded to  IND A+/Stable  by India Ratings".
  span: `rating upgraded to  IND A+/Stable` (note the two spaces: copy what is there)

### rating_downgrade
A credit rating or outlook worsens, including "under review for downgrade".
- SPANDANA, 2025-02-12: > Spandana Sphoorty Financial Limited has informed the Exchange about Intimation of Credit Rating - Rating downgraded to IND A / Negative for existing instruments of the Company by India Ratings & Research.
  span: `Rating downgraded to IND A / Negative`

### regulatory_action
A regulator or tax authority acts for or against the company: penalty, order, warning letter, restriction, approval of consequence (for example a drug approval). Exclude: court cases (litigation); routine filings that only cite a regulation number.
- INDIANB, 2023-09-25: > Indian Bank has informed the Exchange regarding 'Disclosure under Regulation 30 of the SEBI (LODR) Regulations, 2015: Imposition of monetary penalty on the Bank by the Reserve Bank of India.'
  span: `Imposition of monetary penalty on the Bank by the Reserve Bank of India`

### promoter_buy
A promoter or promoter-group member acquires shares. Exclude: buyers who are not promoters (other).
- HEXAGON, 2026-11-24: > Hexagon Nutrition Limited has informed the Exchange regarding 'Mr. Vikram Kelkar, Promoter and Managing Director of the Company acquired 35,000 Equity shares through open market transactions'.
  span: `Promoter and Managing Director of the Company acquired 35,000 Equity shares`

### promoter_sell
A promoter or promoter-group member sells shares, including an offer for sale.
- NAGAFERT, 2024-06-12: > Nagarjuna Fertilizers and Chemicals Limited has informed that Krishak Bharati Cooperative Limited (KRIBHCO), promoters of the Company have sold 10,00,000 shares amounting to 0.16721% of the paidup capital of the company on June 10, 2024.
  span: `promoters of the Company have sold 10,00,000 shares`

### pledge_increase
Promoter shares newly pledged, or more of them.
- RESPONIND, 2025-10-01: > Responsive Industries Limited has informed the Exchange regarding 'Submission of disclosures received from Promoter Group for creation of pledge'.
  span: `creation of pledge`

### pledge_release
Pledged shares released, or the pledged share of holdings falls.
- SATIN, 2019-06-20: > Satin Creditcare Network Limited has informed the Exchange regarding 'Pledged Shares of Promoters of the Company reduced from 52.88% to 26.52% (pledge as % of Promoters Holding)'.
  span: `reduced from 52.88% to 26.52%`

If a takeover-regulation filing says neither created nor released, label it `other` and flag it.

### mna
Mergers, amalgamations, demergers, buying or selling a business or a stake in another company. Exclude: "acquisition" in a takeover-regulation filing about someone trading this company's shares; buying shares "in ordinary course of business" (not an event).
- HONASA, 2025-11-12: > Honasa Consumer Limited has informed the Exchange about Board approval for Acquisition of 25% share capital of Couch Commerce Private Limited which owns brand  Fang Oral Care  by way of subscribing Compulsory Convertible Preference Shares for a consideration of upto INR 10 Crores.
  span: `Board approval for Acquisition of 25% share capital of Couch Commerce Private Limited`

### litigation
Court, tribunal and arbitration matters, including insolvency proceedings. Exclude: meetings convened by the NCLT for a scheme (mna, minor); regulator penalties.
- RELINFRA, 2018-11-13: > Reliance Infrastructure Limited has informed the Exchange regarding a press release dated November 13, 2018, titled "Reliance Infrastructure Wins Rs. 16.14 Crore Arbitration Award Against NHAI".
  span: `Wins Rs. 16.14 Crore Arbitration Award Against NHAI`

### management_change
Appointment, resignation, removal or death of a director or key officer (chief executive, managing director, finance chief and similar). Exclude: routine re-appointment at a general meeting with nothing changing (not an event).
- ZUARIIND, 2026-02-13: > ZUARI INDUSTRIES LIMITED has informed the Exchange regarding Resignation of Mr Nishant Dalal as Chief Financial Officer of the company w.e.f. close of business hours on February 27, 2026.
  span: `Resignation of Mr Nishant Dalal as Chief Financial Officer`

### qip_fundraise
Raising money: qualified institutional placement, preferential or rights issue, bonds, debentures.
- ORCHPHARMA, 2022-12-01: > Orchid Pharma Limited has informed the Exchange about press release dated 01-Dec-2022 titled Orchid Pharma Limited launches INR 500 Crore Qualified Institutional Placement programme
  span: `launches INR 500 Crore Qualified Institutional Placement programme`

### other
A real event that fits none of the above: dividend, bonus, split, buyback, a plant shutdown, a fire, a strike, a reaffirmed rating, a name change.
- ONGC, 2025-01-31: > Oil & Natural Gas Corporation Limited has informed the Exchange that Board of Directors at its meeting held on January 31, 2025, declared 2nd Interim Dividend of Rs. 5 per equity share  for FY'25.
  span: `declared 2nd Interim Dividend of Rs. 5 per equity share`
- TATAELXSI, 2025-01-04: > Tata Elxsi Limited has informed the Exchange regarding '' a minor fire incident occurred in one of the electrical control rooms at Tata Elxsi s premises located at Neyyar, Technopark campus in Trivandrum on the evening of January 03, 2025".
  span: `a minor fire incident occurred`

**(owner-approved)** Polarity for common `other` events: a dividend declared or recommended is `+`; a fire, strike, accident or plant shutdown is `-`; use `0` where the text only announces a meeting, a date or a name change.

When you choose `other`, write the kind of event in the note.

## Polarity **(proposed rules)**

Judge the effect on the company's shareholders **as the text states it**.

- `+`: growth, an order, an upgrade, a pledge release, a promoter purchase, a favourable ruling.
- `-`: decline, a penalty, a downgrade, a new pledge, a promoter sale, an adverse ruling, a finance chief or chief executive resigning.
- `0`: no direction in the text (appointments, most fundraises, a ruling or order whose outcome is not stated).

When in doubt use `0` and flag it. Do not reason about what "the market usually does".

## Magnitude **(proposed anchors)**

| Value | Meaning | Examples |
|---|---|---|
| minor | routine, small, or no detail given | a junior appointment; "release of pledge" with no amount; a small penalty |
| material | a stated decision or figure that would change how a reader values the company | an order of stated size; a rating change; a chief executive resigning |
| transformative | changes what the company is or whether it survives | a merger or sale of the main business; change of control; insolvency admitted |

A large rupee figure alone does not make something transformative: you do not know the company's size from the text.

## Horizon **(proposed anchors)**

How long the event takes to play out, from the day of the announcement.

| Value | Meaning | Typical |
|---|---|---|
| immediate | the news is complete when published (about one trading day) | a dividend date, a penalty already imposed |
| short | up to about a week (5 sessions) | quarterly results, a rating change |
| medium | up to about three months (60 sessions) | order execution starting, a fundraise in progress |
| long | beyond three months | new capacity, a merger scheme |

## source_span

- Copy the exact words. The tool refuses anything that is not an exact substring, including a changed capital letter or one space too few.
- Choose the shortest stretch that, read alone, supports your event type and polarity.
- Type `=` to use the whole text when no shorter part will do.
- Never paraphrase, translate or correct a spelling mistake. Strange characters in old filings stay as they are; choose a stretch without them if you can.

## Hard cases

- **Two events in one text:** one label per item (v6 L735). Take the larger magnitude; if equal, the one named first. Name the other in the note.
- **Both good and bad in one headline** (revenue up, profit down): profit decides for results.
- **A plan, not yet done** ("board to consider raising funds"): label the event type, magnitude minor, and flag it.
- **A correction or follow-up** to an earlier filing: label what this text states.
- **A denial of a news report:** not an event unless the text states a fact.
- **Not sure:** pick your best answer, answer `y` to "Flag a doubt?" and write one line why. A flag is useful; a silent guess is not. `:s` skips an item for later.

## Checking that we agree

- 50 of the 500 items are marked `double`. A second person labels them without seeing the first person's file and without discussing them.
- Run `python tools/labeling/agreement.py labels_AB.csv labels_CD.csv`. It reports the share of equal answers and Cohen's kappa for event or not, type, polarity, magnitude and horizon, and how often one span is contained in the other (a partial overlap counts as different).
- **(owner-approved)** If kappa is below 0.6 for "event or not" or for event type, the two compare their disagreements, the guide is made clearer, and those items are labelled again. The first-round figures are kept and reported.
- The first 20 items are a warm-up to talk through together; do not use the double items for it (the sampler never puts one among the first 20).

## Using the tool

One person (with the data on their machine) draws the sample once and sends `items.csv` to everyone:

```
python tools/labeling/sample.py
```

It draws 500 announcements with a fixed seed, stratified by NSE category with square-root weighting so that small categories are not lost, and one copy of each distinct text. Rare event types will still have few examples among 500; the per-type figures for them will be weak and should be reported with their counts.

Each labeller then runs, from the project's virtual environment:

```
python tools/labeling/label.py --labeller AB
python tools/labeling/label.py --labeller CD --double-only
```

- Files live in `data/labeling/` (ignored by git), or in the folder named by `LYNX_LABELING_DIR` in `.env`.
- Every finished item is saved at once; stop with `:q` or Ctrl+C and run the same command to resume.
- If the tool says it cannot save, close the file in the other program and press Enter. If you quit instead, your labels are kept in `labels_AB.unsaved.csv` and the next run takes them up.
- **Open `items.csv` and `labels_*.csv` only in the tool or a text editor.** Never double-click them into Excel or another spreadsheet (if you must look at one there, use its import function with every column set to Text, and do not save). A spreadsheet reads text beginning with `=`, `+`, `-` or `@` as a formula, and can change quotes, dates and the rupee sign; the tool may then refuse the file. Never change the text of an announcement: source_span has to match it exactly.
