import io
import json
import re
import urllib.error
import urllib.parse
from datetime import date
from datetime import timedelta

import pytest

from tools import attention_blacklist as ab

TODAY = date(2026, 3, 18)
BASE = """{
  // project blacklist
  "exchange": {
    "pair_blacklist": [
      "(BNB)/.*", // see https://example.invalid/notes
      /* leveraged */
      ".*(UP|DOWN)/.*",
    ]
  }
}
"""


def series(values, end=TODAY - timedelta(days=2)):
  start = end - timedelta(days=len(values) - 1)
  return [{"date": (start + timedelta(days=i)).isoformat(), "value": v} for i, v in enumerate(values)]


class FakeApi:
  def __init__(self, charts, coins=None, errors=None):
    self.charts = charts
    self.coins = coins or {"DOGE": "dogecoin", "SOL": "solana", "PEPE": "pepe"}
    self.errors = errors or {}
    self.calls = []

  def __call__(self, request, timeout):
    url = urllib.parse.urlparse(request.full_url)
    name = url.path.rsplit("/", 1)[-1]
    params = dict(urllib.parse.parse_qsl(url.query))
    self.calls.append((name, params, request.get_header("Authorization")))
    key = params.get("query") or params.get("identifier")
    if key in self.errors:
      status, code = self.errors[key]
      body = json.dumps({"success": False, "error": {"code": code, "message": code}}).encode()
      raise urllib.error.HTTPError(request.full_url, status, code, {}, io.BytesIO(body))
    if name == "search_cryptos":
      data = [{"symbol": key, "name": key}] if key in self.coins else []
    else:
      # the chart endpoint takes a symbol or a slug and answers with the slug
      slug = self.coins.get(key, key)
      data = {"asset": {"class": "crypto", "identifier": slug, "name": slug}, "series": self.charts[slug]}
    return io.BytesIO(json.dumps({"success": True, "data": data}).encode())


@pytest.fixture
def repo(tmp_path, monkeypatch):
  (tmp_path / "configs").mkdir()
  (tmp_path / "configs" / "blacklist-binance.json").write_text(BASE, encoding="utf-8")
  monkeypatch.setattr(ab, "REPO_ROOT", tmp_path)
  monkeypatch.setenv("ASSETFEED_API_KEY", "test-key")
  return tmp_path


def run(api, *args, today=TODAY):
  return ab.main(["--exchange", "binance", "--coins", *args], opener=api, today=today)


def blacklist(repo):
  text = (repo / "configs" / "blacklist-binance-attention.json").read_text(encoding="utf-8")
  return ab.parse_jsonc(text)["exchange"]["pair_blacklist"]


def blocked(repo, pair):
  # freqtrade matches blacklist entries as case-insensitive full-match regexes
  return any(re.fullmatch(p, pair, re.IGNORECASE) for p in blacklist(repo))


def test_spike_is_added_next_to_the_project_entries(repo):
  api = FakeApi({"dogecoin": series([100, 110, 90, 105, 95, 100, 260]), "solana": series([500] * 7)})

  assert run(api, "DOGE", "SOL") == 0

  assert blocked(repo, "DOGE/USDT")
  assert blocked(repo, "DOGE/USDT:USDT")
  assert not blocked(repo, "SOL/USDT")
  assert blocked(repo, "BNB/USDT")
  assert blocked(repo, "XYZUP/USDT")


def test_requests_seven_days_with_the_key_from_env(repo):
  api = FakeApi({"dogecoin": series([100] * 7)})

  run(api, "DOGE")

  assert [c[0] for c in api.calls] == ["search_cryptos", "get_chart_data"]
  assert api.calls[1][1] == {"class": "crypto", "identifier": "DOGE", "kind": "mentions", "days": "7"}
  assert api.calls[1][2] == "Bearer test-key"


def test_same_day_rerun_uses_the_cache(repo):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 100, 300])})

  run(api, "DOGE")
  run(api, "DOGE")

  assert len(api.calls) == 2
  assert blocked(repo, "DOGE/USDT")


def test_next_day_refetches_chart_only_and_lifts_the_block(repo):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 100, 300])})
  run(api, "DOGE")

  api.charts["dogecoin"] = series([100, 100, 100, 100, 100, 300, 100], end=TODAY - timedelta(days=1))
  run(api, "DOGE", today=TODAY + timedelta(days=1))

  assert [c[0] for c in api.calls][2:] == ["get_chart_data"]
  assert not blocked(repo, "DOGE/USDT")


def test_picks_up_changes_of_the_project_list(repo):
  api = FakeApi({"dogecoin": series([100] * 7)})
  run(api, "DOGE")
  (repo / "configs" / "blacklist-binance.json").write_text(
    '{"exchange": {"pair_blacklist": ["(NEW)/.*"]}}', encoding="utf-8"
  )

  run(api, "DOGE")

  assert blacklist(repo) == ["(NEW)/.*"]


