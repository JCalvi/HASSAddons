"""Selective QUE state publishing tests without an MQTT broker."""
import copy
import unittest
from types import SimpleNamespace

from full_bridge import FullActronQueBridge
from ui_bridge import ActronQueLocalBridge
from state_updates import affected_topics, discovery_might_change


def sample_state():
    return {
        "UserAirconSettings": {
            "isOn": True, "Mode": "COOL", "FanMode": "AUTO",
            "QuietMode": False, "AwayMode": False, "EnabledZones": [True, True],
            "TemperatureSetpoint_Heat_oC": 20.0,
            "TemperatureSetpoint_Cool_oC": 26.0,
        },
        "MasterInfo": {"LiveTemp_oC": 23, "LiveOutdoorTemp_oC": 20,
                       "LiveHumidity_pc": 48, "ControlAllZones": False},
        "NV_SystemSettings": {"SystemName": "Workshop"},
        "LiveAircon": {
            "CompressorMode": "COOL", "CompressorCapacity": 50,
            "OutdoorUnit": {"CompPower": 1400}, "CoilInlet": 15,
            "FanPWM": 25, "FanRPM": 200,
        },
        "Alerts": {"CleanFilter": False},
        "ACStats": {"NV_FanRunTime_10m": 60},
        "RemoteZoneInfo": [
            {
                "NV_Exists": True, "NV_Title": "Bedroom",
                "LiveTemp_oC": 23, "ZonePosition": 10,
                "TemperatureSetpoint_Heat_oC": 20,
                "TemperatureSetpoint_Cool_oC": 26,
                "RemoteTemperatures_oC": {"a": 23},
                "Sensors": {"a": {"Battery_pc": 70, "lastRssi": -55}},
            },
            {
                "NV_Exists": True, "NV_Title": "Kitchen",
                "LiveTemp_oC": 24, "ZonePosition": 8,
                "TemperatureSetpoint_Heat_oC": 20,
                "TemperatureSetpoint_Cool_oC": 26,
                "RemoteTemperatures_oC": {"b": 24},
                "Sensors": {"b": {"Battery_pc": 60, "lastRssi": -60}},
            },
        ],
    }


