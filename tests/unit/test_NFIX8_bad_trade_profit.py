from datetime import datetime
from datetime import timedelta
from datetime import timezone
from unittest.mock import MagicMock

import pandas as pd
import pytest
from freqtrade.data.dataprovider import DataProvider
from freqtrade.enums import CandleType
from freqtrade.enums import RunMode
from freqtrade.enums import TradingMode
from freqtrade.persistence import init_db
from freqtrade.persistence import Order
from freqtrade.persistence import Trade

from NostalgiaForInfinityX8 import NostalgiaForInfinityX8


NOW = datetime(2026, 10, 24, 12, tzinfo=timezone.utc)


def fill(trade, entry, amount, price):
  side = trade.entry_side if entry else trade.exit_side
  filled_at = trade.open_date_utc + timedelta(minutes=5 * len(trade.orders))
  trade.orders.append(
    Order(
      order_id=f"{trade.id}-{len(trade.orders) + 1}",
      ft_order_side=side,
      ft_pair=trade.pair,
      ft_is_open=False,
      ft_amount=amount,
      ft_price=price,
      ft_order_tag="fixture",
      status="closed",
      side=side,
      order_type="limit",
      amount=amount,
      filled=amount,
      remaining=0.0,
      price=price,
      average=price,
      cost=amount * price,
      order_date=filled_at,
      order_filled_date=filled_at,
    )
  )
  Trade.session.flush()
  trade.recalc_trade_from_orders()


@pytest.fixture(params=[(False, 1), (False, 3), (True, 3)], ids=["spot", "long", "short"])
def default_profit_case(request):
  init_db("sqlite://")
  short, leverage = request.param
  strategy = NostalgiaForInfinityX8.__new__(NostalgiaForInfinityX8)
  strategy.config = {
    "stake_currency": "USDT",
    "runmode": RunMode.DRY_RUN,
    "timeframe": "5m",
    "candle_type_def": CandleType.FUTURES if leverage > 1 else CandleType.SPOT,
    "exchange": {"name": "binance"},
  }
  strategy.is_futures_mode = leverage > 1
  strategy.dp = DataProvider(strategy.config, None)
  # Normal quick exits are separate from the bad-trade eligibility under test.
  strategy.long_exit_quick = MagicMock(return_value=(False, None))
  strategy.short_exit_quick = MagicMock(return_value=(False, None))
  trade = Trade(
    pair="ETH/USDT:USDT" if leverage > 1 else "ETH/USDT",
    exchange="binance",
    is_short=short,
    leverage=leverage,
    trading_mode=TradingMode.FUTURES if leverage > 1 else TradingMode.SPOT,
    amount=0.0,
    stake_amount=0.0,
    open_rate=100.0,
    open_date=NOW - timedelta(days=100),
    fee_open=0.0,
    fee_close=0.0,
    funding_fees=0.0,
    amount_precision=8,
    price_precision=8,
    precision_mode=2,
    precision_mode_price=2,
    contract_size=1.0,
    enter_tag="543" if short else "43",
  )
  Trade.session.add(trade)
  Trade.session.flush()
  trade.set_custom_data("system_version", "system_v4")
  candle = {"EMA_50_1d": 100.0, "EMA_200_1d": 100.0, "RANGE_PCT_14_1d": 5.0}
  strategy.dp._set_cached_df(
    trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
  )
  yield strategy, trade
  engine = Trade.session.get_bind()
  Trade.session.rollback()
  Trade.session.remove()
  engine.dispose()


@pytest.fixture
def profit_case(default_profit_case):
  strategy, trade = default_profit_case
  strategy.bad_trade_controller_structure_break_exit_enable = True
  strategy.bad_trade_controller_stale_exit_enable = True
  return strategy, trade


def losing_history(trade):
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 140.0 if trade.is_short else 60.0)
  fill(trade, True, 1.0, 180.0 if trade.is_short else 20.0)
  return 130.0 if trade.is_short else 70.0


