# Argus local home controller

Open **http://tellstick.local/** on your home network, or
**http://127.0.0.1:8768/** on Argus. The application runs locally and loads no
cloud services, external scripts, fonts or images. It is installed as
`tellstick-controller.service` in Jimmy's systemd user manager, enabled at startup.
User lingering is enabled so it continues after logout and starts at boot without
an interactive login. Service startup/restart has been verified; the host has not
been rebooted as part of verification.

## Current physical control

The TellStick runs verified **X-TX1** firmware. After explicit RF authorization,
full flash readback matched the prepared image, bootloader/configuration remained
unchanged, and the owner confirmed **Hall uppe fönster turned ON**. A subsequent
ON action through the application API, persistent queue and service worker also
received the firmware acknowledgment. Manual ON/OFF/DIM controls are enabled and
all 42 previously active schedules are resumed. The block-heater event stays disabled.

The adapter supports all 35 physical exported devices for ON/OFF and 14 dimmable
devices for DIM, plus the five existing groups through deduplicated member expansion.
Formats are Comen self-learning, Arctech self-learning switch/dimmer and Arctech
code-switch. Encoders matched original Telldus C++ results in 72 synthetic cases;
the observed physical test used Comen. Other receivers have not each been separately
observed in person. DIM is quantized to the protocol's 16 brightness levels.

RF commands use bounded pulse requests and a non-transmitting readiness probe.
The firmware acknowledges completing transmission, not receiver state. Activity
therefore records `sent`; the compact device card shows its last recorded state,
which is not proof that a receiver responded. Activity retains delivery details. A command
with a missing final ACK is `unknown`, never blindly replayed. Offline readiness
failures can use configured retry intervals. No cloud API is involved.

`RadioProvider` in controller/radio.py is the production integration. Persisted
rf_authorized and rf_enabled gates must both be set; the browser cannot set these
flags. Firmware accepts the local command port only from Argus 192.168.1.149.
This is a narrow IP allowlist, not cryptographic authentication. Keep that Argus
address reserved. The original stock rollback package remains unchanged.

## Dashboard and sensor history

The default **Dashboard** tab is personal to a named user. Choose **User** in the
header and enter your name; no password is required. Use the same name on another
phone, browser, or LAN/Tailscale address to load the same Dashboard. The browser
remembers your last chosen name for that address. Use **User** again to switch.
Names are case-insensitive, with surrounding/repeated spaces normalized.

The previously shared Dashboard is preserved as **Jimmy**. Other new names start
empty. Choose **Customize dashboard**, check devices/groups and sensors, and use
up/down buttons to arrange them. **Save dashboard** stores the selection and order
on Argus for the current name, across devices and service restarts. Cancel leaves
it unchanged. Removing a tile does not delete a device or change automations.

These names select personal layouts; they are not authenticated accounts or access
controls. Anyone with dashboard access can select an existing name. Devices,
schedules, events, controls and sensor data remain shared on the trusted network.
Automatic updates preserve horizontal table scrolling and vertical page position
within the current tab, as well as scroll positions in the customization lists.

The **Devices** tab lists all devices alphabetically using Swedish name ordering,
with compact cards, the last recorded state, and ON/OFF/DIM controls. The overview
counts and enabled-RF banner have been removed. **Next scheduled action** appears
only on the **Schedules** tab. RF controls remain disabled if RF is unavailable.

Group states are derived on each refresh from their physical members, including
nested groups: all off gives **Off**, all active gives **On**, and a mixture gives
**Mixed**. A shared dim level is shown as **Dim**; dim level zero counts as off.
Empty, missing, cyclic or unknown membership gives **Unknown**. This replaces stale
stored group states in both Devices and personal Dashboards without modifying
member records or sending commands. These are recorded states, not receiver
feedback; independent physical switches/remotes may leave them out of date.

