<div class="nfi-hero">
  <img class="nfi-hero__logo" src="assets/infinity.png" alt="NostalgiaForInfinity infinity logo">
  <div class="nfi-hero__content">
    <h1>NostalgiaForInfinity</h1>
    <p class="nfi-hero__tagline">A trading strategy for the Freqtrade crypto bot.</p>
    <div class="nfi-hero__badges">
      <a href="https://github.com/iterativv/NostalgiaForInfinity"><img src="https://img.shields.io/github/stars/iterativv/NostalgiaForInfinity?style=flat-square&label=GitHub%20stars" alt="GitHub stars"></a>
      <a href="https://www.freqtrade.io"><img src="https://img.shields.io/badge/powered%20by-Freqtrade-blue?style=flat-square" alt="Powered by Freqtrade"></a>
    </div>
    <div class="nfi-hero__actions">
      <a class="md-button md-button--primary" href="installation/docker/">Get started</a>
      <a class="md-button" href="https://github.com/iterativv/NostalgiaForInfinity">View on GitHub</a>
    </div>
  </div>
</div>

## Documentation

Choose a guide to get started or explore the strategy:

- [Install with Docker](installation/docker.md)
- [Install without Docker](installation/without-docker.md)
- [Project overview](project-overview.md)
- [Trading modes](trading-modes/trading-modes.md)
- [Backtesting](backtesting/backtesting.md)
- [Configuration guide](configuration-guide/configuration-guide.md)

## Introduction

Trading strategy for the [Freqtrade](https://www.freqtrade.io) crypto bot. For backtesting results, check out the comments in the individual [commit](https://github.com/iterativv/NostalgiaForInfinity/commits/main) page.

## General Recommendations

For optimal performance, suggested to use between 6 and 12 open trades, with unlimited stake.

Use a pairlist with 80 to 100 pairs. A volume-based pairlist works well.

Prefer stable coin (USDT, USDC etc) pairs, instead of BTC or ETH pairs.

Highly recommended to blacklist leveraged tokens (*BULL, *BEAR, *UP, *DOWN etc).

Ensure that you don't override any variables in you config.json. Especially the timeframe (must be 5m).

- `use_exit_signal` must set to true (or not set at all).
- `exit_profit_only` must set to false (or not set at all).
- `ignore_roi_if_entry_signal` must set to true (or not set at all).

## Discord Link
This is where we chat, hangout and contribute as a community (both links is the same server)

- [Discord Invite 1](https://discord.gg/DeAmv3btxQ)
- [Discord Invite 2](https://discord.gg/nzVeNvZsQq)

## Referral Links
If you like to help, you can also use the following links to sign up to various exchanges:

- [Binance: (20% discount on trading fees)](https://www.binance.com/join?ref=C68K26A9)
- [Kucoin: (20% lifetime discount on trading fees)](https://www.kucoin.com/r/af/QBSSS5J2)
- [Gate: (20% lifetime discount on trading fees)](https://www.gate.io/share/nfinfinity)
- [OKX: (20% discount on trading fees)](https://www.okx.com/join/11749725931)
- [MEXC: (10% discount on trading fees)](https://promote.mexc.com/b/nfinfinity)
- [ByBit: (signup bonuses)](https://partner.bybit.com/b/nfi)
- [ByBit.EU: (signup bonuses)](https://partner.bybit.eu/b/NFINFINITY)
- [Bitget: (lifetime 20% rebate all plus 10% discount on spot fees)](https://bonus.bitget.com/nfinfinity)
- [Kraken: ](https://proinvite.kraken.com/rrru/m021lz9e)
- [BitMart: (20% lifetime discount on trading fees)](https://www.bitmart.com/invite/nfinfinity)
- [HTX: (Welcome Bonus worth 241 USDT upon completion of a deposit and trade)](https://www.htx.com/invite/en-us/1f?invite_code=ubpt2223)
- [ByBit: (no fees for the first € 10000)](https://bitvavo.com/invite?a=D22103A4BC)

## Donations
Absolutely not required. However, will be accepted as a token of appreciation.

- BTC: `bc1qvflsvddkmxh7eqhc4jyu5z5k6xcw3ay8jl49sk`
- ETH (ERC20): `0x83D3cFb8001BDC5d2211cBeBB8cB3461E5f7Ec91`
- BEP20/BSC (USDT, ETH, BNB, ...): `0x86A0B21a20b39d16424B7c8003E4A7e12d78ABEe`
- TRC20/TRON (USDT, TRON, ...): `TTAa9MX6zMLXNgWMhg7tkNormVHWCoq8Xk`

- Patreon : https://www.patreon.com/iterativ
