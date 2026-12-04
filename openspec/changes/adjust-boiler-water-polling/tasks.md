# Tasks

## 1. Boiler water polling

- [x] 1.1 Implement the 30-second fast interval and the 10-second retry schedule with a two-minute deadline and fresh connection recovery. Extend the mocked polling tests to verify fallback, success, timeout, a busy lock, and persistent failures across the deadline.
- [x] 1.2 Clear retry state on `OFF`, unknown mode, and removal. Verify by mock that an in-flight read cannot carry data or a retry window into a later session, and that bulk telemetry and its normal two-minute interval remain independent.
- [x] 1.3 Update the README polling description and verify it matches the implemented timing and recovery.

## 2. Integration verification

- [x] 2.1 Run the mocked integration suite and `openspec validate adjust-boiler-water-polling --strict`.

## 3. Shared local polling follow-up

- [x] 3.1 Replace the independent poll with a six-second bulk poll in every stove mode. Verify the shared timer, busy-tick skip, and recovery after a failed poll.
- [x] 3.2 Match the Android app's local request timing and read complete frames. Verify an update when the boiler water token arrives in a later TCP chunk, and run the mocked integration suite on both supported test versions.

## 4. State-based bulk polling

- [x] 4.1 Use `SEL` for setup, telemetry, and readback. Verify the 10-minute `OFF` and 20-second non-`OFF` timers, timer changes, and no fallback request.
- [x] 4.2 Use the reported `20365` and `20366` limits for the gauge and guarded writes. Verify changed bounds and rejection of values outside the reported range on both supported test versions.
