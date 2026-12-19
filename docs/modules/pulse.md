# Pulse

Screen code `11`. The Argentine economy at a glance:

- **Dollar quotes:** official, blue, MEP and CCL from DolarApi, with the blue's daily change. Wholesale, card and crypto quotes appear below the chart.
- **Chart:** blue vs official over the last 120 days (ArgentinaDatos), with the current gap.
- **Indicators:** country risk with its 120-session sparkline, and monthly CPI for the last 13 months plus the 12-month compound rate (ArgentinaDatos).
- **Crypto:** BTC and ETH in USD with their 24-hour change (CoinGecko).

All the APIs are public and keyless:

| Data | Refresh |
|---|---|
| Quotes | 10 min |
| Histories | 6 h |
| Country risk | 3 h |
| CPI | 12 h |

Responses are trimmed to the points the screen uses and cached in `.cache-gl/feed_*.json`.
