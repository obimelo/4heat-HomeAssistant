# Spec Delta

## MODIFIED Requirements

### Requirement: Local runtime transport

Each runtime exchange SHALL open a fresh IPv4 TCP socket on port 80. A poll exchange SHALL wait 0.5 seconds after connecting, send one request, and read a complete reply of up to 10,000 bytes within a 4.5-second budget before closing. A command exchange SHALL have a 7-second budget and SHALL retry only a failed connection, never a send. Blocking work SHALL run in an executor.

#### Scenario: Poll executes without blocking Home Assistant
- GIVEN a ready entry and a fake TCP peer
- WHEN a refresh is due
- THEN the integration sends its query over a new TCP connection from an executor
- AND the connection closes after the reply or on failure

#### Scenario: A poll runs out of time
- GIVEN a poll has already spent part of its 4.5-second budget connecting and sending
- WHEN it waits for the reply
- THEN the receive is limited to the remaining budget and the socket closes if it times out

#### Scenario: Boiler water appears late in a split reply
- GIVEN the boiler water token follows the first 1,024 bytes of the reply
- WHEN the full bulk reply arrives over multiple TCP reads within the deadline
- THEN the boiler water reading is published with the other readings from that reply

#### Scenario: An initial command connection fails
- GIVEN a command has not yet been sent because its first TCP connection failed or timed out
- WHEN about 3 seconds have elapsed since the first attempt started
- THEN the integration tries one fresh connection, giving up on connecting at 4.5 seconds
- AND on a successful connection it waits 0.5 seconds before sending once

#### Scenario: A command receives no reply
- GIVEN a command has already been sent
- WHEN the 7-second command exchange budget expires
- THEN the connection closes without resending the command

### Requirement: Poll health and backoff

The bulk poll SHALL run every 10 minutes when the last reported state is `OFF`, and every 20 seconds otherwise, including startup before state is known. A failed poll SHALL retain the cadence. The first two failures with cached data SHALL return that data; the third failure or any failure without cached data SHALL report a failed update. A successful poll SHALL reset the failure count and record its answer time.

#### Scenario: A poll fails while the stove is off
- GIVEN the stove is off and the bulk reply includes boiler water
- WHEN a poll fails and the next scheduled poll succeeds
- THEN the next scheduled poll still uses the 10-minute interval and publishes the fresh boiler water reading

#### Scenario: The reported mode changes
- GIVEN a scheduled poll is active
- WHEN a fresh reply reports a state that changes the cadence
- THEN the timer is replaced with the interval for that state
- AND a reply that omits state does not change the interval

### Requirement: Bulk polling and error fallback

Setup, scheduled polling, and control readback SHALL use only `["SEL","0"]` for telemetry. A rejected, empty, or unusable reply SHALL fail the read without a fallback request.

#### Scenario: The stove rejects the bulk request
- WHEN the stove returns `ERR` to the `SEL` request
- THEN the exchange follows the poll failure path and no additional request is sent

### Requirement: Poll and command coordination

Runtime polls and commands for one stove SHALL be serialized until each socket closes. A command SHALL wait for the lock. A scheduled bulk poll SHALL skip a busy connection without counting a poll failure. An explicit bulk refresh encountering a busy connection SHALL return the last successful snapshot or fail if no snapshot is cached. Command exchange failures SHALL be reported without changing poll health.

#### Scenario: A poll tick occurs while a command is in progress
- GIVEN a command holds the exchange lock
- WHEN a scheduled poll is due
- THEN the tick is skipped and the current schedule continues

## REMOVED Requirements

### Requirement: Independent boiler water polling
**Reason**: The shared bulk poll now updates Boiler water with the other readings in all stove modes.
**Migration**: Existing Boiler water entities keep their IDs and receive the shared readings automatically.