class StateSelectionTests(unittest.TestCase):
    def setUp(self):
        self.bridge = FullActronQueBridge()
        self.bridge.state = sample_state()
        self.bridge.mqtt_connected = True
        self.messages = []
        self.discoveries = 0
        self.bridge.mqtt_publish = self.record
        self.bridge.publish_discovery = self.discover
        self.bridge._zone_signature = self.bridge._zone_signature_value()

    def record(self, topic, payload, retain=False):
        self.messages.append((topic.rsplit("hass-actronque-local/", 1)[-1], payload, retain))

    def discover(self):
        self.discoveries += 1

    def update(self, changes):
        self.messages.clear()
        self.bridge.handle_walllink_message({"Data_Change": changes})
        return {t: v for t, v, _ in self.messages if t != "event/change"}

    def test_zone_temperature_does_not_rebuild_unrelated_entities(self):
        published = self.update({"RemoteZoneInfo[0].LiveTemp_oC": 25.5})
        self.assertEqual(published, {"zone/1/temperature/state": 25.5})
        self.assertEqual(self.discoveries, 0)

    def test_mode_dependent_target_uses_actual_mode(self):
        published = self.update({"RemoteZoneInfo[0].TemperatureSetpoint_Cool_oC": 28.0})
        self.assertEqual(published, {
            "zone/1/temperature/high/state": 28.0,
            "zone/1/temperature/target/state": 28.0,
        })
        published = self.update({"UserAirconSettings.Mode": "HEAT"})
        self.assertEqual(published["climate/temperature/target/state"], 20.0)
        self.assertEqual(published["zone/1/temperature/target/state"], 20.0)
        self.assertEqual(published["zone/2/temperature/target/state"], 20.0)

    def test_compressor_and_on_changes_update_derived_action(self):
        published = self.update({"LiveAircon.CompressorMode": "HEAT"})
        self.assertEqual(published, {
            "compressor_mode/state": "HEAT", "climate/action/state": "heating",
        })
        published = self.update({"UserAirconSettings.isOn": False})
        self.assertEqual(published["aircon/state"], "OFF")
        self.assertEqual(published["climate/mode/state"], "off")
        self.assertEqual(published["climate/action/state"], "off")

    def test_one_sensor_update_and_structure_discovery(self):
        published = self.update({"RemoteZoneInfo[0].Sensors.a.lastRssi": -45})
        self.assertEqual(published, {"zone/1/sensor/a/rssi/state": -45})
        self.assertEqual(self.discoveries, 0)
        published = self.update({"RemoteZoneInfo[0].RemoteTemperatures_oC.new": 22})
        self.assertEqual(published, {"zone/1/sensor/new/temperature/state": 22})
        self.assertEqual(self.discoveries, 1)
        self.update({"RemoteZoneInfo[0].Sensors.a.Battery_pc": 255})
        self.assertEqual(self.discoveries, 2)

    def test_master_temperature_and_zone_enable(self):
        published = self.update({"MasterInfo.LiveTemp_oC": 25})
        self.assertEqual(published, {"temperature/state": 25, "indoor_temperature/state": 25})
        published = self.update({"UserAirconSettings.EnabledZones[1]": False})
        self.assertEqual(published, {"zone/2/enabled/state": "OFF"})

    def test_unknown_leaf_is_ignored_but_event_still_emitted(self):
        published = self.update({"LiveAircon.UnusedTelemetry": 12})
        self.assertEqual(published, {})
        self.assertTrue(any(t == "event/change" for t, _, _ in self.messages))
        self.assertIsNone(affected_topics(["RemoteZoneInfo[0].Sensors"]))
        self.assertTrue(discovery_might_change(["RemoteZoneInfo[0].Sensors"]))

    def test_full_refresh_and_whole_object_replacement(self):
        self.messages.clear()
        self.bridge.handle_walllink_message({"Data_All": copy.deepcopy(sample_state())})
        self.assertEqual(self.discoveries, 1)
        full = {t for t, _, _ in self.messages}
        self.assertIn("zone/1/temperature/state", full)
        self.assertIn("zone/2/sensor/b/rssi/state", full)
        self.assertIn("climate/temperature/target/state", full)
        published = self.update({"MasterInfo": {"LiveTemp_oC": 28}})
        self.assertEqual(published["temperature/state"], 28)
        self.assertEqual(published["indoor_temperature/state"], 28)
        self.assertIn("zone/1/temperature/state", published)

    def test_local_optimistic_write_selective_update(self):
        self.bridge.walllink._send_json = lambda payload: None
        self.messages.clear()
        self.bridge._write_temp("UserAirconSettings.TemperatureSetpoint_Cool_oC", "27")
        published = {t: v for t, v, _ in self.messages}
        self.assertEqual(published, {
            "climate/temperature/high/state": 27.0,
            "climate/temperature/target/state": 27.0,
        })


if __name__ == "__main__":
    unittest.main()


