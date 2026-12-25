# Changelog

## [Unreleased]

- Shorten the path from area selection to results across analysis, comparison, trends and maps. Add mobile navigation, labelled valuation and coverage cards, grouped CSV previews, guide shortcuts and clearer Hebrew instructions. Support alternate locality spellings and paged coverage results, preserve Leaflet styling on redraw, and test search and keyboard navigation.

- Put budget and location first, flag unfinished locality choices, and surface saved areas, filter alternatives and quarterly trends. Add direct access to a single locality and labelled mobile cards for sales and favorites. Keep estimates visible and bring valuation and search restoration within reach. Update the Hebrew guide.
- Integrate the budget tools in the local national preview. Restore the ordinary analysis view from quarterly reports, show the correct localities, refresh shared searches when the link changes and clear stale asking prices. Update the Hebrew guide, asset versions and regression checks.
- Apply the same price review controls to budget searches and regional map comparisons.
- Verify budget map row identities across enriched snapshots. Add editable polygons, exclusions, multiple radii, reusable areas and consistent partial-sale controls for area comparisons.
- Link filtered results to quarterly analysis and valuation. Compare single-filter changes in one locality scan, and show asking-price percentiles and distributions over the selected comparable sales.
- Filter and rank budget results by the 2021 CBS socioeconomic cluster at each mapped point, using 2011 boundaries. Show missing coverage, small samples, area details and exports. Extend map, filter, valuation and navigation regression checks.
- Simplify budget filters and add linked map and table views, full-screen and viewport searches, price labels, distributions, local favorites and shareable searches. Stream large results by locality with optional gzip.
- Compare saved regions and add on-demand maps for analysis, addresses, valuation, cities and block trends. Add block metrics, a compact historical parcel index and regression checks for coverage, map records and compressed responses.
- Open budget results on a transaction map with zoom-based clustering, on-demand sale details, navigation between overlapping sales and explicit location coverage. Reuse the offline index, retain the summary layer and test clustering and individual sale lookups.
- Search budget sales inside a drawn polygon or a radius around a pin or local address. Add location confidence, selectable map metrics and neighborhood and street hints from a compact offline GovMap index. Include repeatable coverage checks and spatial regression tests.
- Add radius, population, authority and metro filters to local budget searches, map results and select CBS statistical areas across cities using a simplified on-demand layer. Display prices per square metre in whole shekels.
- Separate future construction and flag price and area issues in budget searches. Show sample sizes, room-level metrics and sales, below-threshold localities, target budgets and 5%/10% scenarios from the same scan, with accessible labels and Excel export.
- Add a budget search with 2023 CBS locality filters, transaction comparisons, room breakdowns, paged sales and Excel export. Read existing city files in batches without duplicating the national dataset.

- Screen full and partial sales against local comparisons. Make reviewed prices optional in analysis, comparisons, address search and valuation. Mark corrections with orange diamonds and preserve the reported amounts in exports. Document [the screening rules, API and index rebuild](reports/price_audit/README.md).
- Audit excluded partial sales and extreme full-sale prices against comparable local sales and declared amounts. Record comparison counts, sensitivity checks and conflicts with the older snapshot without modifying source records.
- Exclude extreme whole-property estimates from partial sales across price analyses, including when outlier trimming is off. Preserve reported amounts, shares and transaction counts, and explain exclusions in transaction views and CSV exports.
- Keep full sales as the default. For partial sales, use proportional whole-property values in price filters, charts and comparisons. Show reported amounts and calculated values in transaction views and exports, excluding invalid shares from price calculations.
- Check 26 remaining street pairs against official names, synonyms and parcel evidence. Merge nine pairs, keep sixteen separate and flag the conflicting addresses in Ahuzat Barak for review.
- Audit every locality in the base and MCP snapshots against street codes, parcels and address labels. Merge reviewed spellings by city, including Tagore in Tel Aviv, preserve saved selections and report uncertain pairs separately.
