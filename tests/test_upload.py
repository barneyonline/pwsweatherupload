"""Render the actual blueprint offline with Home Assistant and synthetic states."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from urllib.parse import parse_qs

from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml_dict, substitute


class UploadTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.hass = HomeAssistant(directory.name)
        self.source = load_yaml_dict(Path("pws_weather_upload.yaml"))
        self.inputs = {"ID": "TEST", "PASSWORD": "dummy&+"}

    def render(self, value, context):
        if isinstance(value, str) and "{" in value:
            return Template(value, self.hass).async_render(context)
        return value

    def upload(self, **samples):
        defaults = {}
        for key, item in self.source["blueprint"]["input"].items():
            for name, spec in item.get("input", {key: item}).items():
                defaults[name] = spec["default"]
        for key, (value, unit) in samples.items():
            entity = "sensor." + key.lower()
            self.hass.states.async_set(entity, value, {"unit_of_measurement": unit})
            defaults[key + "_entity"] = entity
        self.config = substitute(self.source, defaults | self.inputs)
        self.ctx = {}
        for key, value in self.config["variables"].items():
            self.ctx[key] = self.render(value, self.ctx)
        return parse_qs(self.ctx["payload"], strict_parsing=True)

    async def test_conversions(self):
        self.inputs.update(softwaretype=" ", weather_condition="+SN")
        data = self.upload(tempf=("20", "°C"), humidity=("50", "%"),
                           windspeedmph=("10", "kn"), windgustmph=("10", "m/s"),
                           baromin=("101.325", "kPa"), rainin=("25.4", "mm"))
        self.assertEqual(data["PASSWORD"], ["dummy&+"])
        self.assertEqual(data["softwaretype"], ["HomeAssistant"])
        self.assertEqual(data["weather"], ["+SN"])
        self.assertEqual(data["tempf"], ["68.0"])
        self.assertEqual(data["dewptf"], ["48.66"])
        self.assertEqual(data["windspeedmph"], ["11.51"])
        self.assertEqual(data["windgustmph"], ["22.37"])
        self.assertEqual(data["baromin"], ["29.921"])
        self.assertEqual(data["rainin"], ["1.0"])
        self.assertTrue(self.ctx["payload"].endswith("&action=updateraw"))

    async def test_bad_fields_do_not_block_good_ones(self):
        self.upload(tempf=("72", "°F"), humidity=("110", "%"), UV=("NaN", None),
                    winddir=("NW", "°"), rainin=("-1", "in"), baromin=("30", "psi"),
                    yearrainin=("unavailable", "in"), windgustmph=("inf", "mph"))
        self.assertEqual(self.ctx["readings"], {"tempf": 72})
        self.upload(tempf=("0", None), humidity=("0", "%"), winddir=("361", "°"))
        self.assertEqual(self.ctx["readings"], {"tempf": 0, "humidity": 0})

    async def test_empty_observation(self):
        self.upload(tempf=("unknown", "°C"))
        for step in ("condition", "action"):
            self.assertFalse(self.render(self.config[step][0]["value_template"], self.ctx))

    def upload_steps(self):
        actions = self.config["action"][-1]["then"]
        return actions[1]["repeat"]["sequence"][2:] + [actions[-1]]

    async def test_credentials(self):
        self.upload(tempf=("20", "°C"))
        command = self.upload_steps()[0]
        data = self.render(command["data"], self.ctx)
        self.assertEqual(data, {"url": "https://pwsupdate.pwsweather.com/api/v1/submitwx?" + self.ctx["payload"]})
        self.inputs.update(ID=" ", PASSWORD="")
        self.upload(tempf=("20", "°C"))
        self.assertFalse(self.render(self.config["action"][-1]["if"], self.ctx))
        self.inputs.update(external_credentials=True)
        params = self.upload(tempf=("20", "°C"))
        self.assertTrue(self.render(self.config["action"][-1]["if"], self.ctx))
        self.assertNotIn("PASSWORD", params)
        self.assertNotIn("ID", params)
        self.assertEqual(self.render(command["data"], self.ctx), {"observations": self.ctx["payload"]})

    async def test_responses(self):
        self.upload(tempf=("20", "°C"))
        for code, body, expected in [
            (200, {"success": True}, "accepted"),
            (200, {"success": False, "error": "dummy&+"}, "rejected"),
            (200, "invalid credentials", "rejected"),
            (200, "OK", "accepted"),
            (200, "other", "unconfirmed"),
            (401, "failure", "HTTP error"),
            (503, {}, "HTTP error"),
        ]:
            ctx = dict(self.ctx, resp={"status": code, "content": body})
            for name, expr in self.upload_steps()[1]["variables"].items():
                ctx[name] = self.render(expr, ctx)
            self.assertEqual(ctx["outcome"], expected)
            message = self.upload_steps()[-1]["then"][0]["data"]["message"]
            self.assertNotIn("dummy", self.render(message, ctx))

    async def test_clock_and_cooldown(self):
        from datetime import timedelta
        from homeassistant.util.dt import utcnow

        self.inputs["trigger_entities"] = ["sensor.tempf"]
        self.upload(tempf=("20", "°C"))
        condition = self.config["condition"][1]["value_template"]

        def due(age, trigger="clock", **options):
            last = utcnow() - timedelta(seconds=age) if age else None
            ctx = dict(self.ctx, this={"attributes": {"last_triggered": last}},
                       trigger={"id": trigger}, **options)
            return self.render(condition, ctx)

        self.assertFalse(due(0))
        self.assertTrue(due(0, scheduled_interval=1))
        self.assertTrue(due(0, "state", min_upload_interval=5))
        self.assertFalse(due(20, "state", min_upload_interval=5))
        self.assertFalse(due(20, scheduled_interval=1, min_upload_interval=5))
        self.assertTrue(due(301, min_upload_interval=5))
        self.hass.states.async_set("input_datetime.sent", "2025-01-01 00:00:00",
                                   {"has_date": True, "has_time": True, "timestamp": 1735689600})
        self.assertTrue(due(20, "state", min_upload_interval=5, success_helper="input_datetime.sent"))

    async def test_retry_policy(self):
        self.upload(tempf=("20", "°C"))
        steps = self.config["action"][-1]["then"]
        retry = steps[1]["repeat"]
        for code in [0, 408, 500, 503, 200, 401, 403, 429]:
            ctx = {"status": code, "repeat": {"index": 1}, "retries": 3}
            self.assertEqual(self.render(retry["until"], ctx), code in [200, 401, 403, 429])
            ctx["repeat"]["index"] = 4
            self.assertTrue(self.render(retry["until"], ctx))
        delay = retry["sequence"][0]["then"][0]["delay"]["seconds"]
        self.assertEqual([self.render(delay, {"repeat": {"index": i}}) for i in (2, 3, 4)], [5, 10, 20])

    async def test_script_retries_then_logs_final_result(self):
        from homeassistant.core import Context, SupportsResponse
        from homeassistant.helpers import config_validation as cv
        from homeassistant.helpers.script import Script

        calls = []
        logs = []

        async def send(call):
            calls.append(call.data["url"])
            if len(calls) == 1:
                return {"status": 503, "content": ""}
            return {"status": 200, "content": {"success": True}}

        async def log(call):
            logs.append(call.data["message"])

        self.hass.services.async_register("rest_command", "pws_upload", send,
                                          supports_response=SupportsResponse.OPTIONAL)
        self.hass.services.async_register("system_log", "write", log)
        self.inputs.update(retry_count=2)
        self.upload(tempf=("20", "°C"))
        actions = self.config["action"]
        actions[-1]["then"][1]["repeat"]["sequence"][0]["then"][0]["delay"] = 0
        script = Script(self.hass, cv.SCRIPT_SCHEMA(actions), "test", "automation")
        await script.async_run(self.ctx, Context())
        self.assertEqual(calls, [calls[0], calls[0]])
        self.assertEqual(logs, ["PWSWeather upload accepted (200)."])

    async def test_optional_sensors(self):
        self.inputs["weather_condition"] = "SKC"
        common = {"tempf": ("20", "°C"), "humidity": ("50", "%")}
        params = self.upload(dewptf=("10", "°C"), weather=("+SN", None), **common)
        self.assertEqual(params["dewptf"], ["50.0"])
        self.assertEqual(params["weather"], ["+SN"])
        params = self.upload(dewptf=("unknown", "°F"), weather=("unavailable", None), **common)
        self.assertEqual(params["dewptf"], ["48.66"])
        self.assertEqual(params["weather"], ["SKC"])
        self.inputs["calculate_dewpt"] = False
        self.assertNotIn("dewptf", self.upload(**common))
        self.assertEqual(self.upload(dewptf=("45", "°F"))["dewptf"], ["45.0"])
