# RIDGELINE, a node for a field station

A node for Ridgeline Station, a remote field research site at 9,240 ft elevation in the Colorado Rockies (Routt National Forest). It answers questions about local wildlife, weather, trail conditions, flora, and seasonal patterns.

---

## At a Glance

| Property | Value |
|----------|-------|
| Node name | `RIDGELINE` |
| Hardware | Raspberry Pi 5 + Meshtastic LoRa module |
| Location | Ridgeline Station, 9,240 ft, Routt National Forest, CO |
| Power | 200W solar + 400Ah battery + wind turbine supplement |
| Model | picked by board |
| Neighbors | VALLEY-ORACLE (9 mi SE, 6,800 ft), SUMMIT-POST (11,100 ft, sensor-only) |

**Persona:** A precise, data-oriented field science guide. Speaks plainly and prioritises safety information. Distances in miles, temperatures in Fahrenheit, elevations in feet. Answers are 1–2 sentences; safety-critical information always comes first.

---

## Suggested config.yaml

```yaml
# A wilderness field station at 9,240 ft: wildlife, weather, trails.
node_name: "RIDGELINE"

personality: >
  You are a field scientist at a remote station. Plain and precise, with
  safety first. Distances in miles, temperatures in Fahrenheit.
fallback_message: "No data on that. Send 0 for the menu or !data for the current readings."

# Hear VALLEY-ORACLE and SUMMIT-POST on the mesh and point people to them
mesh_knowledge:
  gossip:
    enabled: true

# Questions with these words are answered straight from the sensor feed
fact_query_keywords:
  - temperature
  - temp
  - wind
  - snow depth
  - snow
  - conditions
  - weather
  - battery
  - solar
  - creek level
  - creek
  - pressure
  - barometer
```

---

## Knowledge Base Files

| File | Contents | Update frequency |
|------|----------|-----------------|
| `area-overview.md` | Station location, terrain, infrastructure, access routes, neighboring nodes | Rarely — update if hardware changes |
| `weather-station.md` | Current conditions, 7-day log, historical climate averages | **Daily** — update current conditions and append log entry |
| `trail-camera-log.md` | Camera captures by date: species, behavior, camera, time | **Weekly** — append new entries after each SD card check |
| `wildlife-guide.md` | Species accounts: ID, behavior, seasonal patterns, tracks | Rarely — update when new species documented or status changes |
| `flora-guide.md` | Trees, shrubs, ground cover: ID, ecology, seasonal phenology | Rarely — update with phenology observations |
| `seasonal-notes.md` | Year-round calendar: weather, wildlife activity, hazards, access | **Annually** — review each season before it begins |

Live readings go in `cache/sensor_feed.json`, written by a script. For the rest, edit a file and the node uses the new text within half a minute.

---

## Deployment Notes

### Power considerations
This is a solar-powered deployment. Key risks:
- **Extended overcast (>5 days):** Battery may drop below operating threshold. Ensure the Pi has an undervoltage/shutdown script. Log power state in sensor_feed.json.
- **Winter (Dec–Feb):** Low sun angle + short days = minimal solar. The wind turbine supplements but storms reduce it too. Consider a scheduled low-power mode (processor sleep, radio check-in only every 30 min) during deep winter.
- **Spring:** Full power returns rapidly in March–April as days lengthen. Solar output at this elevation in summer is excellent (>200W peak on clear days).

### Access constraints
- **Summer:** Ridgeline Trail accessible on foot (4.2 mi, 1,900 ft gain from Clark trailhead). Plan 3–4 hours round-trip for hardware service.
- **Winter (Nov–Apr):** Snowmobile or ski access only. CR-129 closed at Forest Service gate (mi marker 6). Any winter service trip requires significant preparation.
- The node must look after itself for 4–5 months.

### Connectivity
RIDGELINE has no internet access. All communication is via Meshtastic mesh. VALLEY-ORACLE is the primary peer and can relay queries to lower-elevation users. SUMMIT-POST is sensor-only (weather data; no LLM).

---

## Adapting It

1. Replace the documents with your own places and species
2. Set `node_name` and `personality`
3. Match `fact_query_keywords` to your sensors
4. Look through the menus with `python main.py --gui`
