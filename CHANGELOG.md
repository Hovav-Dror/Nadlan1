# Changelog

## [Unreleased]

## 2026-12-25

- Make the illustrated address search and price map the default. Keep the previous layout at `/classic` and preserve saved `/street` links. Link the guide and budget search to the mortgage and rent-or-buy tools, with further reading in the guide. Document [release checks and rollback](reports/national_sources_2026_12_25/site.md).
- Compact mobile navigation and filter ranges. Open filters directly, bring saved areas and area selection into reach and show quarterly results as labelled cards. Fit chart labels and translate block map feedback. Verify both layouts, planning links and pending locality edits.
- Refresh the pilot address audit and check that reviewed exclusions stay in tables and exports without being plotted. Exercise address status in cached valuation reads.

- Shorten the path from area selection to results across analysis, comparison, trends and maps. Add mobile navigation, labelled valuation and coverage cards, grouped CSV previews, guide shortcuts and clearer Hebrew instructions. Support alternate locality spellings and paged coverage results, preserve Leaflet styling on redraw, and test search and keyboard navigation.

- Put budget and location first, flag unfinished locality choices, and surface saved areas, filter alternatives and quarterly trends. Add direct access to a single locality and labelled mobile cards for sales and favorites. Keep estimates visible and bring valuation and search restoration within reach. Update the Hebrew guide.

- Make advanced filters reachable throughout the site, carry address and map choices into the full tools, and explain the sources, coverage and price options.
- Integrate the budget tools in the local national preview. Restore the ordinary analysis view from quarterly reports, show the correct localities, refresh shared searches when the link changes and clear stale asking prices. Update the Hebrew guide, asset versions and regression checks.

- Screen full and partial sales against local comparisons. Make reviewed prices optional in analysis, comparisons, address search and valuation. Mark corrections with orange diamonds and preserve the reported amounts in exports. Document [the screening rules, API and index rebuild](reports/price_audit/README.md).
- Apply the same price review controls to budget searches and regional map comparisons.
- Verify budget map row identities across enriched snapshots. Add editable polygons, exclusions, multiple radii, reusable areas and consistent partial-sale controls for area comparisons.
- Link filtered results to quarterly analysis and valuation. Compare single-filter changes in one locality scan, and show asking-price percentiles and distributions over the selected comparable sales.
- Filter and rank budget results by the 2021 CBS socioeconomic cluster at each mapped point, using 2011 boundaries. Show missing coverage, small samples, area details and exports. Extend map, filter, valuation and navigation regression checks.

- Check 26 remaining street pairs against official names, synonyms and parcel evidence. Merge nine pairs, keep sixteen separate and flag the conflicting addresses in Ahuzat Barak for review.
- Audit excluded partial sales and extreme full-sale prices against comparable local sales and declared amounts. Record comparison counts, sensitivity checks and conflicts with the older snapshot without modifying source records.
- Switch the national site to the reviewed MCP release. Add 19,577 full addresses, 79,799 numeric floors and 42,496 descriptions across all enrichment rounds. Mark estimated addresses and floors independently in deal views, maps, valuations, budget results and CSV exports.
- Add a quick start, an option to exclude sales with estimates, per-city coverage and a Hebrew guide. Document the release build, checks and reversible Gunicorn switch in [the release notes](reports/national_sources_2026_12_25/release.md).
- Refresh the pilot address audit and add a national regression check for conflicting field evidence, CSV filtering, budget results and comparable sales.
- Exclude extreme whole-property estimates from partial sales across price analyses, including when outlier trimming is off. Preserve reported amounts, shares and transaction counts, and explain exclusions in transaction views and CSV exports.
- Audit every locality in the base and MCP snapshots against street codes, parcels and address labels. Merge reviewed spellings by city, including Tagore in Tel Aviv, preserve saved selections and report uncertain pairs separately.
- Verify Nadlan LaAm parcel links and sales via MCP even when the coverage tool times out. Add a separate checked snapshot with 848 addresses, 214 numeric floors and 1,585 floor descriptions. Label inferred house numbers in the app.
- Allow budget searches and valuations to include partial sales at proportional whole-property values. Keep full sales as the default, show original amounts and shares, and extend the budget map index and regression tests.
- Keep full sales as the default. For partial sales, use proportional whole-property values in price filters, charts and comparisons. Show reported amounts and calculated values in transaction views and exports, excluding invalid shares from price calculations.
- Cross-check national sales against the full Nadlan LaAm address index, gazetteer and archived transactions in a separate snapshot. Trace address and floor sources, distinguish street-only results, support renamed streets in Beit Shemesh, fix the GovMap link and add coverage, MCP and regression checks.
- Simplify budget filters and add linked map and table views, full-screen and viewport searches, price labels, distributions, local favorites and shareable searches. Stream large results by locality with optional gzip.
- Compare saved regions and add on-demand maps for analysis, addresses, valuation, cities and block trends. Add block metrics, a compact historical parcel index and regression checks for coverage, map records and compressed responses.
- Compare national sales with the GovMap archive, additional transaction data and address points. Record review candidates, source versions and matching limits without changing the active dataset.
- Open budget results on a transaction map with zoom-based clustering, on-demand sale details, navigation between overlapping sales and explicit location coverage. Reuse the offline index, retain the summary layer and test clustering and individual sale lookups.
- Audit national address and floor gaps and build a separate enriched snapshot from unique full sales in GovMap. Label inferred matches and show reported floor descriptions separately from numeric floors.
- Search budget sales inside a drawn polygon or a radius around a pin or local address. Add location confidence, selectable map metrics and neighborhood and street hints from a compact offline GovMap index. Include repeatable coverage checks and spatial regression tests.
- Add radius, population, authority and metro filters to local budget searches, map results and select CBS statistical areas across cities using a simplified on-demand layer. Display prices per square metre in whole shekels.
- Separate future construction and flag price and area issues in budget searches. Show sample sizes, room-level metrics and sales, below-threshold localities, target budgets and 5%/10% scenarios from the same scan, with accessible labels and Excel export.
- Return unused heap pages to Linux after idle city cache expiry, even without a subsequent request.
- Limit the default Gunicorn launch to two HTTP threads on startup and reload, with a 120-second worker timeout.
- Bound city caches to 80 MiB per worker by default and expire entries after five minutes. Reduce memory peaks with single-threaded Parquet batches and narrower address, valuation and comparison reads.
- Add a budget search with 2023 CBS locality filters, transaction comparisons, room breakdowns, paged sales and Excel export. Read existing city files in batches without duplicating the national dataset.
- Codex and Claude Code now require a changelog entry for every project change. The local Git hook checks the staged entry before committing.

