# Amber Electric Usage for Home Assistant

A companion to Home Assistant's built-in Amber Electric integration. The built-in
integration provides live prices; this one imports the **metered usage and cost**
Amber publishes for your site, so the Energy dashboard can show the same kWh and
dollars your bill is built from.

It does not replace or modify the built-in integration, and has no extra Python
dependencies.

## What it does

- Reads your usage from Amber's API once an hour.
- Adds the 5- or 30-minute intervals up into hours and stores them as long-term
  statistics, one energy and one cost statistic per channel:
  - `amber_usage:<site>_general_energy` (kWh) and `amber_usage:<site>_general_cost`
  - `..._controlled_load_energy` / `..._controlled_load_cost`, if you have controlled load
  - `..._feed_in_energy` / `..._feed_in_cost`, if you export (energy exported and money earned)
- On first run, backfills the 90 days of history Amber's API serves.
- On every later run, re-reads the last three days so that readings first
  published as estimates are replaced once they become billable.
- Adds one diagnostic sensor, **Latest usage data**, showing where the imported
  data ends.

Cost is the usage cost including GST. It does not include the daily supply
charge or Amber's subscription fee.

## Estimates for hours Amber has not published yet (optional)

Amber receives meter data overnight, so its figures usually end some time the
previous day. If you have a local whole-house energy meter (a CT clamp, for
example) and a price sensor (such as the built-in Amber integration's general
price), the integration can fill that gap:

1. Open the integration's **Configure** dialog and choose the two sensors.
2. Just after each hour, the hours Amber has not published yet are written as
   estimates: the kWh your local meter recorded in the hour, times the average
   price in that hour.
3. When Amber publishes those hours, the estimates are replaced with the
   metered figures and the running totals are recalculated.

The **Latest usage data** sensor always shows where Amber's metered data ends;
its `estimated_to` attribute shows where the estimates end. Estimates are only
made for the general channel. They are as accurate as your local meter, and use
an hourly average price where Amber bills on shorter intervals, so expect the
figures for a day to shift a little when the metered data arrives. Leave both
sensors empty to turn estimates off.

## Limits

- **Metered data is not live.** Without the optional estimates, the statistics
  usually end some time the previous day.
- **History starts 90 days before you install it.** Amber's API serves no more.
- Statistics are kept if you remove the integration.

## Install

1. Add this repository as a custom repository in the Marketplace (or HACS on
   older Home Assistant versions), install **Amber Electric Usage**, and restart
   Home Assistant. Alternatively, copy `custom_components/amber_usage` into your
   configuration folder's `custom_components` directory and restart.
2. Create an API token at <https://app.amber.com.au/developers>.
3. Go to **Settings → Devices & Services → Add integration**, choose
   **Amber Electric Usage**, and paste the token.

## Use it in the Energy dashboard

In **Settings → Dashboards → Energy**, edit the grid source:

- **Grid consumption:** choose the statistic named `Amber <NMI> general energy`.
- **Cost:** choose "Use an entity tracking the total costs" and pick
  `Amber <NMI> general cost`.

If you export, add `Amber <NMI> feed-in energy` as "Return to grid" with
`Amber <NMI> feed-in earnings` as its compensation.

## Development

```sh
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python pytest-homeassistant-custom-component
.venv/bin/python -m pytest
```
