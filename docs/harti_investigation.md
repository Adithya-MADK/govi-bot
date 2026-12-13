# HARTI price data - investigation

HARTI = Hector Kobbekaduwa Agrarian Research and Training Institute (harti.gov.lk), "Market Information" section.
Investigated 2026-12-11 from the listing pages plus two sample PDFs (weekly no. 34/2026, monthly Oct 2024).

| Product | Frequency | Format | Language | Archive depth (as listed) |
|---|---|---|---|---|
| Daily Food Commodities Bulletin (`/daily-price.php`) | daily | PDF only | English | 2026-03-05 -> today verified; earliest seen ~2023-11 (unverified) |
| Weekly Food Commodities Bulletin (`/weekly-price.php`) | weekly (Mon-Sun) | PDF only | English + Sinhala | 2024 wk1-53, 2025 wk1-52, 2026 wk1-45 verified; older years listed, back to ~2015 wk24 (unverified) |
| Monthly Food Information Bulletin (`/monthly-price.php`) | monthly | PDF only | English | 2015 -> Apr 2025 |
| HARTI Decision Support System, Power BI dashboards, Mobitel 6666 Agri Price | - | not examined | - | - |

No API, Excel download or HTML price table was found on the pages read.

## What the bulletins contain (verified by reading the PDFs)
**Monthly (Oct 2024, 26 pages):** says it covers producer, wholesale and retail prices at "selected markets in and
around Colombo and main markets in the major producing areas". It lists the data collection markets:
- Colombo area: Pettah, Narahenpita, Dematagoda, Thotalanga, Peliyagoda, Kadawatha, Kiribathgoda, Maharagama, Nugegoda.
- Outstation (36): **Nuwara Eliya, Dambulla, Keppetipola, Thambuththegama, Meegoda, Embilipitiya, Maradagahamula,
  Bandarawela, Puttalam, Anuradhapura**, Kandy, Matale, Badulla, Rathnapura, Kurunegala, Polonnaruwa, Jaffna, ...
- So the markets you asked about *are* sources, but the tables I read are **not per market**: e.g. Table 3.1 "Wholesale
  Prices of Vegetables" gives per item `price range (min - max), average, previous month, same month last year, % change`
  (e.g. `Beans (green) 200.00 - 450.00  308.50 ...`). Per-market tables exist for paddy (producer prices by area).
  Whether any vegetable table is split by market is **not verified** (only pages 1-3 and the vegetable table checked).
- ~40+ vegetables (leeks, knolkhol, capsicum, bitter gourd, luffa, long beans...), far more than CBSL's 9.

**Weekly (wk 34, 2026, 38 pages):** narrative + tables for rice/paddy, field crops, vegetables (up-country vs
low-country), fruits, coconut, fish, eggs. Retail and wholesale. The narrative explains price moves and **names
the supply areas** (e.g. "decreased supply from Nuwara Eliya, Puttalam and Welimada") - the same kind of
information as CBSL's summary text, useful for Phase 2/3.

**Daily (checked 2026-12-13, seven sample files, one per period):** **per-market wholesale vegetable prices (min-max,
Rs/kg) are published.** The older observations above about per-market detail apply to the monthly bulletin only.

| Sample | Markets in the vegetable table |
|---|---|
| 2015-12-31 | 6: Pettah, Kandy, Dambulla, Meegoda, Norochchole, Thambuththegama |
| 2018-12-31 | 8: + Keppetipola (spelt "Kappetipola"), Nuwara Eliya |
| 2021-12-31 | 9: + Bandarawela |
| 2024-12-31, 2026-03-29, 2026-12-06, 2026-12-11 | 10: Peliyagoda (in place of Pettah), + Veyangoda |

- In `daily_*.pdf` and `Vegetable Pricenew ex1(...)` files the vegetable table is page 2; page 1 is rice and other
  staples for Pettah and Marandagahamula. `Vegetables Wholesale Prices (...)` files (Sundays in the sample) start
  with the vegetable table. Later pages repeat it in Sinhala.
- Each market column has its own date, which can be a day older than the bulletin.
- Only the seven files above were read, so the dates on which markets were added are not known.
- Several listing rows link to bare folders or to files in the wrong month folder.

**Weekly (checked 2026-12-13, week 47 of 2026):** also per market. Tables 01-13 give min-max by location (about 30
locations) for rice, subsidiary crops, vegetables (wholesale and retail), fruits, fish, dried fish and meat;
Table 16 gives farmgate prices by producing area. Some cells print as `######` in the PDF itself.

## URL patterns
- Weekly: `https://www.harti.gov.lk/assets/pdf/food_price/weekly/eng/{YYYY}/weekly_{NN}_{YYYY}_Eng.pdf`
  (2025) or free-form `.../eng/2026/Final English Bulletin - week 34.pdf` (2026; naming changes -> scrape the listing page).
- Monthly: `.../monthly/eng/{YYYY}/{Month}_{YYYY}.pdf` (2016-2024); `.../eng/2025/Monthly Food Commodity Bulletin - January 2025.pdf`.
- Daily: `.../daily/eng/{YYYY}/{Month}/...` (several naming patterns).
- Listing pages carry typos (e.g. a week-19 end date "2029-05-14"), so dates must be derived and checked, not trusted.

## Access
`robots.txt` returns 404 and the listing pages answered our honest User-Agent with 200. No terms of use were found
on the two listing pages beyond a copyright notice, so ask HARTI before redistributing the data.
