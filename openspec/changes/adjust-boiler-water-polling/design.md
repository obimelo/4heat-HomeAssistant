# Design

The design below records the original independent poll. The current design
uses only `SEL` for telemetry, skips busy ticks, and replaces the polling timer
when the reported state changes the interval. The boiler dial and guarded
writes both use the limits reported in the bulk reply.

## Context

`FourHeatBoilerWater` uses a separate Home Assistant coordinator for fast reads and the bulk coordinator for stove mode and fallback temperature. Both use the same TCP exchange lock. The transport closes each socket when its request finishes, including on failure.

## Goals / Non-Goals

- Keep retry timing and recovery local to the boiler water sensor.
- Preserve bulk poll health, control readbacks, entity identity, and the saved entry lifecycle.

## Decisions

- Use the first failed read's monotonic timestamp to set the two-minute deadline. Schedule 10-second retries, shortening the final delay if needed to reach the deadline. Elapsed time accounts for socket delays without assuming a fixed number of retries.
- Treat a skipped exchange because the lock is busy as neither success nor failure. Do not start a retry window or clear an existing one on a skip.
- At the deadline, use the next eligible exchange as the recovery read. It opens a new socket through the existing transport; there is no persistent socket to reset. If recovery fails, start a new window. A successful read clears the window and restores the normal fast interval.
- Clear the window when fast polling stops or the entity unloads. Ignore results from a previous polling session if the mode changes or the entity is removed while a read is in flight.

## Risks / Trade-offs

- Slow or busy exchanges can delay a retry or the recovery read. Keep reads serialized and honor the deadline once the current exchange finishes and the shared lock permits another read.
- Stove mode still comes from the bulk coordinator, so start and stop decisions follow the last reported mode rather than an assumed physical state.
