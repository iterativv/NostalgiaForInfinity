from collections import defaultdict
from unittest.mock import MagicMock

import pandas as pd
import pytest
from freqtrade.enums import TradingMode

from NostalgiaForInfinityX8 import NostalgiaForInfinityX8
from tests.unit import test_NFIX8_v4_grind_funding as funding_tests

adjust = funding_tests.adjust
fill = funding_tests.fill
v4_case = funding_tests.v4_case


@pytest.fixture
def level():
  return 1


@pytest.fixture
def g28_case(v4_case):
  strategy, trade, _ = v4_case
  if trade.is_short:
    pytest.skip("g28 is long only")

  def signal(*args):
    strategy._grind_entry_tag = "g28"
    return True

  strategy.system_v4_grind_1_use_derisk = False
  strategy.long_grind_entry_v4 = MagicMock(side_effect=signal)
  return v4_case


@pytest.mark.parametrize("scenario", ["off", "dip", "exact_dip", "shallow_dip", "grind_open", "weak_trend"])
def test_g28_deep_dip_grind_entry(scenario):
  strategy = NostalgiaForInfinityX8.__new__(NostalgiaForInfinityX8)
  strategy.system_v4_grind_g28_enable = scenario != "off"
  strategy._grind_entry_tag = ""
  # Only the g28 columns are set; every other block reads NaN and stays false.
  candle = defaultdict(
    lambda: float("nan"),
    {
      "protections_long_global": True,
      "enter_long": False,
      "close": {"shallow_dip": 91.0, "exact_dip": 90.0}.get(scenario, 89.0),
      "high_max_12_4h": 100.0,
      "ADX_14_4h": 20.0 if scenario == "weak_trend" else 30.0,
      "RSI_14_15m": 30.0,
      "RSI_3_1h": 30.0,
      "RSI_3_4h": 30.0,
      "ROC_9_1h": -5.0,
      "ROC_9_4h": -5.0,
      "STOCHRSIk_14_14_3_3_4h": 30.0,
    },
  )
  num_open_grinds_and_buybacks = 1 if scenario == "grind_open" else 0

  result = strategy.long_grind_entry_v4(candle, candle, num_open_grinds_and_buybacks, -0.05, -0.05, 0.0, False)

  # g28 needs the switch, no grind open, a close at least 10% under the 2 day high and the 4h ADX above 23.
  fires = scenario in ("dip", "exact_dip")
  assert result is fires
  assert strategy._grind_entry_tag == ("g28" if fires else "")


def test_g28_keeps_its_size_after_a_fallback_tag(g28_case):
  strategy, trade, _ = g28_case
  for n, stake in ((4, 0.10), (5, 0.05)):
    setattr(strategy, f"system_v4_grind_{n}_enable", True)
    for market in ("spot", "futures"):
      name = f"system_v4_grind_{n}_stakes_{market}"
      setattr(strategy, name, [stake] * len(getattr(strategy, name)))
  # grind 4 fires its own fallback and replaces the tag, grind 5 only has the cached g28 signal.
  candle = {
    "close": 86.0,
    "RSI_3": 6.0,
    "RSI_3_15m": 11.0,
    "RSI_14": 29.0,
    "EMA_20": 95.0,
    "AROONU_14": 100.0,
  }
  strategy.dp._set_cached_df(trade.pair, "5m", pd.DataFrame([candle, candle]), strategy.config["candle_type_def"])

  # 50 is the plain grind 5 size and 75 the g28 size, grind 1 (225) and grind 4 (100) never fit.
  assert adjust(g28_case, 60.0 / trade.leverage) is None
  assert adjust(g28_case, 80.0 / trade.leverage) == (pytest.approx(75.0 / trade.leverage), "grind_5_entry g28")


def test_g28_limit_counts_filled_orders_only(g28_case):
  strategy, trade, _ = g28_case
  proposal = (pytest.approx(225.0 / trade.leverage), "grind_1_entry g28")

  # Proposals without an order, as in the paused state, and a canceled order use no quota.
  for _ in range(3):
    assert adjust(g28_case, 1000.0) == proposal
  fill(trade, trade.entry_side, 1.0, 100.0, "grind_1_entry g28", filled=0.0)
  assert adjust(g28_case, 1000.0) == proposal

  fill(trade, trade.entry_side, 1.0, 100.0, "grind_1_entry g28")
  assert adjust(g28_case, 1000.0) is None


@pytest.mark.parametrize("derisk_level", [1, 2, 3, 4])
def test_g28_after_a_derisk_in_spot_only(g28_case, derisk_level):
  strategy, trade, _ = g28_case
  proposal = (pytest.approx(225.0 / trade.leverage), "grind_1_entry g28")

  fill(trade, trade.exit_side, 0.1, 100.0, f"derisk_level_{derisk_level}")
  result = adjust(g28_case, 1000.0)
  # Spot skips g28 once a de-risk has sold part of the trade, futures keeps it.
  if trade.trading_mode == TradingMode.SPOT:
    assert result is None or not result[1].endswith(" g28")
  else:
    assert result == proposal


