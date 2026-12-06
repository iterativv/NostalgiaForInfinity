"""V4 staged exits through the Freqtrade order, wallet and database lifecycle."""

import pytest

from tests.unit import test_NFIX8_v4_grind_entry_derisk as entry
from tests.unit import test_NFIX8_v4_grind_exit_modes as long_mode
from tests.unit import test_NFIX8_v4_grind_funding as funding
from tests.unit import test_NFIX8_v4_grind_quantity as quantity
from tests.unit import test_NFIX8_v4_short_grind_modes as short_mode

level = entry.level
v4_case = entry.v4_case
quantity_bot = entry.quantity_bot
entry_derisk_bot = entry.entry_derisk_bot
no_callback_errors = entry.no_callback_errors
PULLBACK = "system_v4_grind_exit_staged_pullback"
STAGED = {"nfi_advanced_mode": True, "nfi_parameters": {long_mode.MODE: "staged"}}
SIDES = [(False, 1.0), (False, 4.0), (True, 4.0)]


@pytest.fixture
def derisk_config(request):
  return STAGED | {"nfi_parameters": STAGED["nfi_parameters"] | getattr(request, "param", {})}


def fill_queue(trade, level, newest_size=0.125):
  """Append three unequal entries and a separate cohort that stays unprofitable."""
  ids = [trade.orders[-1].id]
  prices = (88.0, 78.0, 120.0, 64.0) if trade.is_short else (112.0, 122.0, 80.0, 256.0)
  for amount, price in zip((0.5, 0.25, newest_size), prices[:3], strict=True):
    funding.fill(trade, trade.entry_side, amount, price, f"grind_{level}_entry")
    ids.append(trade.orders[-1].id)
  funding.fill(trade, trade.entry_side, 0.125, prices[3], f"grind_{level % 5 + 1}_entry")
  return ids


def quote(bot, trade, rate, *, signal=True):
  """Drive an executable price with or without the native profit-exit candle filter."""
  setter = short_mode.set_short_rate if trade.is_short else quantity.set_rate
  setter(bot, trade, rate)
  if not signal:
    frame, _ = bot.strategy.dp.get_analyzed_dataframe(trade.pair, "5m")
    frame = frame.assign(RSI_3=50.0, RSI_14=50.0, WILLR_14=-50.0, STOCHRSIk_14_14_3_3=50.0)
    bot.strategy.dp._set_cached_df(trade.pair, "5m", frame, bot.config["candle_type_def"])


def tag(level, action, *ids):
  """Return the order reason along with its attributed entry IDs."""
  return " ".join((f"grind_{level}_exit_{action}", *(str(i) for i in ids)))


@pytest.mark.parametrize("v4_case", SIDES, indirect=True, ids=["spot", "futures-long", "futures-short"])
def test_staged_profit_steps_use_remaining_average_and_settle_newest_first(entry_derisk_bot, v4_case, level):
  bot, clock = entry_derisk_bot
  _, trade, _ = v4_case
  oldest, second, third, newest = fill_queue(trade, level)
  originals = entry.entry_records(trade)
  first_rate, second_rate = (88.0, 84.0) if trade.is_short else (112.0, 116.0)

  quote(bot, trade, 100.0)
  long_mode.assert_no_adjustment(bot, trade)
  quote(bot, trade, first_rate)
  order = entry.request_exit(bot, trade, "0.125", tag(level, "staged", newest))
  long_mode.assert_no_adjustment(bot, trade)
  entry.settle_exit(bot, trade, order, clock)
  trade = entry.reload_trade(trade)
  entry.assert_holdings(bot, trade, "7.875")

  quote(bot, trade, second_rate)
  order = entry.request_exit(bot, trade, "0.25", tag(level, "staged", third))
  entry.settle_exit(bot, trade, order, clock)
  trade = entry.reload_trade(trade)
  for quantity_text, entry_id, remainder in [("0.5", second, "7.125"), ("1", oldest, "6.125")]:
    quote(bot, trade, second_rate)
    order = entry.request_exit(bot, trade, quantity_text, tag(level, "staged", entry_id))
    entry.settle_exit(bot, trade, order, clock)
    entry.assert_holdings(bot, trade, remainder)
  quote(bot, trade, second_rate)
  long_mode.assert_no_adjustment(bot, trade)
  assert entry.entry_records(trade) == originals
  funding.fill(trade, trade.entry_side, 1.0, 100.0, f"grind_{level}_entry")
  quote(bot, trade, 100.0, signal=False)
  long_mode.assert_no_adjustment(bot, trade)
  entry.assert_holdings(bot, trade, "7.125")


