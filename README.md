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