def custom_exit(case, rate):
  strategy, trade = case
  return strategy.custom_exit(trade.pair, trade, NOW, rate, trade.calc_profit_ratio(rate))


@pytest.mark.parametrize(
  ("parameters", "expected"),
  [
    pytest.param({}, None, id="defaults"),
    pytest.param(
      {"bad_trade_controller_structure_break_exit_enable": True},
      "exit_bad_trade_broken_30pct",
      id="structure-break-only",
    ),
    pytest.param({"bad_trade_controller_stale_exit_enable": True}, "exit_bad_trade_abandon_100d", id="stale-only"),
  ],
)
def test_bad_trade_exits_require_opt_in(default_profit_case, tmp_path, parameters, expected):
  fixture_strategy, trade = default_profit_case
  strategy = NostalgiaForInfinityX8(
    fixture_strategy.config
    | {"user_data_dir": tmp_path, "trading_mode": trade.trading_mode.value, "nfi_parameters": parameters}
  )
  strategy.dp = fixture_strategy.dp
  strategy.long_exit_quick = fixture_strategy.long_exit_quick
  strategy.short_exit_quick = fixture_strategy.short_exit_quick
  rate = losing_history(trade)
  # The same trade meets both exit rules, so either opt-in can be tested independently.
  candle = {
    "EMA_50_1d": 150.0 if trade.is_short else 50.0,
    "EMA_200_1d": 100.0,
    "EMA_50_AGE_1d": 30,
    "EMA_200_AGE_1d": 30,
    "RANGE_PCT_14_1d": 5.0,
  }
  strategy.dp._set_cached_df(
    trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
  )

  assert custom_exit((strategy, trade), rate) == (f"{expected} ( {trade.enter_tag})" if expected else None)


@pytest.mark.parametrize("inclusive", [False, True])
@pytest.mark.parametrize("reason", ["stale", "structure"])
def test_realized_loss_remains_eligible_when_residual_position_gains(profit_case, reason, inclusive):
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = inclusive
  rate = losing_history(trade)
  if reason == "structure":
    candle = {"EMA_50_1d": 150.0 if trade.is_short else 50.0, "EMA_200_1d": 100.0}
    strategy.dp._set_cached_df(
      trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
    )
  assert trade.calc_profit_ratio(rate) > 0.0
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == pytest.approx(-340.0)

  result = custom_exit(profit_case, rate)

  expected = "exit_bad_trade_abandon_100d" if reason == "stale" else "exit_bad_trade_broken_30pct"
  assert result == f"{expected} ( {trade.enter_tag})"


def test_realized_gain_prevents_bad_trade_exit_on_losing_residual(profit_case):
  strategy, trade = profit_case
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)
  rate = 120.0 if trade.is_short else 80.0
  assert trade.calc_profit_ratio(rate) < 0.0
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == pytest.approx(250.0)

  assert custom_exit(profit_case, rate) is None


def test_zero_whole_trade_profit_is_not_a_loss(profit_case):
  strategy, trade = profit_case
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 90.0 if trade.is_short else 110.0)
  rate = 190.0 if trade.is_short else 10.0
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == 0.0

  assert custom_exit(profit_case, rate) is None


def test_unreduced_losing_trade_still_exits(profit_case):
  _, trade = profit_case
  fill(trade, True, 10.0, 100.0)

  assert custom_exit(profit_case, 120.0 if trade.is_short else 80.0) == (
    f"exit_bad_trade_abandon_100d ( {trade.enter_tag})"
  )


@pytest.mark.parametrize("system", ["system_v4", "system_v3_2", "system_v2", None])
@pytest.mark.parametrize("enabled", [False, True])
def test_stored_system_uses_its_existing_enable_flag(profit_case, system, enabled):
  strategy, trade = profit_case
  rate = losing_history(trade)
  trade.set_custom_data("system_version", system)
  strategy.system_v4_bad_trade_exit_enable = enabled if system == "system_v4" else not enabled
  strategy.legacy_system_bad_trade_exit_enable = not enabled if system == "system_v4" else enabled

  result = custom_exit(profit_case, rate)

  assert result == (f"exit_bad_trade_abandon_100d ( {trade.enter_tag})" if enabled else None)


