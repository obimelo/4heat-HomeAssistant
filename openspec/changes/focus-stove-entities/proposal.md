# Proposal

## Why

The stove device page mixes useful boiler controls with readings that are unsupported or have no known meaning.

## What Changes

- Limit the device to the requested stove and boiler readings; do not load the room thermostat.
- Rename the State and Error switches to Power ON/OFF and Clear Error without changing command-mode behavior.
- Show the Combustion Power selector and native Boiler Target dial on the stove device by default, unless the controls have been explicitly disabled. Remove the old number slider on upgrade.
- Label the read-only fault sensor Error Message to distinguish it from the Clear Error switch.
- Keep the read-only combustion power and boiler target sensors visible by default alongside the controls.
- Update native controls immediately, verify against the stove, and notify only for a confirmed mismatch.

## Capabilities

### Modified Capabilities

- `integration-setup`: Forward only the supported entity platforms.
- `stove-telemetry`: Publish a fixed sensor list with at most one boiler-target sensor.
- `room-thermostat`: Remove the Home Assistant climate entity.
- `stove-switches`: Distinguish the Power ON/OFF switch from the State sensor.
- `boiler-controls`: Present the boiler target dial and power options on the stove device.
- `module-communication`: Re-read the stove before notifying about a failed native control change.

## Impact

Existing dashboards using removed entities may need updates. Automations selecting `Level 1` through `Level 5` must use `P1` through `P5`. Transport, stored setup settings, and write eligibility are unchanged.