@pytest.mark.parametrize("last_day", range(7))
def test_quiet_weekends_never_make_a_spike(repo, last_day):
  end = date(2026, 3, 9) + timedelta(days=last_day)  # Monday .. Sunday
  days = [end - timedelta(days=6 - i) for i in range(7)]
  values = [250 if d.weekday() >= 5 else 850 + 40 * d.weekday() for d in days]
  api = FakeApi({"dogecoin": series(values, end=end)})

  run(api, "DOGE", today=end + timedelta(days=2))

  assert not blocked(repo, "DOGE/USDT")


def test_null_days_are_skipped_not_counted_as_zero(repo):
  # with zeros for the nulls the median would be 100 and 230 would count as a spike
  api = FakeApi({"dogecoin": series([None, 200, 200, 200, 200, 200, 230])})

  run(api, "DOGE", "--ratio", "2")

  assert not blocked(repo, "DOGE/USDT")


def test_null_latest_day_falls_back_to_the_last_counted_day(repo):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 300, None])})

  run(api, "DOGE")

  assert blocked(repo, "DOGE/USDT")


def test_too_few_counted_days_means_no_block(repo):
  api = FakeApi({"dogecoin": series([None, None, 100, 100, 100, 100, 900])})

  run(api, "DOGE")

  assert not blocked(repo, "DOGE/USDT")


def test_small_numbers_are_ignored(repo):
  api = FakeApi({"dogecoin": series([2, 2, 2, 2, 2, 2, 20])})

  run(api, "DOGE")

  assert not blocked(repo, "DOGE/USDT")


def test_old_data_blocks_nothing(repo):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 100, 900], end=TODAY - timedelta(days=9))})

  run(api, "DOGE")

  assert not blocked(repo, "DOGE/USDT")


def test_multiplier_contracts_are_looked_up_without_the_prefix(repo):
  api = FakeApi({"pepe": series([100, 100, 100, 100, 100, 100, 900])})

  run(api, "1000PEPE")

  assert api.calls[0][1] == {"query": "PEPE"}
  assert blocked(repo, "1000PEPE/USDT:USDT")
  assert blocked(repo, "PEPE/USDT")


def test_slug_can_be_given_by_hand(repo):
  api = FakeApi({"solana": series([100] * 7)})

  run(api, "SOL=solana")

  assert [c[0] for c in api.calls] == ["get_chart_data"]


def test_unknown_coin_is_reported_and_the_rest_still_runs(repo, capsys):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 100, 300])})

  assert run(api, "NOPE", "DOGE") == 1

  assert "NOPE" in capsys.readouterr().err
  assert blocked(repo, "DOGE/USDT")


def test_refused_request_stops_calling_and_keeps_fresh_cached_blocks(repo, capsys):
  api = FakeApi({"dogecoin": series([100, 100, 100, 100, 100, 100, 300]), "solana": series([100] * 7)})
  run(api, "DOGE", "SOL")
  api.errors = {"dogecoin": (429, "too_many_requests")}
  api.calls.clear()

  assert run(api, "DOGE", "SOL", today=TODAY + timedelta(days=1)) == 1

  assert len(api.calls) == 1
  assert blocked(repo, "DOGE/USDT")
  assert blocked(repo, "BNB/USDT")
  assert "no requests left" in capsys.readouterr().err


@pytest.mark.parametrize(
  "status, code, expected",
  [
    (401, "invalid_api_key", "the API key was not accepted"),
    (401, "unauthenticated", "the API key was not accepted"),
    (403, "tier_restricted", "use --days 7"),
    (429, "credits_exhausted", "no requests left"),
    (429, "insufficient_credits", "no requests left"),
    (429, "member_limit_reached", "no requests left"),
    (429, "rate_limited", "try again later"),
  ],
)
def test_refused_key_gets_a_clear_message(repo, capsys, status, code, expected):
  api = FakeApi({}, errors={"DOGE": (status, code)})

  assert run(api, "DOGE", "SOL") == 1

  out = capsys.readouterr()
  assert expected in out.err
  assert len(api.calls) == 1
  assert "-> not checked" in out.out
  assert "-> ok" not in out.out


def test_days_can_be_raised_and_a_new_value_refetches(repo):
  api = FakeApi({"dogecoin": series([100] * 14)})
  run(api, "DOGE")

  run(api, "DOGE", "--days", "14")

  assert [c[1].get("days") for c in api.calls if c[0] == "get_chart_data"] == ["7", "14"]


def test_missing_key_writes_nothing(repo, monkeypatch):
  monkeypatch.delenv("ASSETFEED_API_KEY")

  assert run(FakeApi({}), "DOGE") == 2

  assert not (repo / "configs" / "blacklist-binance-attention.json").exists()


def test_missing_project_list_writes_nothing(repo):
  (repo / "configs" / "blacklist-binance.json").unlink()

  assert run(FakeApi({}), "DOGE") == 2

  assert not (repo / "configs" / "blacklist-binance-attention.json").exists()


def test_every_project_blacklist_can_be_read():
  from pathlib import Path

  files = sorted((Path(__file__).parents[2] / "configs").glob("blacklist-*.json"))
  assert files
  for path in files:
    assert ab.parse_jsonc(path.read_text(encoding="utf-8"))["exchange"]["pair_blacklist"]