@pytest.mark.parametrize("blocked_by", ["age", "range", "missing_range"])
def test_stale_conditions_still_apply(profit_case, blocked_by):
  strategy, trade = profit_case
  rate = losing_history(trade)
  if blocked_by == "age":
    trade.open_date = NOW - timedelta(days=13)
  else:
    candle = {"EMA_50_1d": 100.0, "EMA_200_1d": 100.0}
    if blocked_by == "range":
      candle["RANGE_PCT_14_1d"] = 7.0
    strategy.dp._set_cached_df(
      trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
    )

  assert custom_exit(profit_case, rate) is None


@pytest.mark.parametrize("inclusive", [False, True])
@pytest.mark.parametrize("net_profit", [-0.1, 0.1])
def test_gate_uses_net_profit_after_fees_and_funding(profit_case, net_profit, inclusive):
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = inclusive
  trade.fee_open = trade.fee_close = 0.001
  rate = losing_history(trade)
  fee_cost = 2.7 if trade.is_short else 1.7
  trade.funding_fees = 340.0 + fee_cost + net_profit
  expected_profit = net_profit if strategy.is_futures_mode else -340.0 - fee_cost
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == pytest.approx(expected_profit)

  result = custom_exit(profit_case, rate)

  assert result == (f"exit_bad_trade_abandon_100d ( {trade.enter_tag})" if expected_profit < 0.0 else None)


@pytest.mark.parametrize("inclusive", [False, True])
@pytest.mark.parametrize("net_zero", [False, True])
def test_inclusive_policy_can_exit_losing_residual_after_realized_gains(profit_case, inclusive, net_zero):
  # Given: the callback ratio is negative, but realized gains cover its loss.
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = inclusive
  fill(trade, True, 10.0, 100.0)
  reduction_rate = (90.0 if trade.is_short else 110.0) if net_zero else (70.0 if trade.is_short else 130.0)
  fill(trade, False, 9.0, reduction_rate)
  rate = (190.0 if trade.is_short else 10.0) if net_zero else (120.0 if trade.is_short else 80.0)
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == (0.0 if net_zero else 250.0)
  assert trade.calc_profit_ratio(rate) < 0.0

  # When: evaluate the actual callback and unchanged stale helper.
  result = custom_exit(profit_case, rate)

  # Then: only the explicit opt-in extends eligibility.
  assert result == (f"exit_bad_trade_abandon_100d ( {trade.enter_tag})" if inclusive else None)


@pytest.mark.parametrize("system", ["system_v4", "system_v3_2", "system_v2", None])
@pytest.mark.parametrize("enabled", [False, True])
def test_inclusive_residual_loss_respects_system_enable(profit_case, system, enabled):
  # Given: only the new residual-loss family is eligible.
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = True
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)
  trade.set_custom_data("system_version", system)
  strategy.system_v4_bad_trade_exit_enable = enabled if system == "system_v4" else not enabled
  strategy.legacy_system_bad_trade_exit_enable = not enabled if system == "system_v4" else enabled

  # When: the callback resolves the stored system's existing flag.
  result = custom_exit(profit_case, 120.0 if trade.is_short else 80.0)

  # Then: opt-in never bypasses the selected controller enable.
  assert result == (f"exit_bad_trade_abandon_100d ( {trade.enter_tag})" if enabled else None)


