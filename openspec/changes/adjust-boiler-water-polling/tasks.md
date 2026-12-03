# Tasks

## 1. Boiler water polling

- [x] 1.1 Implement the 30-second fast interval and the 10-second retry schedule with a two-minute deadline and fresh connection recovery. Extend the mocked polling tests to verify fallback, success, timeout, a busy lock, and persistent failures across the deadline.
- [x] 1.2 Clear retry state on `OFF`, unknown mode, and removal. Verify by mock that an in-flight read cannot carry data or a retry window into a later session, and that bulk telemetry and its normal two-minute interval remain independent.
- [x] 1.3 Update the README polling description and verify it matches the implemented timing and recovery.

## 2. Integration verification

- [x] 2.1 Run the mocked integration suite and `openspec validate adjust-boiler-water-polling --strict`.