On **Sensors**, choose **Show history** for separate temperature and humidity
graphs, then select 24 hours, 7 days, 30 days or 90 days. Point at or touch a graph
to inspect the nearest reading. A vertical guide, point marker and highlighted
x-axis time identify the selected sample, and remain visible across automatic
updates. Focus a graph and use Left/Right or Home/End for keyboard inspection.
Temperature and humidity share a zoom/pan time window but keep their separate
graphs and value scales. Double-click/double-tap either graph to zoom in at that
time, press and hold (600 ms) to zoom out, drag horizontally to pan, or use the
mouse wheel/two-finger pinch. Visible **Zoom in**, **Zoom out**
and **Reset zoom** controls move both graphs together. With a graph
focused, `+`/`-` zoom, `0` resets, and Shift+Left/Right pans. Each sensor and loaded
period remembers its own window during the browser session, including automatic
refreshes. Zoom is bounded by the loaded period and a minimum span of five minutes
or two averaging intervals, whichever is larger; zoom does not retrieve finer
samples than the history API provides. Touch gestures on a graph control the graph;
scroll the page from outside it.
Single-click/tap inspection waits half a second after release so a double-click,
double-tap or press-and-hold does not briefly display a value. Panning also
suppresses inspection; hover and keyboard inspection remain available.
Times use the configured home time zone. Missing
humidity remains missing; gaps longer than fifteen minutes (or three aggregate
intervals for longer ranges) break the plotted line. A sensor tile on Dashboard
also links to its history on Sensors.

Use **Add sensor** on Sensors to register a name, protocol and RF sensor ID.

For an unknown ID or after replacing batteries, open the existing sensor's **⋯**
editor and choose **Learn sensor**. The list refreshes every five seconds with valid
Fine Offset packets heard in the last five minutes, including unregistered IDs.
Compare temperature/humidity with the physical display, or gently warm the sensor
to identify it. Each candidate shows its ID, latest readings, reception time,
temperature range and any existing assignment. IDs assigned to other sensors cannot
be selected. Choose **Use ID**, then **Save**; selection alone and **Cancel** do not
change configuration. Editing the existing record retains history, Dashboard tiles
and automation links. The same learning control is available under **Add sensor**.
Learning only reads the running receiver's bounded observation buffer; it neither
sends RF nor registers another listener. It cannot distinguish two transmitters
that send the same protocol/ID, so matching a display is essential. Previously
contaminated history is retained. `GET /api/sensors/learn` returns only decoded
candidate summaries under the usual trusted-Host check, without raw packets.

New local decoding supports **Fine Offset**, with IDs from 0 to 255. Use each
card's **⋯** button to edit its name or RF ID, or delete the sensor. Duplicate
protocol/ID registrations are rejected. New sensors wait for their next radio
broadcast; no RF transmission is needed. Raw unsupported protocols are still
retained as observations, but registering them does not add a decoder.

Editing retains the sensor's history. Changing its RF identity clears its latest
displayed readings until fresh reception, while retaining that logical sensor's
history and event links. Edits merge with the newest database record so an open
editor cannot overwrite live readings. Reception rechecks identity/deletion under
a write lock, preventing a late packet from undoing an edit or recreating a deleted
record. Deletion confirms removal of the sensor and its history; personal Dashboard
tiles disappear automatically. Linked sensor event triggers/conditions must be
removed before deleting the sensor.

Valid local Fine Offset receptions now populate the private SQLite
`sensor_history` table. It retains the latest reading of each field per minute
for 90 days; larger chart ranges are returned as labeled averages in at most
1441 buckets. History is fetched only when expanded and refreshed once a minute.
On the first upgrade start, the remaining valid matching observations in the
old 1000-frame radio buffer are recovered with their original reception times.
Older discarded readings cannot be reconstructed. Imported account values are
not fabricated into local history. History is included in normal database backups.

`GET /api/sensors/<id>/history?hours=24` serves a validated history range.
`GET /api/state?profile=Jimmy` returns that user's Dashboard alongside shared data;
without a selected profile it returns an empty Dashboard. `POST /api/profile` with
`{"name":"Jimmy"}` chooses or creates a profile. `POST /api/dashboard` saves
`{"profile":"Jimmy","items":[{"kind":"devices","id":"..."},
{"kind":"sensors","id":"..."}]}` under the existing Host/Origin/CSRF checks.
The private `dashboard_profiles` table stores each normalized name's ordered
selection. Deleted records are omitted automatically. The legacy `dashboard_items`
setting is preserved for recovery and initially copied to Jimmy without overwriting
later personal edits. These preferences do not modify scheduler or RF settings.

The named-profile update passed 100 tests and a two-browser check: independent
users, the same name on another browser, live synchronization, remembered names,
case/space normalization, cancel, mobile layout and automatic-refresh scroll
preservation. Production checks confirmed Jimmy's five pre-existing tiles and
their exact order through LAN/mDNS/Tailscale, with scheduler and RF still enabled.