@pytest.mark.parametrize("breakeven", [False, True])
def test_inclusive_policy_keeps_nonnegative_boundaries_ineligible(profit_case, breakeven):
  # Given: first-entry adverse movement can qualify, but neither loss test does.
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = True
  fill(trade, True, 10.0, 128.0)
  fill(trade, False, 9.0, 128.0)
  fill(trade, True, 1.0, 256.0 if trade.is_short else 32.0)
  rate = trade.open_rate if breakeven else (160.0 if trade.is_short else 96.0)
  _, entries, exits = strategy.filled_order_snapshot(trade)
  assert trade.calc_profit_ratio(rate) >= 0.0
  assert strategy.calc_total_profit(trade, entries, exits, rate)[0] >= 0.0
  if breakeven:
    assert trade.calc_profit_ratio(rate) == 0.0
    assert strategy.calc_total_profit(trade, entries, exits, rate)[0] == 0.0

  # When / Then: equality is not a loss and opt-in does not force an exit.
  assert custom_exit(profit_case, rate) is None


@pytest.mark.parametrize("reason", ["stale", "structure"])
@pytest.mark.parametrize("eligible", [False, True])
def test_inclusive_policy_keeps_helper_requirements(profit_case, reason, eligible):
  # Given: a whole-trade winner with a losing residual.
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = True
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)
  if reason == "stale":
    trade.open_date = NOW - timedelta(days=100 if eligible else 13)
    rate = 120.0 if trade.is_short else 80.0
    expected = "exit_bad_trade_abandon_100d"
  else:
    trade.open_date = NOW - timedelta(days=1)
    candle = {"EMA_50_1d": (150.0 if trade.is_short else 50.0) if eligible else 100.0, "EMA_200_1d": 100.0}
    strategy.dp._set_cached_df(
      trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
    )
    rate = 130.0 if trade.is_short else 70.0
    expected = "exit_bad_trade_broken_30pct"

  # When / Then: the OR gate does not replace the helper's prerequisites.
  assert custom_exit(profit_case, rate) == (f"{expected} ( {trade.enter_tag})" if eligible else None)


def test_inclusive_policy_preserves_downstream_exit_when_helper_declines(profit_case):
  # Given: admission succeeds, but the position is too young for either helper.
  strategy, trade = profit_case
  strategy.inclusive_bad_trade_exit_enable = True
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)
  trade.open_date = NOW - timedelta(days=1)
  quick = strategy.short_exit_quick if trade.is_short else strategy.long_exit_quick
  quick.return_value = (True, "exit_fixture")

  # When / Then: normal mode routing remains available.
  assert custom_exit(profit_case, 120.0 if trade.is_short else 80.0) == f"exit_fixture ( {trade.enter_tag})"


@pytest.mark.parametrize("inclusive", [False, True])
def test_inclusive_policy_loads_from_safe_config(profit_case, tmp_path, inclusive):
  # Given: opt-in is supplied through normal nfi_parameters, not advanced mode.
  strategy, trade = profit_case
  config = strategy.config | {
    "user_data_dir": tmp_path,
    "nfi_parameters": {
      "inclusive_bad_trade_exit_enable": inclusive,
      "bad_trade_controller_stale_exit_enable": True,
    },
    "trading_mode": "futures" if strategy.is_futures_mode else "spot",
  }
  configured = NostalgiaForInfinityX8(config)
  configured.dp = strategy.dp
  configured.long_exit_quick = strategy.long_exit_quick
  configured.short_exit_quick = strategy.short_exit_quick
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)

  # When / Then: real configuration changes the observable exit decision.
  result = custom_exit((configured, trade), 120.0 if trade.is_short else 80.0)
  assert result == (f"exit_bad_trade_abandon_100d ( {trade.enter_tag})" if inclusive else None)