@pytest.mark.parametrize("level", [5])
@pytest.mark.parametrize("v4_case", SIDES, indirect=True, ids=["spot", "futures-long", "futures-short"])
@pytest.mark.parametrize("derisk_config", [{}, {PULLBACK: 0.01}], indirect=True, ids=["default", "one-percent"])
def test_pullback_uses_persisted_favorable_extreme_without_profit_signal(entry_derisk_bot, v4_case, derisk_config):
  bot, clock = entry_derisk_bot
  _, trade, _ = v4_case
  oldest, second, third, newest = fill_queue(trade, 5)
  first_rate, best = (88.0, 80.0) if trade.is_short else (112.0, 124.0)
  quote(bot, trade, first_rate)
  order = entry.request_exit(bot, trade, "0.125", tag(5, "staged", newest))
  entry.settle_exit(bot, trade, order, clock)

  quote(bot, trade, best, signal=False)
  long_mode.assert_no_adjustment(bot, trade)
  trade = entry.reload_trade(trade)
  distance = derisk_config["nfi_parameters"].get(PULLBACK, 0.005)
  direction = 1 if trade.is_short else -1
  quote(bot, trade, best * (1 + direction * (distance - 0.0001)), signal=False)
  long_mode.assert_no_adjustment(bot, trade)

  quote(bot, trade, best * (1 + direction * distance), signal=False)
  order = entry.request_exit(bot, trade, "1.75", tag(5, "pullback", third, second, oldest))
  entry.settle_exit(bot, trade, order, clock)
  trade = entry.reload_trade(trade)
  quote(bot, trade, first_rate, signal=False)
  long_mode.assert_no_adjustment(bot, trade)
  entry.assert_holdings(bot, trade, "6.125")
  funding.fill(trade, trade.entry_side, 1.0, 100.0, "grind_5_entry")
  quote(bot, trade, 100.0, signal=False)
  long_mode.assert_no_adjustment(bot, trade)
  entry.assert_holdings(bot, trade, "7.125")


@pytest.mark.parametrize("level", [5])
@pytest.mark.parametrize("v4_case", SIDES, indirect=True, ids=["spot", "futures-long", "futures-short"])
def test_unexecutable_partial_step_remains_part_of_the_pullback_quantity(entry_derisk_bot, v4_case):
  bot, clock = entry_derisk_bot
  _, trade, _ = v4_case
  oldest, second, third, newest = fill_queue(trade, 5, newest_size=0.5)
  first_rate, reverse_rate = (88.0, 89.0) if trade.is_short else (112.0, 111.0)
  quote(bot, trade, first_rate)
  order = entry.request_exit(bot, trade, "0.5", tag(5, "staged", newest))
  entry.settle_reported_fill(bot, trade, order, clock, 0.4921875, 0.0078125, "canceled")
  trade = entry.reload_trade(trade)

  quote(bot, trade, reverse_rate, signal=False)
  rest = entry.request_exit(bot, trade, "1.7578125", tag(5, "pullback", newest, third, second, oldest))
  entry.settle_exit(bot, trade, rest, clock)
  entry.assert_holdings(bot, trade, "6.125")


@pytest.mark.parametrize("level", [5])
@pytest.mark.parametrize("v4_case", [SIDES[0]], indirect=True, ids=["spot"])
@pytest.mark.parametrize("bad", [0, 1, -0.005, True, "0.005", float("nan")])
def test_retracement_requires_a_finite_fraction_inside_zero_and_one(v4_case, tmp_path, bad):
  strategy, _, _ = v4_case
  config = strategy.config | STAGED | {"user_data_dir": tmp_path}
  config["nfi_parameters"] = STAGED["nfi_parameters"] | {PULLBACK: bad}
  with pytest.raises(ValueError, match=PULLBACK):
    type(strategy)(config)
