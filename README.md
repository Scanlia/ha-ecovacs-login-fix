# Ecovacs: temporary login fix for Home Assistant 2026.12.3

The Ecovacs integration from Home Assistant Core 2026.12.3 plus the `login2` sign-in proposed in
[home-assistant/core#199055](https://github.com/home-assistant/core/pull/199055). It works around
[home-assistant/core#194725](https://github.com/home-assistant/core/issues/194725) ("Unexpected error", code 0003).

Unofficial and temporary: remove it and restart once the fix ships in Home Assistant. Do not use it on other versions.
Apache-2.0, as Home Assistant Core. Changes: `deebot_patch/` added; `config_flow.py`, `controller.py` and `manifest.json` edited. Since 2026.12.3.2 also the additions below.

## Additions (2026.12.3.2)

- **Position** (`sensor.*_position`): `at_dock` or `away`. Attributes `x`, `y`, `heading`, `dock_x`, `dock_y`, `dock_heading` on the robot's own map: millimetres, and degrees counter-clockwise. Written at most every
  2 seconds and only while the robot moves, from messages it sends anyway. The attributes are not recorded, but the recorder still adds a small row per write; `recorder: exclude: entities:` avoids that too.
- **Dock unreachable** (`binary_sensor.*_dock_unreachable`): on when the robot has been returning for 3 minutes without getting 1 metre closer to its dock. Off once it gets closer, docks or cleans.
- **Idle** for robots that report a work state: standing still for a minute away from the dock, the robot is asked for its work and charge state (both read-only). When it is idle and not charging, the vacuum is `idle`
  instead of `unknown` or its last activity.

Tests: `python tests/run.py` and `python tests/check_login2.py`, with Home Assistant 2026.12.3 installed.
