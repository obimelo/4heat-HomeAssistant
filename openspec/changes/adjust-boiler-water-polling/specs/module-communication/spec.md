# Spec Delta

## MODIFIED Requirements

### Requirement: Local runtime transport

Each runtime exchange SHALL open a fresh IPv4 TCP socket on port 80, send one frame, and receive up to 1,024 bytes before closing. A poll exchange SHALL have a 4.5-second budget. A command exchange SHALL have a 7-second budget and SHALL retry only a failed connection, never a send. Blocking work SHALL run in an executor. The async guard SHALL allow 15 seconds for polls and 12 seconds for commands, excluding lock wait.

#### Scenario: Poll executes without blocking Home Assistant
- GIVEN a ready entry and a fake TCP peer
- WHEN a refresh is due
- THEN the integration sends its query over a new TCP connection from an executor
- AND the connection closes after the reply or on failure

#### Scenario: A poll runs out of time
- GIVEN a poll has already spent part of its 4.5-second budget connecting and sending
- WHEN it waits for the reply
- THEN the receive is limited to the remaining budget and the socket closes if it times out

#### Scenario: An initial command connection fails
- GIVEN a command has not yet been sent because its first TCP connection failed or timed out
- WHEN about 3 seconds have elapsed since the first attempt started
- THEN the integration tries one fresh connection, giving up on connecting at 4.5 seconds
- AND on a successful connection it waits 0.5 seconds before sending once

#### Scenario: A command receives no reply
- GIVEN a command has already been sent
- WHEN the 7-second command exchange budget expires
- THEN the connection closes without resending the command

### Requirement: Independent boiler water polling

Boiler water SHALL use the two-minute bulk poll in `OFF` or unknown mode and an independent 30-second read-only `["SEL","0"]` poll otherwise. The independent poll SHALL publish only boiler water and skip exchanges while the shared lock is held. After a read failure it SHALL use bulk data if available and retry every 10 seconds for two minutes, then try a fresh TCP connection if still failing. Success SHALL restore the 30-second interval.

#### Scenario: Boiler water read fails while the stove is on
- GIVEN the normal poll reports a known non-`OFF` mode
- WHEN the independent Boiler water read times out
- THEN the sensor falls back to the normal bulk reading if available and retries after 10 seconds
- WHEN a retry succeeds
- THEN the sensor publishes the fresh reading and resumes 30-second polling

#### Scenario: Retries fail for two minutes
- GIVEN the stove remains in a known non-`OFF` mode and no independent read has succeeded in the two minutes since the first failed read
- WHEN the window expires
- THEN the independent poll opens a fresh TCP connection and attempts a read as soon as the shared lock allows, without reloading the integration
- AND if that read fails, a new two-minute retry window begins

#### Scenario: The stove is turned off during retries
- GIVEN independent Boiler water retries are active
- WHEN the normal poll reports `OFF`
- THEN independent polling and the pending retry window stop and the sensor uses the normal two-minute bulk poll

#### Scenario: The fast snapshot includes additional readings
- GIVEN the bulk snapshot contains boiler water at 60 °C and a boiler target of 70 °C
- WHEN the fast snapshot returns boiler water at 61 °C and a target of 75 °C
- THEN Boiler water shows 61 °C at its publication slot and the target remains 70 °C
- AND the bulk snapshot and control readbacks are unchanged
- AND State and Combustion Power continue to use the normal two-minute bulk poll in all modes