class UiRuntimeTests(unittest.TestCase):
    """Use the exact production bridge class, including its overridden methods."""

    def setUp(self):
        self.bridge = ActronQueLocalBridge()
        self.bridge.state = sample_state()
        self.bridge.mqtt_connected = True
        self.messages = []
        self.bridge.mqtt_publish = lambda topic, payload, retain=False: self.messages.append(
            (topic.removeprefix(self.bridge.topic_prefix + "/"), payload)
        )
        self.bridge.publish_discovery = lambda: None
        self.bridge._zone_signature = self.bridge._zone_signature_value()

    def update(self, changes):
        self.messages.clear()
        self.bridge.handle_walllink_message({"Data_Change": changes})
        return dict(tup for tup in self.messages if tup[0] != "event/change")

    def zone_command(self, mode):
        self.messages.clear()
        writes = []
        self.bridge.walllink._send_json = writes.append
        msg = SimpleNamespace(
            topic=f"{self.bridge.topic_prefix}/zone/1/mode/set",
            payload=mode.encode(),
        )
        self.bridge.on_mqtt_message(None, None, msg)
        return writes, dict(self.messages)

    def test_zone_active_modes_change_shared_system_mode(self):
        for mode, raw in (("auto", "AUTO"), ("cool", "COOL"),
                          ("heat", "HEAT"), ("fan_only", "FAN")):
            for other_enabled in (True, False):
                with self.subTest(mode=mode, other_enabled=other_enabled):
                    self.bridge.state = sample_state()
                    settings = self.bridge.state["UserAirconSettings"]
                    settings["isOn"] = False
                    settings["EnabledZones"] = [False, other_enabled]
                    writes, topics = self.zone_command(mode)
                    self.assertEqual(len(writes), 1)
                    self.assertEqual(writes[0]["Data_Change"], {
                        "UserAirconSettings.isOn": True,
                        "UserAirconSettings.Mode": raw,
                        "UserAirconSettings.EnabledZones[0]": True,
                    })
                    self.assertEqual(settings["EnabledZones"], [True, other_enabled])
                    self.assertEqual(topics["climate/mode/state"], mode)
                    self.assertEqual(topics["zone/1/mode/state"], mode)
                    self.assertEqual(topics["zone/2/mode/state"],
                                     mode if other_enabled else "off")

    def test_zone_off_and_legacy_on_only_change_zone_enable(self):
        for mode, enabled in (("off", False), ("on", True)):
            with self.subTest(mode=mode):
                writes, _ = self.zone_command(mode)
                self.assertEqual(len(writes), 1)
                self.assertEqual(writes[0]["Data_Change"], {
                    "UserAirconSettings.EnabledZones[0]": enabled,
                })
                settings = self.bridge.state["UserAirconSettings"]
                self.assertTrue(settings["isOn"])
                self.assertEqual(settings["Mode"], "COOL")
                self.assertTrue(settings["EnabledZones"][1])

    def test_zone_invalid_mode_is_ignored(self):
        writes, topics = self.zone_command("invalid")
        self.assertEqual(writes, [])
        self.assertEqual(topics, {})

    def test_full_snapshot_survives_and_reports_live_action(self):
        state = sample_state()
        state["LiveAircon"]["OutdoorUnit"]["CompressorOn"] = False
        state["LiveAircon"]["AmRunningFan"] = False
        self.bridge.handle_walllink_message({"Data_All": state})
        topics = dict(self.messages)
        self.assertEqual(topics["climate/action/state"], "idle")
        self.assertEqual(topics["zone/1/action/state"], "idle")
        self.assertIn("zone/2/mode/state", topics)

    def test_zone_enable_changes_only_its_ui_mode_and_action(self):
        topics = self.update({"UserAirconSettings.EnabledZones[0]": False})
        self.assertEqual(topics["zone/1/mode/state"], "off")
        self.assertEqual(topics["zone/1/action/state"], "off")
        self.assertNotIn("zone/2/mode/state", topics)

    def test_live_compressor_and_fan_actions(self):
        # Compressor reports idle even if CompressorMode remains COOL.
        topics = self.update({"LiveAircon.OutdoorUnit.CompressorOn": False})
        self.assertEqual(topics["climate/action/state"], "idle")
        self.assertEqual(topics["zone/1/action/state"], "idle")
        topics = self.update({"LiveAircon.AmRunningFan": True})
        self.assertEqual(topics["climate/action/state"], "fan")
        self.assertEqual(topics["zone/2/action/state"], "fan")
        topics = self.update({"LiveAircon.OutdoorUnit.CompressorOn": True})
        self.assertEqual(topics["climate/action/state"], "cooling")

    def test_sensor_normalisation_is_preserved(self):
        topics = self.update({"LiveAircon.CompressorCapacity": 255})
        self.assertEqual(topics["compressor_capacity/state"], 0)
        topics = self.update({"LiveAircon.FanPWM": 255})
        self.assertEqual(topics["fan_pwm/state"], 0)
        topics = self.update({"RemoteZoneInfo[0].LiveTemp_oC": 25.54})
        self.assertEqual(topics["zone/1/temperature/state"], 25.5)

    def test_humidity_updates_have_whole_percent_deadband(self):
        topic = f"{self.bridge.topic_prefix}/humidity/state"
        self.bridge._retained_state_cache[topic] = 48

        # Sub-1% raw fluctuations should not reach MQTT/recorder.
        topics = self.update({"MasterInfo.LiveHumidity_pc": 48.8})
        self.assertNotIn("humidity/state", topics)

        # A whole percentage-point movement is published as an integer.
        topics = self.update({"MasterInfo.LiveHumidity_pc": 49.1})
        self.assertEqual(topics["humidity/state"], 49)
        self.assertEqual(self.bridge.state["MasterInfo"]["LiveHumidity_pc"], 49.1)

        # A cleared publication cache (as on reconnect) sends the latest reading.
        self.bridge._retained_state_cache.clear()
        topics = self.update({"MasterInfo.LiveHumidity_pc": 49.3})
        self.assertEqual(topics["humidity/state"], 49)

    def test_unexposed_leaf_and_reconnect_full_refresh(self):
        self.assertEqual(self.update({"LiveAircon.UnexposedField": 123}), {})
        self.messages.clear()
        self.bridge.publish_current_state()
        topics = dict(self.messages)
        self.assertIn("zone/1/mode/state", topics)
        self.assertIn("climate/action/state", topics)