Verified on 2026-11-19: 96 tests pass; isolated browser checks exercised mixed
selection, ordering, save/reload/cancel, alphabetical compact cards, separate
graphs, range changes, refresh persistence, and mobile layout. Production LAN,
mDNS and Tailscale APIs remain available; the receiver is listening and scheduler
and RF settings remain enabled. A private database backup was created before the
service restart. QA uses an isolated private database with no radio or engine
threads; no test command was transmitted.

## Imported account records

The complete private export `secrets/recovery/telldus-account-20261117T163843Z.json`
was imported once, atomically, into `secrets/controller/controller.sqlite`:

- 40 devices/groups, including all 35 RF parameter definitions and 5 groups.
- 3 sensors with last-exported readings retained until replaced by local RF data.
- 46 schedules, preserving the original 42 active and 4 inactive settings.
- 1 disabled block-heater event with its complete original configuration retained.

All 42 active schedules have a calculated next run. Import is idempotent and never
silently overwrites local edits. The UI supports device/group editing, schedule
create/edit/delete/enable, event create/edit/delete, sensor add/edit/delete and action
history. Device deletion is refused while schedules/groups/event actions refer to it.
Group expansion detects cycles and deduplicates shared members.

The imported **Motorvärmare** event now supports the owner's explicitly specified
local heating rule. Its existing **Ute** sensor, **07:45** departure, Mon–Fri days,
04:00–08:00 start window, target and disabled state are preserved. No automatic
firmware changes or cloud operations are tied to editing records.

## Block-heater rule and event editor

Select **Events → Edit → Block heater** to edit the temperature sensor, departure,
temperature boundaries, heating minutes, heater device and switch-off delay.
The default delay is **15 minutes after departure**, and is independently editable.
Existing events remain disabled until the user enables them. Default heating bands:

| Temperature | Heating minutes |
| --- | --- |
| Above +10°C | 0 |
| +5°C through +10°C | 30 |
| 0°C to below +5°C | 45 |
| −5°C to below 0°C | 60 |
| −10°C to below −5°C | 90 |
| −15°C to below −10°C | 120 |
| Below −15°C | 150 |

Shared boundaries use the warmer range; exactly +10°C heats for 30 minutes.
Each event stores its own table under the trigger's `bands` (`minTemp`, `minutes`),
with a final `minTemp: null` band. The first threshold is exclusive; later lower
bounds are inclusive. `offMinutes` defaults to 15. Boundaries must strictly decrease;
durations and switch-off delay are integer minutes from 0 to 1440. Existing imported
triggers without a table use these defaults; opening/canceling never rewrites them.

Only finite, **local RF** temperature readings at most **15 minutes old** can start
heating. Until heating starts, the latest temperature determines the start window.
If a fresh reading arrives after the calculated start but before departure, heating
starts immediately for the remaining time. Zero-minute bands do not start a cycle.
Once started, that departure date runs only once, with a fixed delayed OFF; later
temperature changes do not repeatedly switch it on. Weekday conditions refer to
the departure day (including starts the evening before); start-window conditions
refer to the actual start time. Nonexistent DST departures are skipped; repeated
wall times use the first occurrence and do not duplicate the cycle.

ON, delayed OFF and the occurrence marker are queued atomically. A started cycle's
OFF remains pending when automations are paused or its event is edited/deleted.
It also runs after an outage even if over five minutes late; this exception applies
only to pending `blockheater-off:` cleanup actions, never to old ON commands or
uncertain transmissions. Offline cleanup retries are bounded to ten one-minute
retries; an uncertain ACK is not blindly retransmitted. Active cleanup blocks
deletion of its physical target, and sensor references prevent accidental sensor
deletion. An ACK still confirms transmission, not the physical receiver's state.

The event editor shows only the selected trigger's fields: clock time, solar
offset, sensor threshold, device state, or block-heater settings. Brightness appears
only for DIM; heater actions are ON with no extra delay; repeat intervals appear
only for sensor/device triggers. Time-window fields appear only when enabled.
Hidden irrelevant inputs are disabled. Existing associated sensors/devices,
condition groups/IDs and additional triggers/actions are retained when editing the
primary rule. Trigger-specific drafts survive switching types before saving.

