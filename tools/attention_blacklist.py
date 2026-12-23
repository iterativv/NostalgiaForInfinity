#!/usr/bin/env python3
"""Blacklist coins for new entries while online talk about them is unusually high.

The script runs outside the strategy. It reads daily mention counts from the AssetFeed API,
and writes configs/blacklist-<exchange>-attention.json: the project blacklist plus the coins
whose latest counted day stands out. See tools/attention_blacklist.md.

Example:
  ASSETFEED_API_KEY=... python3 tools/attention_blacklist.py --exchange binance --coins DOGE WIF 1000PEPE
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from datetime import datetime
from datetime import timezone
from pathlib import Path

API_URL = "https://api.assetfeed.com/api/v2/"
REPO_ROOT = Path(__file__).resolve().parent.parent
# The API accepts only these windows, more than 7 days needs a key that includes them
DAYS_CHOICES = (7, 14, 30, 90, 180, 365)
# With fewer earlier days a quiet weekend could pull the median down to weekend level
MIN_BASELINE_DAYS = 5
# The newest day is usually a day or two behind, anything much older says nothing about today
MAX_AGE_DAYS = 4
JSON_STRING = r'("(?:\\.|[^"\\])*")'


class ApiError(Exception):
  def __init__(self, message, stop=False):
    super().__init__(message)
    self.stop = stop


def parse_jsonc(text):
  """Read the JSON with comments and trailing commas that freqtrade accepts."""
  text = re.sub(JSON_STRING + r"|//[^\n]*|/\*[\s\S]*?\*/", lambda m: m.group(1) or "", text)
  text = re.sub(JSON_STRING + r"|,(?=\s*[\]}])", lambda m: m.group(1) or "", text)
  return json.loads(text)


def api_get(endpoint, params, key, opener):
  url = f"{API_URL}{endpoint}?{urllib.parse.urlencode(params)}"
  headers = {"Authorization": f"Bearer {key}", "User-Agent": "nfi-attention-blacklist"}
  try:
    with opener(urllib.request.Request(url, headers=headers), timeout=30) as response:
      payload = json.load(response)
  except urllib.error.HTTPError as error:
    try:
      detail = json.load(error)["error"]
      code, message = detail["code"], detail["message"]
    except (ValueError, KeyError, TypeError):
      code, message = None, error.reason
    message = refusal(error.code, code) or message
    # A refused key or a used up limit will refuse every other coin too
    raise ApiError(f"HTTP {error.code}: {message}", stop=error.code in (401, 403, 429)) from error
  except (OSError, ValueError) as error:
    raise ApiError(f"request failed: {error}") from error
  if not isinstance(payload, dict) or not payload.get("success"):
    raise ApiError(f"unexpected answer from {endpoint}")
  return payload["data"]


def refusal(status, code):
  """Say what the user can do when the API refuses the key, or return None for other errors."""
  if status == 401:
    return "the API key was not accepted, check ASSETFEED_API_KEY"
  if status == 403:
    if code == "tier_restricted":
      return "this key does not include that many days, use --days 7"
    return "this key has no access to the data right now"
  if status == 429:
    if code in ("rate_limited", "too_many_invalid_keys"):
      return "too many requests for now, try again later"
    return "this key has no requests left for now"
  return None


def lookup_symbol(coin):
  """1000PEPE and kPEPE are contracts on PEPE."""
  return re.sub(r"^(1(000)+|k)(?=[A-Z])", "", coin).upper()


def find_coin(symbol, key, opener):
  found = api_get("search_cryptos", {"query": symbol}, key, opener)
  matches = [c for c in found if str(c.get("symbol", "")).upper() == symbol]
  if not matches:
    raise ApiError("no coin with this symbol, give it as SYMBOL=slug")
  # The search returns the highest ranked coin first
  return matches[0]["symbol"]


def judge(series, today, ratio, min_mentions):
  """Compare the latest counted day with the median of the earlier ones."""
  # null means there is no number for that day, it is not a zero
  days = sorted((p["date"], p["value"]) for p in series if p.get("value") is not None)
  if not days:
    return False, "no counted days"
  latest_day, latest = days[-1]
  if (today - date.fromisoformat(latest_day)).days > MAX_AGE_DAYS:
    return False, f"newest day is {latest_day}, too old to use"
  earlier = [value for _, value in days[:-1]]
  if len(earlier) < MIN_BASELINE_DAYS:
    return False, f"only {len(earlier)} earlier days counted, not compared"
  usual = statistics.median(earlier)
  spike = latest >= min_mentions and latest >= ratio * usual
  return spike, f"{latest_day}: {latest} mentions, usual {usual:g}"


def build_config(base_text, coins):
  config = parse_jsonc(base_text)
  if coins:
    names = sorted({name for coin in coins for name in (coin, lookup_symbol(coin))})
    pattern = f"({'|'.join(re.escape(name) for name in names)})/.*"
    config["exchange"]["pair_blacklist"].append(pattern)
  return config


def read_cache(path):
  try:
    cache = json.loads(path.read_text(encoding="utf-8"))
    return cache if isinstance(cache, dict) else {}
  except (OSError, ValueError):
    return {}


def write_if_changed(path, text):
  if path.exists() and path.read_text(encoding="utf-8") == text:
    return False
  path.parent.mkdir(parents=True, exist_ok=True)
  temporary = path.with_name(path.name + ".tmp")
  temporary.write_text(text, encoding="utf-8", newline="\n")
  os.replace(temporary, path)
  return True


def parse_args(argv):
  parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
  parser.add_argument("--exchange", required=True, help="reads configs/blacklist-<exchange>.json")
  parser.add_argument("--coins", required=True, nargs="+", metavar="COIN[=slug]", help="as named in your pairs")
  parser.add_argument("--ratio", type=float, default=2.0, help="block at this multiple of the usual day (default 2)")
  parser.add_argument("--min-mentions", type=int, default=50, help="ignore days below this count (default 50)")
  parser.add_argument(
    "--days", type=int, default=7, choices=DAYS_CHOICES, help="days of counts to compare (default 7)"
  )
  return parser.parse_args(argv)


def main(argv=None, opener=urllib.request.urlopen, today=None):
  args = parse_args(argv)
  today = today or datetime.now(timezone.utc).date()
  key = os.environ.get("ASSETFEED_API_KEY", "").strip()
  base = REPO_ROOT / "configs" / f"blacklist-{args.exchange}.json"
  output = base.with_name(f"blacklist-{args.exchange}-attention.json")
  cache_path = REPO_ROOT / "user_data" / "attention_cache.json"
  if not key:
    print("Set the ASSETFEED_API_KEY environment variable.", file=sys.stderr)
    return 2
  if not base.is_file():
    print(f"No blacklist at {base}", file=sys.stderr)
    return 2

  cache = read_cache(cache_path)
  blocked = []
  failed = False
  stopped = False
  for item in args.coins:
    coin, _, slug = item.partition("=")
    entry = cache.get(coin, {})
    if slug and slug != entry.get("slug"):
      entry = {"slug": slug}
    # Counts are daily, so one successful request per coin per day is enough
    if (entry.get("fetched") != today.isoformat() or entry.get("days") != args.days) and not stopped:
      try:
        if not entry.get("slug"):
          entry["slug"] = find_coin(lookup_symbol(coin), key, opener)
        params = {"class": "crypto", "identifier": entry["slug"], "kind": "mentions", "days": args.days}
        chart = api_get("get_chart_data", params, key, opener)
        entry["slug"], entry["series"] = chart["asset"]["identifier"], chart["series"]
        entry["fetched"], entry["days"] = today.isoformat(), args.days
      except ApiError as error:
        print(f"{coin}: {error}", file=sys.stderr)
        failed = True
        stopped = error.stop
    if entry:
      cache[coin] = entry
    spike, note = judge(entry.get("series", []), today, args.ratio, args.min_mentions)
    if spike:
      blocked.append(coin)
    verdict = "ok" if entry.get("fetched") == today.isoformat() else "not checked"
    print(f"{coin} ({entry.get('slug', 'unknown')}): {note} -> {'BLOCKED' if spike else verdict}")

  write_if_changed(cache_path, json.dumps(cache, indent=1) + "\n")
  header = f"// Written by tools/attention_blacklist.py from {base.name}. Do not edit, it is overwritten.\n"
  config = build_config(base.read_text(encoding="utf-8"), blocked)
  changed = write_if_changed(output, header + json.dumps(config, indent=2) + "\n")
  state = "changed, reload the bot config to apply it" if changed else "unchanged"
  print(f"{output.name}: {len(blocked)} coin(s) blocked, file {state}.")
  return 1 if failed else 0


if __name__ == "__main__":
  sys.exit(main())
