# 4heat-HomeAssistant

Home Assistant Component for 4heat stove devices

<a href="https://www.buymeacoffee.com/zauberertz" target="_blank"><img height="41px" width="167px" src="https://cdn.buymeacoffee.com/buttons/default-blue.png" alt="Buy Me A Coffee"></a>

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge)](https://github.com/custom-components/hacs)

### Installation

Copy the repository's `custom_components/4heat/` directory to `<config_dir>/custom_components/4heat/`.

Running Home Assistant in Docker? See the [Home Assistant Container installation guide](docs/home-assistant-container.md)
for deployment, configuration, troubleshooting, and rollback.

### HACS
Search for 4Heat

### Configuration

Add the integration in the Home Assistant UI. It exposes these readings when
reported: **State**, **Error Message**, **Exhaust temperature**, **Combustion Power**,
**Boiler water**, **Water pressure**, and **Boiler target**. Other readings and
the room thermostat are no longer added.

The **Power ON/OFF** switch starts or stops the stove. The **Clear Error** switch sends an
unblock command when switched off; it does not mute alerts. Legacy command
mode still provides only the power switch.

**Enable boiler water and five-level combustion controls** defaults to on for
entries with no saved choice. An explicit off setting is preserved. To change
it, open **Settings → Devices & services → 4Heat Stove** and choose
**Configure** on that stove's entry. The entry reloads automatically.

The read-only **Combustion Power** and **Boiler target** sensors are visible by
default, even when the controls are enabled. They show reported values while
the controls may show a provisional request. Upgrading restores visibility
for sensors previously hidden by the integration, but leaves manually hidden
sensors alone.

BETA * BETA * BETA - Not finished yet - BETA * BETA * BETA

### Boiler water and combustion power

Open **Boiler Target** on the stove's device page to use Home Assistant's
circular water-temperature dial. It shows the measured **Boiler water**
temperature and adjusts the target in whole degrees. The dial uses the stove's
reported **Minimum boiler target** (`20365`) and **Maximum boiler target**
(`20366`). If either is absent or invalid, that side uses the existing
60–80 °C fallback and any legacy limit. The dial shows adjustments immediately
and sends only the final value after 2 seconds without input. Setting a
target does not start the stove and is allowed while the stove is confirmed off.

On upgrade, Home Assistant removes the old `number` entity. Update any
automations that used it to call `water_heater.set_temperature` on **Boiler Target**.
The dial becomes editable once the stove has reported a boiler target.

The **Combustion Power** dropdown offers **Auto, P5, P4, P3, P2, P1** in that order. It changes the
configured setting, not the stove's on/off state or its measured power.
The four controls show the requested value immediately while the stove is being
checked. A matching fresh reading confirms the change. The integration requests
a readback about 1.5 seconds after a boiler target or combustion power write,
and about 25 seconds after a power switch or clear-error command. If the fresh
readback differs from the request, the control returns to the stove's value and
**Notifications** explains the difference. A missing reading or timeout drops the temporary value
without claiming the change failed. The integration never resends a command
after it has started transmitting it.
The **State** sensor shows **Check Up** as soon as the stove acknowledges a
Power ON command sent from **OFF**. This is provisional until the next fresh
state reading; the sensor's `num_val` attribute still reflects the reported state.
The **State** sensor distinguishes **Extinguishing** from **Off**.

Turn these controls off if your stove has a sixth manual power level or lacks
compatible boiler controls. See the [protocol findings](docs/boiler-controls-protocol.md)
for the technical mappings.

### Upgrading an existing entry

Check dashboards and automations that referenced the removed entities. Old
registry entries can remain unavailable until removed in Home Assistant. In
automations that call `select.select_option`, replace `Level 1`–`Level 5` with
`P1`–`P5`; `Auto` is unchanged.

### Connection to the Wi-Fi module

The integration reads **Boiler water**, **State**, **Combustion Power**, and the
other reported values together with one `["SEL","0"]` request. It polls every
**10 minutes** while the most recently reported stove state is `OFF`, and
every **20 seconds** otherwise. Until a state is reported it uses the
20-second interval. Each poll opens a fresh connection, waits
0.5 seconds after connecting, and reads the full reply, including replies split
across TCP reads. It closes the connection after the reply or on failure; each
exchange has a 4.5-second deadline. A busy connection skips the current tick,
and failed polls retry on the same schedule. Controls request an extra readback
after a write. Read and command connections for a stove do not overlap.

Control commands use a separate TCP exchange. An initial connection failure
can be retried once, about 3 seconds after the first attempt started. After
connecting, the integration waits 0.5 seconds before sending, with a total
command exchange budget of 7 seconds.

Avoid sending read commands for IDs the stove does not report: on some modules
this freezes the local server until a power cycle.

### Developer specification

See the [OpenSpec baseline](openspec/README.md) for the integration's behavior,
protocol, acceptance scenarios, and known limitations.

### Todo:
- [x] Monitor the supported stove and boiler readings
- [ ] Find a way to get model and serial
- [x] Add Service to set value like target temp
- [x] Add Icons


