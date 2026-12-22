# Livia Ukko for Home Assistant

Local Bluetooth integration for the **Livia Ukko LV129B** wireless meat thermometer, which advertises as `BBQB1`. It does not need the Temprobe app or a cloud account.

This is an unofficial project, not affiliated with the manufacturer.

## Requirements

- Home Assistant 2026.10.4 or newer.
- A Bluetooth adapter in range of the dock, or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html). The proxy has to support active connections, so Shelly devices do not work.

The dock only accepts **one connection at a time**. Close the Temprobe app, and disconnect Gadgetbridge, before Home Assistant can connect.

## Installation

1. In HACS, open the menu, select *Custom repositories*, and add the URL of this repository with the type *Integration*.
2. Install *Livia Ukko*, and restart Home Assistant.
3. Take the probe out of the dock and switch the dock on. It is then discovered under *Settings > Devices & services*.

To install it without HACS, copy `custom_components/livia_ukko` to the `custom_components` folder of your configuration.

## Entities

| Entity | Description |
| --- | --- |
| Internal temperature, Ambient temperature | Updated about every 2 seconds, or every 1 to 1.5 minutes without exclusive control |
| Dock battery, Probe battery | |
| Target temperature | 0 to 300 °C. The dock rounds it to whole degrees Fahrenheit |
| Target alarm | Needs *Exclusive control*. Shows the target on the dock, and raises the alarm once the internal temperature reaches it |
| Alarm | Active from the moment the target is reached until the alarm is silenced |
| Silence alarm | Stops the alarm and keeps the target on the dock. The button of the dock does the same while the buzzer sounds. Otherwise, the dock does not report it |
| Alarm repeat | Minutes until a silenced alarm is raised again if the temperature is still at the target, 0 to turn this off |
| Buzzer | Whether the dock sounds its buzzer for the alarm |
| Alarm interrupted | On if the connection was lost for 30 seconds before the target was reached |
| Connected | Whether the temperatures are recent |
| Exclusive control (enables alarm) | Has to be on to use the alarm in Home Assistant. Turn off to let a phone use the dock, too. See [Sharing the dock with a phone](#sharing-the-dock-with-a-phone) |
| Display unit | Unit of the display of the dock |

The settings can be changed while the dock is off. They are sent as soon as it is connected.

A silenced alarm is raised again after the temperature dropped more than 1 °C below the target and reached it again. The repeat is done by Home Assistant, so it needs a connection.

The dock switches itself off some minutes after it lost the connection. Home Assistant connects again when it is switched back on.

## Sharing the dock with a phone

The dock is invisible to other apps during a connection. The *Exclusive control* switch decides who can use it. **The alarm of Home Assistant only works while it is on.**

| | On (default) | Off |
| --- | --- | --- |
| Connection | Kept all the time | A few seconds every 1 to 1.5 minutes, so that an app on the phone can connect in between |
| Temperatures | About every 2 seconds | Every 1 to 1.5 minutes, and not while the phone is connected |
| Target of the dock | Set by Home Assistant if the target alarm is on, and cleared when you turn that off | Never changed by Home Assistant |
| Target alarm in Home Assistant | Available | Not available. Its target, buzzer and repeat can still be changed for the next time |

Turning it off leaves the alarm to the dock, which keeps the target and its buzzer. If the alarm was already silenced, the dock sounds its buzzer when the target is reached again.

Turning it on does not disconnect the phone. Home Assistant takes over once the phone is disconnected. If the target alarm was on before, it is on again with the target of Home Assistant, which replaces one that the phone has set. Otherwise, the target of the dock stays as it is.

The dock keeps its target without a connection and after it was switched off, and sounds its buzzer on its own. To clear an old target, turn the target alarm on and off again with exclusive control. It does not report the target, so Home Assistant cannot show or monitor one that was set by another app. So use the target alarm of only one app at a time. The Temprobe app always sets its own targets when it connects.

In the Home Assistant app for Android, the switch can be added to the quick settings under *Settings > Companion app > Manage tiles*.

## Notification with a silence button

Replace `notify.mobile_app_your_phone` with your phone.

```yaml
- alias: Livia Ukko alarm
  mode: queued
  triggers:
    - trigger: state
      entity_id: binary_sensor.livia_ukko_alarm
      from: "off"
      to: "on"
      id: reached
    - trigger: state
      entity_id: binary_sensor.livia_ukko_alarm
      from: "on"
      to: "off"
      id: silenced
    - trigger: state
      entity_id: binary_sensor.livia_ukko_alarm_interrupted
      from: "off"
      to: "on"
      id: interrupted
    - trigger: event
      event_type: mobile_app_notification_action
      event_data:
        action: LIVIA_UKKO_SILENCE
      id: silence
  actions:
    - choose:
        - conditions: "{{ trigger.id == 'reached' }}"
          sequence:
            - action: notify.mobile_app_your_phone
              data:
                title: Target temperature reached
                message: "{{ states('sensor.livia_ukko_internal_temperature', with_unit=True) }}"
                data:
                  tag: livia_ukko
                  actions:
                    - action: LIVIA_UKKO_SILENCE
                      title: Silence
        - conditions: "{{ trigger.id == 'silenced' }}"
          sequence:
            - action: notify.mobile_app_your_phone
              data:
                message: clear_notification
                data:
                  tag: livia_ukko
        - conditions: "{{ trigger.id == 'interrupted' }}"
          sequence:
            - action: notify.mobile_app_your_phone
              data:
                title: Thermometer disconnected
                message: The alarm does not work until it is connected again.
        - conditions: "{{ trigger.id == 'silence' }}"
          sequence:
            - action: button.press
              target:
                entity_id: button.livia_ukko_silence_alarm
```

## Troubleshooting

- **It is not discovered or does not connect:** check that no other app is connected, and that the dock is on. Download the diagnostics of the device, where *reachability* shows which adapters can see it.
- **Debug log:** enable debug logging of the integration under *Settings > Devices & services*. It then logs every packet. The log can contain the Bluetooth address of the dock.

## Protocol

The protocol was documented by the [livia_ukko_thermometer](https://github.com/pukseli/livia_ukko_thermometer) project from Bluetooth captures and live tests. No code was copied from it.

The command that silences the buzzer and keeps the target (`0x25`) is not from there. It was found by decompiling the Temprobe app, and then confirmed on a dock, which also sends it when its own button is pressed. Which battery level belongs to the dock was confirmed on the device.

Not everything was seen on a real dock yet: temperatures below 0 °C are decoded like the positive ones, but this is untested.

## Development

The tests need Python 3.14.2 or newer, and run against a simulated dock:

```shell
uv venv --python 3.14
uv pip install -r requirements_test.txt
uv run --no-project pytest
```

To test with a real dock and the Bluetooth adapter of a Linux computer, run Home Assistant on http://localhost:8123 with:

```shell
docker compose -f dev/compose.yaml up
```

Its configuration and log are stored in `dev/config`.

## License

[Apache License 2.0](LICENSE), the same as Home Assistant.
