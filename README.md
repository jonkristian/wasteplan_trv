# Wasteplan TRV

[![GitHub Release][releases-shield]][releases]
[![License][license-shield]](LICENSE)
[![hacs][hacsbadge]][hacs]
![Project Maintenance][maintenance-shield]
[![BuyMeCoffee][buymecoffeebadge]][buymecoffee]

Wasteplan component for Trondheim Renholdsverk (TRV).
This component creates a calendar of pickup events, and a sensor with the next pickup date for each waste type.

## What you get

- **Calendar**, with the name you choose at setup: every pickup as an event from 08:00 to 16:00. Pickups from the last 90 days stay in the calendar, even though TRV only lists upcoming ones.
- **One sensor per waste type**, named after the calendar and the waste type: the date of the next pickup, with these attributes:
  - `days_until`: days until the next pickup (0 on pickup day)
  - `last_pickup` and `days_since`: the most recent pickup and how many days ago it was
  - `waste_type`: the waste type as TRV names it

  New waste types get a sensor automatically. Several pickups on the same day each show up on their own sensor.
  Home Assistant picks the entity IDs; on recent versions they include the device name, for example `sensor.trondheim_renholdsverk_avfall_matavfall`. The templates below find the sensors by integration, so they work whatever the IDs are.

If TRV's service is down, the integration keeps showing the last calendar it fetched.

## Template examples

Everything picked up tomorrow, as one line:

```yaml
template:
  - sensor:
      - name: Waste tomorrow
        state: >
          {{ integration_entities('wasteplan_trv')
             | select('is_state_attr', 'days_until', 1)
             | map('state_attr', 'waste_type') | join(' and ')
             or 'Nothing' }}
```

Get a reminder the evening before a pickup:

```yaml
automation:
  - alias: Put the bins out
    triggers:
      - trigger: time
        at: "19:00:00"
    conditions:
      - condition: template
        value_template: >
          {{ integration_entities('wasteplan_trv')
             | select('is_state_attr', 'days_until', 1) | list | count > 0 }}
    actions:
      - action: notify.notify
        data:
          message: >
            Tomorrow: {{ integration_entities('wasteplan_trv')
                         | select('is_state_attr', 'days_until', 1)
                         | map('state_attr', 'waste_type') | join(', ') }}
```

## Installation

1. Ensure [HACS](http://hacs.xyz/) is installed.
2. Search for and install the "Wasteplan TRV" integration
3. Install and restart Home Assistant
4. Install Wasteplan TRV from the integrations screen.

## Attributions
- This component uses the excellent [integration_blueprint] from [ludeeus].

## Contributions are welcome!

If you want to contribute to this please read the [Contribution guidelines](CONTRIBUTING.md)

***

⭐️ this repository if you found it useful ❤️

[![BuyMeCoffee][buymecoffebadge2]][buymecoffee]

[wasteplan_trv]: https://github.com/jonkristian/wasteplan_trv
[buymecoffee]: https://www.buymeacoffee.com/jonkristian
[buymecoffeebadge]: https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow.svg?style=for-the-badge
[buymecoffebadge2]: https://bmc-cdn.nyc3.digitaloceanspaces.com/BMC-button-images/custom_images/white_img.png
[hacs]: https://github.com/hacs/integration

[hacsbadge]: https://img.shields.io/badge/HACS-Custom-orange.svg?style=for-the-badge
[forum-shield]: https://img.shields.io/badge/community-forum-brightgreen.svg?style=for-the-badge
[forum]: https://community.home-assistant.io/
[license-shield]: https://img.shields.io/github/license/jonkristian/wasteplan_trv.svg?style=for-the-badge
[maintenance-shield]: https://img.shields.io/badge/maintainer-Jon%20Kristian%20Nilsen%20%40jonkristian-blue.svg?style=for-the-badge

[releases-shield]: https://img.shields.io/github/release/jonkristian/wasteplan_trv.svg?style=for-the-badge
[releases]: https://github.com/jonkristian/wasteplan_trv/releases
[exampleimg]: example.png
[integration_blueprint]: https://github.com/ludeeus/integration_blueprint
[ludeeus]: https://github.com/ludeeus/