### Arm an event once

In the event editor, enable **Event enabled** and **Run once, then disable**.
The card shows **Armed once**. Its next valid occurrence queues all associated
actions and automatically disables the event in the same SQLite transaction.
The card then shows **Triggered once**; this confirms triggering, not successful
RF delivery. Activity retains each action's delivery result. The option stays
selected so enabling the event again re-arms it for another occurrence.

Disabled event cards also have a direct **Arm once** button. It enables the saved
event in run-once mode without opening the editor, and disappears while the event
is enabled. It returns when the event is disabled again. The button uses
`POST /api/events/<id>/arm-once` with an empty object: the server reads the current
definition, validates it, rejects already-enabled events and detects concurrent
edits instead of overwriting them. It does not accept replacement configuration.

Automatic disabling does not cancel already queued delays or a heater cycle's
delayed OFF. Restarting, simultaneous triggers, and multiple matching triggers
cannot queue a second occurrence. Failed conditions, stale temperature, zero-minute
heating bands, and failed queue creation do not consume the arming. Once queued,
the event remains disabled even if RF delivery subsequently fails or is uncertain.
Manual edits/pause retain their existing ordinary-action cancellation policy;
heater OFF cleanup remains protected. Unchecked events continue repeating normally.

`runOnce` stores the option; `runOnceTriggeredAt` records the queued occurrence.
Re-enabling clears the latter marker. A stale editor opened before triggering
cannot accidentally re-arm the event; reopen it to deliberately re-enable. The latest suite passed **139 tests**,
including atomic auto-disable, delayed actions, re-arm, concurrent triggers,
rollback, restart deduplication, repeating events and a complete one-shot heater
cycle. UI changes were exercised against an isolated private database and fake
provider; no production event was armed as a test.

Verified on 2026-11-21 with 128 tests, including band boundaries, custom delay,
freshness, disabled/weekend/window cases, overnight/DST departures, atomic queues,
pause/edit/delete/outage cleanup and uncertain-ACK non-replay. Isolated browser
checks covered editable tables, relevant fields, preserved associated records,
drafts/cancel and phone-width layout. Production read-only checks confirmed the
original event was unchanged and disabled, with defaults available through LAN
and Tailscale. No heater RF test was sent.

## Scheduler and event semantics

The worker runs every second independently of the browser. SQLite holds occurrence
identities, pending actions, retries and history across restarts. Two processes
cannot use the same controller database concurrently (a process lock is held).
An action found mid-execution after a restart is marked unknown rather than replayed.
Occurrences have deterministic action IDs so re-planning cannot duplicate them.

- Time zone is imported, currently Europe/Stockholm. Repeated autumn wall times
  run once at fold 0; nonexistent spring times are skipped.
- Astral 3.2 calculates sunrise/sunset locally from the imported coordinates; solar
  events absent during polar day/night are skipped. Offsets are minutes.
- Random delay is from zero to the selected interval, in minutes, independently
  deterministic per job/day so a restart never moves the planned occurrence.
- Repeats retain their RF-repeat meaning. Offline retries retain their count and
  interval **in minutes**. A permanently blocked action is not retried as offline.
- Ordinary occurrences/actions more than five minutes overdue are not replayed after an
  outage. This avoids a burst of old ON commands when Argus returns. The selected
  catch-up limit is a local policy, not claimed identical to every Telldus scenario.
  A started block-heater cycle's pending OFF is the explicit cleanup exception.
- Events support time, sunrise, sunset, sensor thresholds, device-state and block-heater triggers.
  Triggers are ORed; condition groups are ORed with AND inside each group. Sensor
  conditions require readings newer than 15 minutes. Threshold triggers fire on
  crossings, with minimum repeat intervals in seconds and delayed actions.
- Pausing automations cancels queued scheduled/event actions and stops new ones;
  fresh radio reception continues. Editing a schedule/event cancels its old pending
  actions. Inactive rules do not schedule actions.

Device-state triggers follow acknowledged local commands; radio receivers do not
confirm actual light state. Receiving and mapping every remote-control protocol
to device state is not implemented. Raw Oregon and other frames are retained without fabricated temperature
values. Fine Offset decoding uses the official Telldus bit layout plus the CRC
check already present in the firmware. Sensor matches use protocol and RF sensor ID,
not account API IDs or names.

