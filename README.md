# Jersey homes

A family map of Jersey rental homes on the government primary school catchment map, with notes from school visits.

- **App:** https://ro2778.github.io/jersey-app/ (add it to your phone's home screen to install it).
- `data/homes.json`: rental homes from Places.je, updated by a weekly search.
- `data/user.json`: shared school notes and starred homes.
- `data/catchments.txt`: simplified catchment outlines from the gov.je catchment map.

Rents, catchments and availability change: always check the advert and the official catchment finder.

## Updating the app
After changing the code, bump `v` in `version.json`. Open copies of the app then show a "new version, tap to refresh" banner. New homes and notes load on their own when the app comes back to the screen.
When bumping the version, also update the `?v=` on `app.js` in `index.html` so phones fetch the new script straight away.

## Weekly update script
`python3 tools/update.py` reads Places.je, adds new rentals to `data/homes.json`, tracks asking-price changes and status (under offer / let), records how many days each home was listed before it went (`daysOnMarket`), and saves each home's description (`data/details/<id>.json`) and up to 8 photos, at least 4 of them indoor where the advert has them (`photos/<id>/`). It needs network access to places.je, cdn.places.je and utility.arcgis.com. It prints a JSON report; homes whose agent hid the address are listed under `needsLocation` for a person (or Claude) to place by hand.

It also refreshes `data/forsale.json`: houses for sale (3–5 beds, £450k–£1.2m, garden and parking mentioned, Preferred or Check catchment) that have been on the market 3+ months, cut in price by 5%+, or are empty, so the owners might agree to let them. Rentals already advertised by their owners are left out. The app shows them as purple dots with a recommended rent of about 4.5% of the asking price a year (range 4–5%) and the time on the market. `MANUAL_SALE` in the script adds houses picked by hand. Report keys: `saleCount`, `saleNew`, `saleGone`, `salePriceChanges`.

Places' search now ignores its `listingType` filter and returns rentals and sales mixed (about 96 pages in Dec 2026), so the script reads every page until `has_next_page` is false.
