# Proposal

## Why

The original plan below was superseded after a live `SEL` reply showed valid
boiler water while the stove was off, even though its individual read timed out.
The [module communication delta](specs/module-communication/spec.md) describes
the current shared poll and its state-dependent interval.

Boiler water temperature needs a regular update while the stove is running and a quicker retry when a read fails. Persistent failures should trigger a fresh connection attempt without changing other entities' polling.

## What Changes

- Read boiler water every 30 seconds in a known non-`OFF` stove mode.
- Retry failed reads every 10 seconds for up to two minutes, then make a fresh read on a new TCP connection if no retry succeeded.
- Resume the 30-second interval on success and keep the normal two-minute bulk poll while the stove is `OFF` or its mode is unknown.

## Capabilities

### New Capabilities

### Modified Capabilities

- `module-communication`: Adjust independent boiler water polling, retries, and connection recovery.

## Impact

- Affects the boiler water sensor's refresh scheduling and its mocked coordinator tests.
- Uses the existing read-only TCP exchange and shared lock. No config entry reload or protocol change is required.