def test_g28_order_is_sold_as_its_grind(g28_case):
  strategy, trade, _ = g28_case
  strategy.long_grind_entry_v4 = MagicMock(return_value=False)
  strategy.system_v4_grind_1_use_derisk = True
  trade.orders[-1].ft_order_tag = "grind_1_entry g28"

  result = adjust(g28_case, 1000.0)

  assert result == (pytest.approx(-100.0 / trade.leverage), f"grind_1_derisk {trade.orders[-1].id}")


@pytest.mark.parametrize(
  ("tag", "price", "limit", "fires"),
  [
    ("grind_1_entry", 100.0, -90.0, True),  # plain grind, the whole -98 counts
    ("grind_1_entry g28", 100.0, -90.0, False),  # the -14 of g28 is left out, -84 is over the level
    ("grind_1_entry g28", 100.0, -80.0, True),  # -84 of the rest of the trade is enough
    ("grind_1_entry g28", 85.0, -83.5, False),  # a g28 profit still counts, -83
  ],
)
@pytest.mark.parametrize("derisk_level", [1, 2, 3, 4])
def test_derisk_levels_leave_out_an_open_g28_loss(g28_case, derisk_level, tag, price, limit, fires):
  strategy, trade, _ = g28_case
  strategy.long_grind_entry_v4 = MagicMock(return_value=False)
  strategy.derisk_enable = True
  setattr(strategy, f"system_v4_derisk_level_{derisk_level}_enable", True)
  # The first entry is 1000, the limit is the loss in stake where the level starts.
  for market in ("spot", "futures"):
    setattr(strategy, f"system_v4_derisk_level_{derisk_level}_{market}", [0.0, limit * trade.leverage / 1000.0])
  order = trade.orders[-1]
  order.ft_order_tag = tag
  order.price = order.average = price
  trade.recalc_trade_from_orders()

  result = adjust(g28_case, 1000.0)

  assert (result is not None) is fires
  if fires:
    assert result[1] == f"derisk_level_{derisk_level}"


@pytest.mark.parametrize(
  ("custom_close_fee", "limit"),
  [
    (None, -116.66667),  # the first entry alone is at -116.54
    (0.001, -117.1),  # and at -116.98 with the custom close fee
  ],
)
def test_derisk_levels_leave_out_the_g28_fees(g28_case, custom_close_fee, limit):
  strategy, trade, _ = g28_case
  strategy.long_grind_entry_v4 = MagicMock(return_value=False)
  strategy.custom_fee_close_rate = custom_close_fee
  strategy.derisk_enable = True
  strategy.system_v4_derisk_level_1_enable = True
  for market in ("spot", "futures"):
    setattr(strategy, f"system_v4_derisk_level_1_{market}", [0.0, limit * trade.leverage / 1000.0])
  trade.fee_open = trade.fee_close = 0.0005
  trade.orders[1].filled = 0.0
  order = trade.orders[-1]
  order.amount = order.filled = 3.33
  order.price = order.average = 90.0
  trade.recalc_trade_from_orders()
  case = (strategy, trade, 88.44)

  order.ft_order_tag = "grind_1_entry g28"
  assert adjust(case, 1000.0) is None

  order.ft_order_tag = "grind_1_entry"
  assert adjust(case, 1000.0)[1] == "derisk_level_1"


def test_derisk_level_3_near_liquidation_ignores_the_g28_rule(g28_case):
  strategy, trade, _ = g28_case
  if trade.leverage == 1.0:
    pytest.skip("liquidation is futures only")
  strategy.long_grind_entry_v4 = MagicMock(return_value=False)
  strategy.derisk_enable = True
  strategy.system_v4_derisk_level_3_enable = True
  strategy.system_v4_derisk_level_3_futures = [0.0, -0.09 * trade.leverage]
  trade.orders[-1].ft_order_tag = "grind_1_entry g28"
  assert adjust(g28_case, 1000.0) is None

  strategy.system_v4_derisk_level_3_liquidation_enable = True
  trade.liquidation_price = 85.0

  assert adjust(g28_case, 1000.0)[1] == "derisk_level_3"


@pytest.mark.parametrize("tag", ["grind_1_entry", "grind_1_entry g28"])
def test_liquidation_derisk_tag_of_a_g28_order(g28_case, tag):
  strategy, _, _ = g28_case
  strategy.is_backtest_mode = MagicMock(return_value=True)
  trade = MagicMock(pair="ETH/USDT", is_short=False, leverage=3.0, amount=3.0, stake_amount=100.0)
  trade.get_custom_data.return_value = None
  orders = [
    MagicMock(id=10 + i, ft_order_tag=t, safe_price=p, safe_filled=1.0, order_filled_utc=i)
    for i, (t, p) in enumerate([("long_entry", 100.0), (tag, 90.0), ("grind_2_entry", 80.0)])
  ]
  orders[0].ft_order_tag, orders[1].safe_price = "grind_3_entry", 110.0

  result = strategy._liquidation_grind_derisk(trade, None, 60.0, 1.0, -50.0, -0.5, [], (orders,))

  assert result == (pytest.approx(-100.0 / 3.0), "grind_1_derisk 11")
