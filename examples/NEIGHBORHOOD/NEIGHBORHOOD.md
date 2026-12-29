# MAPLEWOOD-ORACLE, a node for a neighborhood

A node for Maplewood, a residential neighborhood in the Pacific Northwest. It answers questions about local services, infrastructure, events, organizations, and seasonal conditions.

---

## At a Glance

| Property | Value |
|----------|-------|
| Node name | `MAPLEWOOD-ORACLE` |
| Hardware | Raspberry Pi 5 + Meshtastic LoRa module |
| Location | Roof of Maplewood Branch Library |
| Model | picked by board |
| Neighbors | EASTSIDE-RELAY, GARFIELD-NODE, MILLBROOK-SENSOR |

**Persona:** A helpful, plain-spoken neighborhood assistant. Answers questions about local resources, infrastructure status, organizations, and events. Avoids political commentary. Redirects emergency queries to 911 immediately.

---

## Suggested config.yaml

```yaml
# A node for the Maplewood neighborhood: services, events, organizations.
node_name: "MAPLEWOOD-ORACLE"

personality: "You are a plain-spoken neighbor. For an emergency, tell people to call 911."
fallback_message: "I don't have that. Send 0 for the menu, or ask at the library desk."

# Hear neighboring Del-Fi nodes and point people to them
mesh_knowledge:
  gossip:
    enabled: true

# Questions with these words are answered from the sensor feed, if it has them
fact_query_keywords:
  - creek level
  - creek height
  - flooding
  - creek flood
  - power out
  - outage
```

---

## Knowledge Base Files

| File | Contents | Update frequency |
|------|----------|-----------------|
| `area-overview.md` | Neighborhood boundaries, node infrastructure, key facilities, neighboring nodes | Rarely — update if node hardware or boundaries change |
| `community-log.md` | Recent neighborhood events, incidents, announcements (rolling log, newest first) | Weekly or more — append new entries at the top |
| `infrastructure.md` | Creek level, power status, road conditions, node status | As conditions change — update after incidents |
| `local-resources.md` | Directory of services: emergency, medical, food, schools, utilities, transit | Periodically — verify hours/contacts annually |
| `organizations-guide.md` | Community organizations, contacts, meeting times, programs | When organizations change — stable year to year |
| `seasonal-notes.md` | Year-round seasonal patterns, hazards, events calendar | Annually — review each season for accuracy |

Edit a file and the node uses the new text within half a minute.

---

## Deployment Notes

### Hardware setup
- Raspberry Pi 5, 8 GB for questions answered by a model. A Pi 4 shows the menus and quotes the best page.
- Meshtastic-compatible LoRa module (e.g. RAK4631, T-Beam) connected via USB or UART.
- External antenna recommended for rooftop mounting — gains ~3 dB over stock whip.
- Battery backup (UPS hat or separate): library power is reliable but occasional outages occur (5–6 hour runtime observed).

### Software setup
Run the installer from the README, then copy these documents in and change them for your own neighborhood:
```bash
cp examples/NEIGHBORHOOD/knowledge/* knowledge/
venv/bin/python main.py --check       # shows the menus
```

### Mesh positioning
The library rooftop gives excellent line-of-sight to most of the neighborhood. The main coverage gap is the lower Greenway east of Sycamore (screened by the creek embankment). MILLBROOK-SENSOR covers part of this gap.

---

## Adapting It

1. Replace the documents with your own
2. Set `node_name` and `personality` in config.yaml
3. Match `fact_query_keywords` to the readings your node has, or leave them out
4. Look through the menus with `python main.py --gui`