def test_inclusive_exit_keeps_confirmation_profit_veto(profit_case, tmp_path):
  # Given: an inclusive helper exit, with a configured profit requirement unmet.
  strategy, trade = profit_case
  strategy.config["user_data_dir"] = tmp_path
  strategy.inclusive_bad_trade_exit_enable = True
  strategy.exit_profit_only = True
  strategy.exit_profit_offset = 10.0
  fill(trade, True, 10.0, 100.0)
  fill(trade, False, 9.0, 70.0 if trade.is_short else 130.0)
  rate = 120.0 if trade.is_short else 80.0
  reason = custom_exit(profit_case, rate)
  assert reason == f"exit_bad_trade_abandon_100d ( {trade.enter_tag})"

  # When / Then: a new eligibility route is not permission to bypass confirmation.
  assert not strategy.confirm_trade_exit(trade.pair, trade, "limit", trade.amount, rate, "gtc", reason, NOW)


@pytest.mark.parametrize("scenario", ["default_off", "derisk_off", "above_limit", "at_limit", "custom_limit"])
def test_stake_abandon_uses_whole_trade_loss_and_first_entry_stake(
  profit_case: tuple[NostalgiaForInfinityX8, Trade], tmp_path, scenario: str
) -> None:
  fixture_strategy, trade = profit_case
  futures = fixture_strategy.is_futures_mode
  parameters = {"derisk_enable": scenario != "derisk_off", "system_v4_bad_trade_exit_enable": False}
  if scenario != "default_off":
    parameters["stake_abandon_enable"] = True
  if scenario == "custom_limit":
    parameters["stake_abandon_loss_ratio_futures"] = 0.90
    parameters["stake_abandon_loss_ratio_spot"] = 0.30
  strategy = NostalgiaForInfinityX8(
    fixture_strategy.config
    | {
      "user_data_dir": tmp_path,
      "trading_mode": trade.trading_mode.value,
      "nfi_parameters": parameters,
    }
  )
  strategy.dp = fixture_strategy.dp
  strategy.long_exit_quick = fixture_strategy.long_exit_quick
  strategy.short_exit_quick = fixture_strategy.short_exit_quick

  fill(trade, True, 10.0, 96.0)
  fill(trade, True, 4.0, 112.0 if trade.is_short else 80.0)
  fill(trade, False, 8.0, 126.0 if trade.is_short else (66.0 if futures else 64.0))
  # At 72 (long) or 120 (short), total P&L is -336 spot or -320 futures.
  # The six remaining units have lost less than the whole-trade limit.
  rate = 120.0 if trade.is_short else 72.0
  if scenario in ("above_limit", "custom_limit"):
    rate += -1.0 if trade.is_short else 1.0
  elif scenario in ("default_off", "derisk_off"):
    rate += 1.0 if trade.is_short else -1.0

  reason = custom_exit((strategy, trade), rate)

  if scenario in ("at_limit", "custom_limit"):
    assert reason == f"exit_abandon_stake ( {trade.enter_tag})"
    assert strategy.confirm_trade_exit(trade.pair, trade, "limit", trade.amount, rate, "gtc", reason, NOW)
  else:
    assert reason is None


@pytest.mark.parametrize("system", ["system_v4", "system_v3_2", None])
@pytest.mark.parametrize("reaches_limit", [False, True])
def test_stake_abandon_normalizes_smaller_rebuy_entry(
  profit_case: tuple[NostalgiaForInfinityX8, Trade], system: str | None, reaches_limit: bool
) -> None:
  strategy, trade = profit_case
  strategy.stake_abandon_enable = True
  strategy.system_v4_bad_trade_exit_enable = False
  strategy.long_exit_rebuy = MagicMock(return_value=(False, None))
  strategy.short_exit_rebuy = MagicMock(return_value=(False, None))
  trade.set_custom_data("system_version", system)
  trade.enter_tag = "561" if trade.is_short else "61 120"
  fill(trade, True, 10.0, 96.0)
  fill(trade, True, 40.0, 96.0)
  # Price moves are on either side of the normalized v4 loss limit. Both sides exceed
  # the unadjusted first-entry stake limit.
  if strategy.is_futures_mode:
    adverse_move = 26.0 if reaches_limit else 25.0
  else:
    adverse_move = 27.0 if reaches_limit else 26.0
  rate = 96.0 + adverse_move if trade.is_short else 96.0 - adverse_move

  reason = custom_exit(profit_case, rate)

  # Stake abandon only applies to system v4 trades; older stored systems keep their own exits.
  abandons = reaches_limit and system == "system_v4"
  assert reason == (f"exit_abandon_stake ( {trade.enter_tag})" if abandons else None)


