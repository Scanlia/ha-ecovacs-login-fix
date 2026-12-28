# Ecovacs: temporary login fix for Home Assistant 2026.12.3

The Ecovacs integration from Home Assistant Core 2026.12.3 plus the `login2` sign-in proposed in
[home-assistant/core#199055](https://github.com/home-assistant/core/pull/199055). It works around
[home-assistant/core#194725](https://github.com/home-assistant/core/issues/194725) ("Unexpected error", code 0003).

Unofficial and temporary: remove it and restart once the fix ships in Home Assistant. Do not use it on other versions.
Apache-2.0, as Home Assistant Core. Changes: `deebot_patch/` added; `config_flow.py`, `controller.py` and `manifest.json` edited.