The UI's event editor builds common single-primary-trigger/action rules, retaining
additional imported triggers/actions; it is not a complete clone of Telldus's drag
and drop editor. Existing imported data remains in the original private export.

## Service operations

```sh
systemctl --user status tellstick-controller.service
systemctl --user restart tellstick-controller.service
systemctl --user stop tellstick-controller.service
journalctl --user -u tellstick-controller.service -n 30
curl http://127.0.0.1:8768/api/health
```

Service definition: `controller/service/tellstick-controller.service`. Interpreter:
`/opt/tellstick/tellstick-local/.venv/bin/python`. `Restart=on-failure`, five-second
restart delay, private runtime files and a process umask of 0077 are configured.
The receive thread reconnects if the TellStick is unavailable. The hardware supports
one registered UDP listener, so another CLI monitor replaces the service's listener;
restart this service after using a separate monitor.

To recreate installation from this checkout:

```sh
python3.12 -m venv --system-site-packages .venv
.venv/bin/python -m pip install 'astral==3.2'
.venv/bin/python -m controller.server \
  --import-export secrets/recovery/telldus-account-20261117T163843Z.json --init-only
systemctl --user enable --now /opt/tellstick/tellstick-local/controller/service/tellstick-controller.service
loginctl enable-linger jimmy
```

For a foreground instance, stop the service first, then run
`.venv/bin/python -m controller.server`. It binds only to loopback. Access from
another machine can use SSH forwarding (`ssh -L 8768:127.0.0.1:8768 jimmy@argus`)
and then http://127.0.0.1:8768/ on that machine. No router changes are required.
The web UI relies on local loopback or the authenticated private Tailscale network
for access, rather than a separate dashboard login. The backend stays bound to
loopback. Exact Host/Origin checks and a per-process CSRF token protect mutations
from other sites; forwarded Host headers are not trusted.
Request logging and cached API responses are disabled.

## Data, backups and verification

The SQLite database, WAL/SHM, process lock and daily backups live under ignored
`secrets/controller/`. Directory permissions are 0700 and data files 0600. They
contain private device RF codes, names, coordinates and automation settings.
They are protected by filesystem permissions, not encryption. No Telldus API
credentials are used or saved by the controller. Raw observations retain the most
recent 1000 frames; this is not an unlimited sensor-history archive.

Automatic consistent SQLite backups use the online backup API once daily, retaining
seven files in `secrets/controller/backups/`. Copy these elsewhere if an independent
backup is wanted. Do not copy only an actively written SQLite file while ignoring
its WAL. To restore, stop the service, preserve the current database and WAL/SHM,
restore a selected complete backup as controller.sqlite with mode 0600, remove the
old WAL/SHM only after preserving them, then restart the service.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

72 automated tests passed, including schedule DST/random/solar semantics, restart
and crash-window deduplication, retry units, expired pending actions, groups,
paused events, delayed actions, sensor crossings/CRC consistent database backups, and isolation of invalid rules so other jobs continue.
HTTP checks verified all assets, imported counts and CSRF/Origin/Host rejection.
Headless Firefox exercised loaded production data and mobile layout; mutations
(device editing and event creation) were tested only on an isolated QA database.
All three imported sensors were observed with fresh local readings. The production
service is enabled, active, and has a current scheduler heartbeat with RF enabled after the authorized firmware and physical tests.

