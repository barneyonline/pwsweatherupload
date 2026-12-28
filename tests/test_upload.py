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
        return self.config["action"][-1]["then"]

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
