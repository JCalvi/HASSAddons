# Actron QUE Local

Direct local Home Assistant control of ActronAir QUE systems using the native WallLink protocol.

This add-on is designed as a local replacement for `hass-actronque`: it keeps the familiar Home Assistant entity IDs based on the real QUE master serial, but communicates directly with the wall controller instead of using the Actron cloud.

## Features

- Full local HVAC control over WallLink TCP.
- Multiple independent QUE systems from one add-on instance.
- Main and zone climate entities with selectable single-target or separate Heat/Cool target control.
- Away Mode, Control All Zones, Constant Fan and Quiet Mode controls.
- Indoor and outdoor temperature, humidity, compressor mode/capacity/power, coil inlet temperature, fan PWM/RPM and filter diagnostics.
- Wireless zone-sensor battery and RSSI where available.
- Automatic reconnect and MQTT Discovery.
- Guided synthetic-secondary setup for both master-only systems and systems that already have a physical secondary controller.
- Multi-QUE first-time setup is automatically serialized so only one QUE performs UDP discovery/pairing at a time.
- Home Assistant setup-status sensor and **Redo Secondary Controller Setup** button.
- Optional raw WallLink state and Data_Change event topics for diagnostics.

## Home Assistant entity IDs

The add-on deliberately mirrors the entity naming used by `hass-actronque` so existing dashboards, automations and scripts can keep using the same IDs.

Examples:

- `climate.actronque_<master_serial>`
- `climate.actronque_<master_serial>_zone_4_alex_bed`
- `sensor.actronque_<master_serial>_temperature`
- `switch.actronque_<master_serial>_control_all_zones`

The serial is read from each actual QUE master, so multiple QUE systems remain distinct.

## Zone operating modes

Selecting Auto, Cool, Heat or Fan Only on a room climate entity enables that room, turns the QUE system on and selects the requested system-wide HVAC mode. All other enabled rooms share that mode; their enabled/disabled status is unchanged. Selecting Off disables only that room and does not turn off the main system. Use the main climate entity to turn the entire system off.

## Multiple QUE systems

`master_ip` accepts one QUE endpoint or a comma-separated list. The normal WallLink port is `19296`; it may be omitted.

Examples:

```yaml
master_ip: 192.168.1.218
```

```yaml
master_ip: 192.168.1.218:19296, 192.168.1.219:19296
```

`serial` follows the same positional-list model. For multiple systems you may supply matching synthetic-secondary serials in the same order:

```yaml
serial: FA000001, FA000002
```

If additional synthetic serials are omitted, the add-on generates unique serials for the additional QUE units. `existing_secondary_serial` can also contain a matching comma-separated positional list; leave an entry blank where automatic physical-secondary detection should be used.

Each QUE has an independent WallLink connection, MQTT transport namespace, Home Assistant device identity and persisted secondary-setup state. Normal operation is concurrent. If more than one QUE requires first-time automatic secondary setup, the add-on automatically allows only one unit at a time to perform UDP discovery/pairing; the next unit is enabled after the previous unit records setup completion.

Existing single-QUE configurations remain valid without modification.

## Migrating from hass-actronque

Do not run both add-ons as active controllers for the same QUE system at the same time.

Recommended migration:

1. Stop and disable `hass-actronque`.
2. Remove its MQTT-discovered device/entities from Home Assistant if they remain registered.
3. Install/configure `Actron QUE Local`.
4. Start the local add-on and allow MQTT Discovery to recreate the device.
5. Existing dashboards and automations should continue using the same entity IDs.

The local add-on uses its own MQTT discovery topics internally, but advertises cloud-compatible Home Assistant entity IDs and device identity.

## One-time secondary-controller setup

Each QUE master treats the Home Assistant add-on as a synthetic secondary wall controller. If the synthetic controller is already paired, that unit connects normally and setup completes automatically.

### Master-only system — no physical secondary

If the installation has only the QUE master controller, leave `existing_secondary_serial` blank for that unit.

1. Start the add-on with **Automatic secondary setup** enabled.
2. The add-on checks for an existing physical secondary.
3. If none is detected, the setup status asks you to select **Connect another controller** on the QUE master.
4. The add-on announces its synthetic secondary controller and pairs directly into the available secondary slot.
5. After pairing, the add-on raises `NV_SystemSettings.MaxSecondaryControllers` to the configured value (normally `2`) through the new local connection.
6. Setup is marked complete and normal local control starts.

No controller needs to be powered off or impersonated in a master-only installation.

### System with an existing physical secondary

For a typical system with one master and one physical secondary already paired:

1. Start the add-on with **Automatic secondary setup** enabled.
2. Leave the real secondary powered while the add-on detects its serial, or enter the serial manually in `existing_secondary_serial`.
3. When the setup-status sensor/log asks, power off the physical secondary and reboot the QUE master.
4. The add-on temporarily identifies as the known secondary and raises `NV_SystemSettings.MaxSecondaryControllers` to the configured value (normally `2`).
5. On the QUE master, select **Connect another controller**.
6. The add-on announces the synthetic controller and waits for the master to accept it.
7. When setup reports complete, power the original secondary back on.

The setup state is stored separately under `/data` for each configured QUE, so normal add-on restarts do not repeat the pairing process.

If setup needs to be repeated later, press **Redo Secondary Controller Setup** for that QUE in Home Assistant.

## Temperature target mode

**Separate Heat/Cool Targets** controls how the existing master and zone climate entities present their target temperature. Entity IDs do not change when this option is changed.

| Setting | Climate control |
| --- | --- |
| Off (default) | One target temperature |
| On | Independent heating and cooling targets |

Single-target mode matches the cloud add-on behaviour. In **Cool** mode a target change writes the cooling setpoint; in **Heat** mode it writes the heating setpoint; in **Auto** it writes both setpoints to the selected temperature. In **Off** or **Fan only**, the QUE does not accept a single target change. When displaying a single target in Auto/Off/Fan-only, the add-on uses the midpoint of the stored heating and cooling targets, matching the cloud add-on.

Changing this option keeps the same climate entity IDs, but Home Assistant automations that explicitly use a single `temperature` target versus `target_temp_high` / `target_temp_low` should match the selected mode.

## Important options

- `master_ip` — one QUE master address or a comma-separated list. Each address can be `IP:port`; if the port is omitted it defaults to `19296`.
- `serial` — synthetic Home Assistant secondary serial, or a matching comma-separated list for multiple QUEs. Missing additional serials are generated automatically.
- `auto_secondary_setup` — enables guided one-time setup. Multi-QUE setup is serialized automatically.
- `existing_secondary_serial` — optional known physical-secondary serial, or matching positional list. Leave blank where automatic detection should be used.
- `max_secondary_controllers` — controller limit used during setup; normally `2`, allowing Home Assistant and one physical secondary to coexist.
- `setup_retry_delay` — delay between setup retries while waiting for physical steps.
- `separate_heat_cool_targets` — `false` (default) for one target temperature; `true` for independent heating and cooling targets.
- `topic_prefix` — internal MQTT topic prefix.
- `publish_raw_state` — publishes the full current QUE state for diagnostics (off by default).
- `log_data_changes` — logs incoming WallLink `Data_Change` details (off by default).

## MQTT discovery traffic

From 2026.10.5, unchanged retained discovery configurations and empty cleanup
messages are suppressed within an MQTT connection. Repeated complete QUE
snapshots no longer trigger a fresh discovery pass unless zone/sensor structure
or device identity has changed. On MQTT reconnect, a complete discovery
snapshot is published again so the broker can recover retained configurations.
Availability updates, changes and command messages remain unsuppressed.

## Selective state updates

From 2026.10.3, incoming WallLink changes refresh only MQTT topics affected by
those specific paths (including dependent climate modes/targets and zone states).
Complete state and discovery synchronisation still occurs on initial connection,
full controller snapshots and MQTT reconnect. Native encryption and MQTT retained
state caching remain unchanged.

## Native WallLink acceleration

The add-on compiles a small native C stream-cipher library for AMD64 and ARM64.
It uses 32-bit unsigned state registers for exact protocol compatibility.
The existing Python cipher remains an automatic fallback if the native library
cannot be loaded. Base64 framing, JSON and control logic remain in Python.
Native/Python parity and malformed-frame tests run during the Docker image build.

## MQTT diagnostics

With the default topic prefix, the first/single QUE uses:

- `hass-actronque-local/status` — WallLink online/offline status.
- `hass-actronque-local/bridge/status` — application/MQTT status.
- `hass-actronque-local/raw/state` — full current QUE state when enabled.
- `hass-actronque-local/event/change` — latest incoming WallLink `Data_Change`.
- `hass-actronque-local/secondary_setup/status` — secondary-controller setup state.
- `hass-actronque-local/secondary_setup/redo` — command topic used by the redo button.

Additional QUE units use isolated subtopics beneath the configured topic prefix.

## Requirements

- Home Assistant OS/Supervised add-on environment.
- MQTT service available to the add-on.
- Network access from Home Assistant to every configured QUE master.
- QUE master IP addresses should be stable, preferably via DHCP reservation.