Sources: [Telldus scheduler guide](https://download.telldus.com/TellStick/Guides/Telldus-Live-Schedule-Function.pdf),
[Telldus event guide](https://download.telldus.com/TellStick/Guides/Telldus_Guide_Events_en.pdf),
[official Fine Offset decoder](https://github.com/telldus/telldus/blob/master/telldus-core/service/ProtocolFineoffset.cpp),
[Astral documentation](https://sffjunkie.github.io/astral/package.html).


## X-TX1 protocol and recovery

Host transport/encoders: tellstick_local/transmit.py. Firmware source overlay:
firmware-build/tx-profile/, generated only in firmware-work/source-transmit; the
original firmware repository is not modified. Build/validation tools are
firmware-build/prepare_transmit.py, build_lite.py --transmit, and validate_transmit.py.
The installed pinned HEX SHA-256 is
f9ed220b5cffca1e8ef34d8788a3e156b9b6b1f59eed17bbfcf53926deb95596.

The wire request contains a magic/version, 32-bit request identity, frame count,
gap and alternating HIGH/LOW durations in 10 µs units. Maximum 160 pulses, 600 units
per pulse, 12000 units total, 100 frames and 50 ms gap are checked before RF pins
change. The firmware caches 16 completed request identities. A protocol operation
uses the original ten waveform repeats, multiplied by the user's repeat setting.
Only ON, OFF and DIM are exposed by the host encoder; learn/bell/group-bit broadcasts
are not. Groups expand on Argus to their exact member devices.

The original Telldus protocol source is pinned at
2598bbed16ffd701f2a07c99582f057a3decbaf3 in the isolated reference checkout.
Specifically ProtocolNexa.cpp and ProtocolComen.cpp define pulse mappings, Comen
house conversion, 1-based unit handling and the dimmer-ON workaround. Tests cover
packet validation, GPIO-before-validation exclusion and duplicate suppression using
host-side C stubs; physical timing still depends on the real hardware clock.

Application firmware still has no remote reboot handler. Firmware readback or
rollback begins with a coordinated USB power-cycle at recovery IP 192.168.97.60,
using Argus temporary IP 192.168.97.149. Existing GET-only and stock rollback tools
remain available. Do not upload a complete raw BIN as an application HEX.
See firmware-build/RECOVERY.md for installation, readback and RF-test private records.


## Private remote access with the existing Tailscale installation

Argus already has Tailscale and HTTPS configured. Existing surveillance is served
at https://argus.tail265095.ts.net/ on 443, proxying to 127.0.0.1:8766.
The dashboard uses a separate private endpoint:
**https://argus.tail265095.ts.net:8443/**, proxying to 127.0.0.1:8768.

The controller side is configured and verified: its systemd ExecStart includes
`--trusted-origin=https://argus.tail265095.ts.net:8443`, while normal localhost
origins continue to work. Only that exact extra HTTPS origin is trusted; wildcard
hosts, arbitrary forwarded headers, other origins and missing CSRF tokens fail.
Seven added regression tests pass (79 tests total). The service was reloaded only
after checking no RF action was running. Schedules and RF remain enabled.

Tailscale's Serve configuration change requires administrator permission on this
host (no operator user is configured). The non-root attempt was denied by
Tailscale, not automatic approval review. The user completed the administrator command below. The private HTTPS dashboard,
API and exact remote Origin/CSRF path were then verified with TLS certificate
validation; the original surveillance mapping remained unchanged:

```sh
sudo tailscale serve --bg --https=8443 http://127.0.0.1:8768
```

This adds a Serve endpoint within the tailnet; no public Funnel is enabled.
The original 443 mapping was captured privately under
secrets/controller/tailscale-serve-before-<timestamp>.json and verified unchanged.
Do not use `tailscale serve reset`, which would also remove surveillance routing.

After that command succeeds, connect the phone's existing Tailscale app, then open
the dashboard HTTPS link. Test outside Wi-Fi using mobile data. Tailscale access
policies must allow the phone to connect to Argus on TCP8443. The device's Tailscale
node key expiration and Argus uptime also affect remote access; scheduling itself
continues locally without a phone connection. No router port forwarding or DNS
change is required. See [Serve documentation](https://tailscale.com/docs/reference/tailscale-cli/serve).


Remote access verification completed on 2026-11-17: private HTTPS8443 serves the
actual dashboard and API successfully, and a deliberately non-mutating validation
request passed the trusted remote Origin/CSRF checks. HTTPS443 still proxies to
surveillance port8766; public Funnel is not enabled. Scheduling and RF remain
enabled with a current worker heartbeat. The verification was from Argus; testing
on the phone over mobile data is the final user-side connectivity check.


## Direct LAN access / tellstick hostname

Use **http://tellstick.local/** on the home network. A persistent user service
publishes this IPv4 address through Avahi mDNS; the controller explicitly trusts
this HTTP origin and its port8768 variant. Actual name resolution, HTTP/API access,
and Origin/CSRF validation passed on Argus. Phone testing remains pending.
Direct IP access at http://192.168.1.149/ still works. Router DNS and IPv6 need no
changes for this approach. See [LAN access instructions](LAN-ACCESS.md). Existing
private Tailscale and surveillance routes are preserved. The controller itself
continues to bind only to loopback.
