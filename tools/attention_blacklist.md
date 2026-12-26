# Attention blacklist

`attention_blacklist.py` keeps a coin out of new entries while online talk about it is unusually high.
It runs outside the strategy, needs only Python 3, and changes nothing unless you point your config at its output.

## What it does

1. Reads daily mention counts (7 days by default, see `--days`) for each coin you name, from the
   [AssetFeed API](https://assetfeed.com/market-data/api?utm_source=github&utm_medium=pr&utm_campaign=integrations&utm_content=NostalgiaForInfinity).
2. Compares the newest counted day with the median of the earlier days. A coin is blocked when that day has at
   least `--min-mentions` (default 50) and at least `--ratio` (default 2) times the usual count.
3. Writes `configs/blacklist-<exchange>-attention.json`: everything from `configs/blacklist-<exchange>.json`
   plus the blocked coins.

The output is the whole list because freqtrade does not join lists from several config files, the later file
replaces the earlier one.

## Setup

Get a key from AssetFeed and put it in `ASSETFEED_API_KEY`. Then run, from the repository root:

```bash
ASSETFEED_API_KEY=your_key python3 tools/attention_blacklist.py --exchange binance --coins DOGE WIF 1000PEPE
```

In your config, replace the blacklist entry in `add_config_files` with the new file:

```json
"../configs/blacklist-binance-attention.json",
```

Run the script once a day, for example from cron, and reload the bot config when it reports a change
(`/reload_config` in Telegram, or `docker compose restart freqtrade`):

```cron
30 6 * * * cd /path/to/NostalgiaForInfinity && ASSETFEED_API_KEY=your_key python3 tools/attention_blacklist.py --exchange binance --coins DOGE WIF 1000PEPE
```

Each run merges the current project blacklist again, so updates from the updater scripts are picked up.

## Days

`--days` sets how many days are compared: 7 (default), 14, 30, 90, 180 or 365. More than 7 days works only with a
key that includes them, otherwise the script says so and you can go back to 7.

## Coins

Write coins the way they appear in your pairs. `1000PEPE` and `kPEPE` are looked up as `PEPE`. Several coins can
share a ticker, the script takes the highest ranked one and prints which it used. To choose yourself, write
`SYMBOL=slug`, for example `SOL=solana`.

Answers are cached in `user_data/attention_cache.json`, so a coin is asked for once a day at most
(plus one lookup the first time). Name only the coins you care about.

## Limits

- Counts are daily and arrive late: the newest day can be the day before yesterday. This reacts to talk from a
  day or two ago, not to what is happening right now.
- A blacklisted pair gets no new trades. Trades that are already open are still managed by the strategy.
- A coin is not judged when fewer than 5 earlier days have a count, or when the newest day is more than 4 days old.
- If a request fails, the script uses what it cached, prints the error and exits with code 1. A coin it could not
  read today and did not block is printed as `not checked`.
- It only tracks how much a coin is talked about. It is not a trading signal and was not backtested.
