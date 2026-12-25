# Changelog

## [Unreleased]

- Screen full and partial sales against local comparisons. Make reviewed prices optional in analysis, comparisons, address search and valuation. Mark corrections with orange diamonds and preserve the reported amounts in exports. Document [the screening rules, API and index rebuild](reports/price_audit/README.md).
- Audit excluded partial sales and extreme full-sale prices against comparable local sales and declared amounts. Record comparison counts, sensitivity checks and conflicts with the older snapshot without modifying source records.
- Exclude extreme whole-property estimates from partial sales across price analyses, including when outlier trimming is off. Preserve reported amounts, shares and transaction counts, and explain exclusions in transaction views and CSV exports.
- Keep full sales as the default. For partial sales, use proportional whole-property values in price filters, charts and comparisons. Show reported amounts and calculated values in transaction views and exports, excluding invalid shares from price calculations.
- Check 26 remaining street pairs against official names, synonyms and parcel evidence. Merge nine pairs, keep sixteen separate and flag the conflicting addresses in Ahuzat Barak for review.
- Audit every locality in the base and MCP snapshots against street codes, parcels and address labels. Merge reviewed spellings by city, including Tagore in Tel Aviv, preserve saved selections and report uncertain pairs separately.
