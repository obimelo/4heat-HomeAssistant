# Boiler control protocol findings

These findings come from testing the sibling 4Heat Controller Windows app with one stove. They are not a device detection rule or a guarantee that another 4Heat model implements the same controls. 4heat-homeassistant uses them only when its boiler compatibility option is enabled for that entry.

| Register | Role on the tested setup |
| --- | --- |
| `30017` | Measured boiler water temperature in °C, not a target |
| `20199` | Boiler target (the working target B in the Windows app) |
| `20180` | Alternative boiler target listed by the legacy sensor table; the new control does not use it |
| `20365` / `20366` | Minimum and maximum boiler target, as reported by the tested stove |
| `20205`/`20206`, `20005`/`20006` | Legacy limits that may narrow the 60–80 °C fallback when a primary limit is missing or invalid |
| `20364` | Configured combustion power, not instantaneous combustion power (`30011`) |

Both writes use `["SEC","1","B<id><12-digit value>"]`. Neither sends a power-on or power-off command.

- **Water target:** `["SEC","1","B20199000000000070"]` sets 70 °C. A fresh `B20199` authorizes a write, as does a fresh Off state (`30001 = 0`) when `20199` is omitted and no contradictory marker is known. The stove may omit the target from readback while off; Home Assistant displays only the last reported target, if any.
- **Combustion power:** requires fresh `B20364`. Options P1–P5 use wire values 1–5. Auto writes `6` (`["SEC","1","B20364000000000006"]`); reported `6` or `7` means Auto for the opt-in profile. Without the profile, existing telemetry continues to map `6` to P6 and `7` to Auto.

For either register on an opted-in entry, `4heat.set_value` follows the same checks as the native control. It requires an explicit whole numeric value (a number, numeric text, or a reference to a numeric entity state). A power value of `7` is accepted from existing automations but sent as `6`. Other entries and registers retain the generic service's original behavior.

For SYEVO `SYEVO0000562` version `000000000001`, manufacturer map version 15
identifies `20365` and `20366` as the boiler target limits. The tested stove
reports them as `B` tokens in the `["SEL","0"]` reply, along with `J30017`
for measured boiler water. Scheduled polling and native control verification
both use the same `SEL` request. The gauge and its guarded writes use the
same positive reported limits, and writes are unavailable if the limits cross.

An empty response, `ERR`, or transport error does not determine whether a
setting was applied. A successful acknowledgment is also not proof.

The requested value is shown on the native control but kept separate from
the coordinator's reported readings. Unless a matching poll arrives sooner,
the coordinator checks about 1.5 seconds after a boiler-target or combustion
power send attempt and about 25 seconds after a power switch or clear-error attempt.
Only a comparable fresh mismatch at verification triggers a notification.
Checks compare `B20199`, `B20364` (with Auto codes normalized), or the reported
state as shown by the corresponding switch. If the reading is missing,
unusable or times out, the assumption is dropped without a mismatch notice.
No command is resent automatically.

During Windows testing, the module returned `0` for `30006` while the official app showed about 20 °C. The source of the discrepancy was not verified. The room sensor and thermostat are not exposed by the current 4heat-homeassistant entity set.
