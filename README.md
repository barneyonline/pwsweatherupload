# PWS Weather Upload Blueprint
Send observations from Home Assistant to a PWSWeather station.

Requires Home Assistant 2024.6.0 or later for [input sections](https://www.home-assistant.io/docs/blueprint/schema/).
Reimport the blueprint at the same path and reload automations to update.
Existing input IDs, defaults and the REST command URL contract are preserved.
For older installations, keep the [previous ungrouped blueprint](https://github.com/barneyonline/pwsweatherupload/blob/b3c39a3/pws_weather_upload.yaml).

## Setup
1. Add the following lines to your Home Assistant `configuration.yaml`. This
   defines a `rest_command` named `pws_upload` that the blueprint uses to send
   data to PWSWeather without spawning an external process. Your Station ID and
   API key will be passed as part of the request URL:
```
rest_command:
  pws_upload:
    url: "{{ url }}"
    method: POST
```

2. Restart Home Assistant.
3. Create an account and then a Station in [PWS Weather](https://www.pwsweather.com).

4. Import the Blueprint:

  <a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fbarneyonline%2Fpwsweatherupload%2Fblob%2Fmain%2Fpws_weather_upload.yaml" target="_blank" rel="noreferrer noopener"><img src="https://my.home-assistant.io/badges/blueprint_import.svg" alt="Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled." /></a>

5. Enter your Station ID and API Key, then any weather values to share.
6. Choose a trigger entity, a periodic interval, or both.
7. Optionally set a **Minimum Upload Interval** if you want to throttle how
   often data is sent to PWSWeather.
8. Choose any extra sensors you wish to include such as **Monthly** or
   **Yearly Rainfall** and set a **Weather Condition** string if desired.
9. Override the **Software Type** if you want a custom value.
10. Save Automation.

## Choosing sensors

Select at least one measurement. A bad reading is omitted independently and
an observation with no readings is skipped. Zero is valid for calm wind, dry
rain gauges, humidity and UV. Sensors with no unit are assumed to use the
PWSWeather units below. Check the unit shown in Developer Tools before use.

| Measurement | Accepted units or format | Sent as |
| --- | --- | --- |
| Temperature and dew point | °C, °F, K | °F |
| Pressure | hPa, Pa, kPa, bar, mbar, mmHg, inHg | inHg |
| Wind speed and gust | km/h, m/s, kn, ft/s, mph | mph |
| Wind direction | Numeric degrees from 0 to 360 | degrees |
| Humidity | 0–100% | % |
| Hourly, daily, monthly and yearly rain | mm, cm, in (totals, not rates) | in |
| Solar radiation | W/m², W/m2, kW/m² | W/m² |
| UV | Numeric index | index |

A dedicated dew point sensor takes precedence. **Calculate Dew Point** uses
temperature and positive humidity when that sensor is absent or invalid.
The optional condition sensor expects uppercase METAR codes such as `-RA`,
`+SN` or `SKC`. Use a template sensor to translate ordinary forecast labels.
The fixed weather condition is used when no usable code is available.
Add these sensors to **Trigger Entities** if their changes should send uploads.

## Credentials and upload results

Existing automations keep using the URL setup above. The masked API key field
only hides the display. The key still appears in saved automation configuration
and request URLs. This blueprint disables stored automation traces by default.
Protect backups and redact diagnostic logs before sharing them. Home Assistant's
REST command integration can log URLs and payloads during errors or debugging,
even with blueprint logging disabled.

To keep credentials outside the automation, define a separate command in
`configuration.yaml` under your existing `rest_command` section.

```yaml
rest_command:
  pws_station:
    url: !secret pws_station_url
    method: POST
```

In `secrets.yaml`, replace the placeholders with URL-encoded credentials.
Keep the observations expression intact.

```yaml
pws_station_url: "https://pwsupdate.pwsweather.com/api/v1/submitwx?ID=STATION&PASSWORD=KEY&{{ observations }}"
```

Restart Home Assistant, select `rest_command.pws_station`, enable **Supply
credentials in the REST command** and clear both credential fields. The
blueprint now passes only observation data. Use a separate command per station.

To keep credentials out of the URL as well, the repository's Python sample
uses a form POST. Confirm support with your station before relying on this
alternative. Replace the command above with the following configuration.

```yaml
rest_command:
  pws_station:
    url: "https://pwsupdate.pwsweather.com/api/v1/submitwx"
    method: POST
    content_type: application/x-www-form-urlencoded
    payload: !secret pws_station_form
```

Use this entry in `secrets.yaml` with URL-encoded credentials.

```yaml
pws_station_form: "ID=STATION&PASSWORD=KEY&{{ observations }}"
```

Blueprint logging reports the HTTP status and outcome without the response body
or credentials. A successful HTTP status with an unfamiliar response is marked
`unconfirmed`. Check the station dashboard for receipt.

The file `PWSweather-API_string_2020.txt` lists all parameters supported by the
PWSWeather API. Use it as a reference when deciding which sensors to include.

`PWS_Upload_sample.py` can be run from the command line to test API requests
without Home Assistant. Replace the placeholder Station ID and API key in the
script before running.

## Upload timing

- **Trigger Entities** still sends on changes. For scheduled-only uploads, leave
  this list empty and set **Periodic upload interval**. A value of 5 sends on
  five-minute UTC boundaries. Zero disables periodic uploads.
- **Minimum Upload Interval** limits new observations from either trigger.
  When a watched entity changes during cooldown, a minute check sends the
  latest readings once eligible. This can take up to another minute. The
  default clock is the last automation attempt, including a failed attempt.
- To base the cooldown on HTTP success instead, create a dedicated Home
  Assistant date and time helper with both date and time enabled, and select
  **Last successful upload**. Accepted and unconfirmed 2xx responses update it.
  Explicit rejections do not. Leave it blank to retain attempt-based limits.
- **Additional attempts** defaults to zero. Up to three retries reuse the same
  observation and timestamp after 5, 10 and 20 seconds for missing responses,
  HTTP 408 or 5xx. A timeout can mean the server already received the upload.
  A 401, 403, 429 or application rejection in a 2xx response ends that run.
  Only one run executes at a time. Restarting Home Assistant cancels retries.

## Credits
* [David Defreest House](https://github.com/OurColonial) for sharing PWS Weather API spec in the [WeatherLink-to-PWSweather](https://github.com/OurColonial/WeatherLink-to-PWSweather) script
* [Dirk van Donkelaar](https://community.home-assistant.io/u/dvandonkelaar/summary) for providing baseline blueprint structure as part of the [WUnderground data uploader blueprint](https://community.home-assistant.io/t/wunderground-data-uploader/330332)