@pytest.mark.parametrize("grind_mode", [True, False], ids=["grind_mode", "normal_mode"])
def test_stake_abandon_skips_grind_mode_trades(
  profit_case: tuple[NostalgiaForInfinityX8, Trade], grind_mode: bool
) -> None:
  strategy, trade = profit_case
  strategy.stake_abandon_enable = True
  strategy.system_v4_bad_trade_exit_enable = False
  if grind_mode:
    trade.enter_tag = "620" if trade.is_short else "120"
  fill(trade, True, 10.0, 100.0)
  # Half of the first entry is lost: 0.5 spot and 1.5 futures, both past the default limits.
  rate = 150.0 if trade.is_short else 50.0

  reason = custom_exit(profit_case, rate)

  assert reason == (None if grind_mode else f"exit_abandon_stake ( {trade.enter_tag})")


@pytest.mark.parametrize("scenario", ["default_off", "below_limit", "at_limit", "not_v4"])
def test_grind_mode_stop_uses_whole_trade_loss_and_first_entry_stake(
  profit_case: tuple[NostalgiaForInfinityX8, Trade], tmp_path, scenario: str
) -> None:
  fixture_strategy, trade = profit_case
  if trade.is_short:
    pytest.skip("The grind mode stop is in long_exit_grind; short grind mode has no exit route.")
  parameters = {"system_v4_bad_trade_exit_enable": False}
  if scenario != "default_off":
    parameters["grind_mode_stop_enable"] = True
  strategy = NostalgiaForInfinityX8(
    fixture_strategy.config
    | {
      "user_data_dir": tmp_path,
      "trading_mode": trade.trading_mode.value,
      "nfi_parameters": parameters,
    }
  )
  strategy.dp = fixture_strategy.dp
  strategy.long_exit_quick = fixture_strategy.long_exit_quick
  trade.enter_tag = "120"
  if scenario == "not_v4":
    trade.set_custom_data("system_version", "system_v3_2")
  fill(trade, True, 10.0, 100.0)
  fill(trade, True, 40.0, 100.0)
  # At 84 the whole trade has lost 800 on a 1000 first entry: 0.8 spot and 2.4 futures (3x).
  rate = 84.5 if scenario == "below_limit" else 84.0

  reason = custom_exit((strategy, trade), rate)

  stops = scenario == "at_limit"
  assert reason == ("exit_long_grind_stoploss ( 120)" if stops else None)


@pytest.mark.parametrize("ema_age_col", ["EMA_50_AGE_1d", "EMA_200_AGE_1d"])
@pytest.mark.parametrize("ema_age", [1, 29, 30, None])
def test_structure_break_waits_for_ema_min_age(profit_case, ema_age_col, ema_age):
  strategy, trade = profit_case
  rate = losing_history(trade)
  candle = {"EMA_50_1d": 150.0 if trade.is_short else 50.0, "EMA_200_1d": 100.0}
  if ema_age is not None:
    candle["EMA_50_AGE_1d"] = 300
    candle["EMA_200_AGE_1d"] = 300
    candle[ema_age_col] = ema_age
  strategy.dp._set_cached_df(
    trade.pair, strategy.timeframe, pd.DataFrame([candle, candle]), strategy.config["candle_type_def"]
  )

  result = custom_exit(profit_case, rate)

  if ema_age is not None and ema_age < strategy.bad_trade_controller_structure_break_ema_min_age_days:
    assert result is None or not result.startswith("exit_bad_trade_broken")
  else:
    assert result == f"exit_bad_trade_broken_30pct ( {trade.enter_tag})"