## Git history

Reconstructed from 35 commits through `3618b56`. Dates are commit dates. Subjects are shortened or redacted where needed.

### 2026-12

- 2026-12-12 · `3618b56` — Keep transaction IDs consistent and base valuations and charts on eligible sales
- 2026-12-09 · `e95b827` — Merge pull request #5
- 2026-12-09 · `5e02222` — Suggest the apartments sold at an address in the valuation tab
- 2026-12-09 · `df7abbc` — Merge pull request #4
- 2026-12-09 · `566572c` — Merge street spellings that differ only in word order
- 2026-12-09 · `00285ab` — Add a non-binding property valuation tab
- 2026-12-09 · `89651e5` — Merge pull request #3
- 2026-12-09 · `a4e41a6` — Stop the page load from loading twenty whole cities for filter options
- 2026-12-09 · `f143f01` — Merge pull request #2
- 2026-12-09 · `1f16aab` — Add a city search field and list the major cities first
- 2026-12-09 · `e5466c3` — Merge pull request #1
- 2026-12-08 · `dafa540` — Cover all settlements from OVER bulk files, with stat areas and a repeat-sales index
- 2026-12-07 · `3c3c356` — Build the price-index regression without copying the design matrix
- 2026-12-07 · `feeecc1` — Keep at most 3 cities in the per-worker cache

### 2026-09

- 2026-09-29 · `cf32193` — Trim per-m² and per-room outliers in every tab and export
- 2026-09-29 · `2c60b0c` — Ignore placeholder areas in price per m² and trim the chosen metric
- 2026-09-29 · `39bc4ce` — Keep city polygons on the map after selecting a gush
- 2026-09-29 · `cb69cc8` — Add mix-adjusted price index and segment premiums; fix review bugs
- 2026-09-29 · `2942e5b` — Fix analysis calculations and add complete-selection insights
- 2026-09-20 · `062e189` — Fix stale results, input validation, navigation, and mobile controls
- 2026-09-20 · `edaa50e` — Fix shared links, chart completeness, filter isolation, and map coverage
- 2026-09-20 · `ec8e827` — Enable address lookup outside the OVER pilot
- 2026-09-20 · `6952bbf` — Add OVER transaction pilot, property history, and improved analysis workflows

### 2026-05

- 2026-05-14 · `08a3a28` — Add tracking script to frontend for app usage analytics
- 2026-05-14 · `a77d61c` — Update address handling and enhance Gush map interactions in real estate analysis
- 2026-05-14 · `f325e2d` — Add Gush map functionality and enhance data handling for real estate analysis
- 2026-05-14 · `3950023` — Update city chart auto-update label and enhance city picker styles
- 2026-05-14 · `c5c6da6` — Refine UI elements and improve filtering options for unknown attributes
- 2026-05-14 · `2372a8c` — Enhance Gush search functionality and improve filtering options
- 2026-05-14 · `c3c4835` — Update frontend for Hebrew localization and RTL support
- 2026-05-13 · `f4638c1` — Refactor backend services and enhance frontend UI for improved user experience
- 2026-05-13 · `3aa5c19` — Add new CSV file for repeat sale candidates in real estate analysis
- 2026-05-13 · `bbc29e4` — Enhance backend functionality and frontend UI for real estate analysis
- 2026-05-13 · `032d3cb` — Update manifest and README for S&amp;P 500 data; enhance frontend with new analysis workflows and UI improvements
- 2026-05-13 · `fe42224` — Initial commit: Nadlan real estate analysis platform
