# DAWN-CHORUS, a node for a bird preserve

A node for Salmonberry Creek Preserve, a fictional 160-acre wetland and forest preserve in the Puget Sound lowlands of western Washington. The birds are real. Hikers message the node from the trail to identify what they are hearing ("what sounds like a flute spiralling upward?"), sort out look-alikes, find the best spots, and ask what a live BirdNET listening station is detecting right now. It uses every part of Del-Fi: menus and pages, questions, live readings, the board and gossip.

---

## At a Glance

| Property | Value |
|----------|-------|
| Node name | `DAWN-CHORUS` |
| Hardware | Raspberry Pi 5 + Meshtastic radio, plus a Raspberry Pi running [BirdNET-Pi](https://github.com/Nachtzuster/BirdNET-Pi) with a USB microphone |
| Location | Beaver Pond Blind, Salmonberry Creek Preserve (fictional), western Washington |
| Model | picked by board: Gemma 4 E2B on a Pi 5 8GB |
| Live data | BirdNET-Pi detections via `birdnet_feed.py` |

**Persona:** a warm, enthusiastic naturalist. Leads with the bird's name, then the one field mark or sound that settles it; names the likeliest bird when a description is vague and says what to check next. Never invents sightings.

**Why people love it:** it turns "what's that bird?" into a conversation on the trail with no cell signal. The listening station makes it feel alive ("any owls tonight?"), and mnemonics like "quick, three beers!" and "who cooks for you?" stick.

---

## Files

```
examples/DAWN-CHORUS/
  DAWN-CHORUS.md       this guide
  birdnet_feed.py      BirdNET-Pi detections → Del-Fi sensor facts (run every minute)
  conversations.yaml   visits with expected replies: python main.py --bench conversations.yaml
  knowledge/           the documents below
```

| Knowledge file | Answers questions like |
|---|---|
| `songs-and-calls.md` | "what bird goes fee-bee?", "something hoots who cooks for you" |
| `forest-songbirds.md` | "tell me about the Varied Thrush", "what's the tiny brown bird with its tail up?" |
| `marsh-and-water-birds.md` | "what ducks are on the pond?", "what's grunting in the cattails?" |
| `owls-and-raptors.md` | "what owls live here?", "is that an eagle or a vulture?" |
| `woodpeckers-and-hummingbirds.md` | "big black woodpecker with a red crest", "hummingbird feeder recipe" |
| `look-alikes.md` | "Downy or Hairy woodpecker?", "Cooper's or Sharp-shinned hawk?" |
| `seasons-and-migration.md` | "when do the swallows come back?", "what is the dawn chorus?" |
| `preserve-guide.md` | "where's the best place to see herons?", "can I bring my dog?" |
| `birding-basics.md` | "how do I identify birds by sound?", "how do I use this node?" |
| `found-a-bird.md` | "I found a baby bird on the ground", "a bird hit my window" |
| `birdnet-station.md` | "how accurate is the listening station?" |
| `sighting-log.md` | "what has been seen lately?" (dated, updated weekly) |

Songs are organised by what they sound like, not by species, because that is how people ask. Each section names the sound and one or two birds, so a question about a sound finds exactly that page.

---

## Suggested config.yaml

```yaml
# A node for Salmonberry Creek Preserve, with live BirdNET detections.
node_name: "DAWN-CHORUS"

personality: >
  You are the friendly naturalist of Salmonberry Creek Preserve. You love
  birds. Lead with the bird's name, then the one clue that settles it.

# Visitors share sightings with !post and read them with !board
board_enabled: true

fallback_message: "Not sure about that one. Tell me its size, colours and sound, or send 0 for the menu."

# Questions with these words are answered straight from the listening
# station's readings (birdnet_feed.py), without the language model
fact_query_keywords:
  - right now
  - this morning
  - tonight
  - last night
  - today
  - so far
  - detected
  - arrivals

# Hear other Del-Fi nodes and point people to them
mesh_knowledge:
  gossip:
    enabled: true
```

---

## Live Detections

[BirdNET-Pi](https://github.com/Nachtzuster/BirdNET-Pi) listens through a USB microphone around the clock and identifies birds with BirdNET, logging each detection to an SQLite database. `birdnet_feed.py` (standard library only) summarises that log into five facts in Del-Fi's sensor feed, `cache/sensor_feed.json` next to your config. Del-Fi polls the feed every 30 seconds. Other facts already in the feed, such as a weather sensor's, are kept.

| Fact | What it holds | Example question |
|---|---|---|
| `singing_now` | species detected in the last 15 minutes | "what's singing right now?" |
| `birds_detected_today` | species count since midnight, the most frequent | "what birds were detected today?" |
| `owls_tonight` | owls since 18:00 (last night's, before 18:00) | "any owls tonight?" |
| `dawn_chorus` | songbirds heard 4–9 am | "how was the dawn chorus this morning?" |
| `new_arrivals` | heard in the last 14 days, not in the 4 months before | "any new arrivals?" |

Run it every minute from cron on the BirdNET-Pi (`crontab -e`):

```
* * * * * python3 /home/pi/birdnet_feed.py --out /home/pi/del-fi/cache/sensor_feed.json
```

If BirdNET-Pi runs on a separate Pi, write the feed locally and copy it across, for example `--out /tmp/sensor_feed.json && scp -q /tmp/sensor_feed.json pi@dawn-chorus.local:del-fi/cache/`. The default database path is `~/BirdNET-Pi/scripts/birds.db`; pass `--db` if yours differs. `--now "2026-09-25 07:45"` pretends it is that time, for testing against old data.

**Choosing trigger words:** a question is answered from the station only if it contains one of `fact_query_keywords` *and* shares a word with a fact name. The words above are all about time ("right now", "tonight"), so identification questions ("I heard a bird that goes fee-bee") still go to the documents. Avoid adding words like "bird" or "heard": they would send ID questions to the station.

If the station stops reporting, each fact is marked STALE after 15 minutes (singing now) or an hour (the others), so the node never presents old detections as current.

---

## Example Conversation

Real output from Gemma 4 E2B in Ollama. The detections come from `birdnet_feed.py` run on a test database.

```
You:   what's singing right now?
Node:  DAWN-CHORUS: Singing Now: Pacific Wren 7:44, Song Sparrow 7:43,
       Chestnut-backed Chickadee 7:43, Spotted Towhee 7:42 (birdnet-pi, now)

You:   what bird sounds like quick three beers?
Node:  The Olive-sided Flycatcher sounds like "quick-THREE-BEERS!".
       See: 1 "Quick! Three beers!", 2 Identifying Birds by Sound

You:   which trail is best for owls?
Node:  The Cedar Trail is the quietest and best for owls at dusk.
       See: 1 Cedar Trail, 2 September 6, 2026
You:   how long is it?
Node:  It is 0.8 miles through the Cedar Forest.
You:   can I bring my dog?
Node:  No, dogs are not allowed on the Cedar Trail.
       See: 1 Dogs, 2 Cedar Trail
You:   ok where can we go then?
Node:  You can bring your dog on a leash on the Creek Loop and Meadow Path.

You:   !post Pileated Woodpecker at Cedar Trail footbridge 2, 8:15am
You:   !board
Node:  [!7c3e just now]: Pileated Woodpecker at Cedar Trail footbridge 2,
       8:15am
```

`conversations.yaml` holds 28 messages like these with what each reply should say. Gemma 4 E2B gets 26 or 27 of them right, Qwen3.5 2B 24 and Gemma 3 1B 21.

---

## Hardware and Placement

- **Microphone:** an omnidirectional USB microphone in a rain shield, about 10 ft up under the eaves of the Beaver Pond Blind, away from dripping water and the wind. It hears the pond, the marsh and the forest edge; the documents say so, so users know what it cannot hear.
- **Computers:** BirdNET-Pi is happiest on its own Raspberry Pi (a Pi 4 is enough), with Del-Fi on a Raspberry Pi 5 8GB, in one weatherproof box linked by a short Ethernet cable. Running both on one Pi 5 may work; measure it before relying on it, with `python main.py --bench conversations.yaml`.
- **Radio:** any Meshtastic radio with an outdoor antenna on the blind's roof. A 160-acre preserve is well within one node's range.
- **Power:** two Pis and a radio draw very roughly 10–15 W around the clock. Solar through a Northwest winter needs a large panel and battery, so measure your draw with a USB power meter before sizing it, or use mains power if the site has it.

---

## Keeping It Fresh

- **Weekly:** copy notable `!board` posts and station highlights into `sighting-log.md`, newest first, each with a date. The node picks up the change within half a minute.
- **Seasonally:** check `seasons-and-migration.md` against your own arrival dates; eBird's bar charts for your county are the best source.

---

## Adapting It to Your Area

Keep the structure and swap the birds: a sounds-first songs file, species accounts by habitat, look-alikes, a month-by-month calendar, a site guide and a dated log. BirdNET-Pi's species list for your location and eBird's county bar charts tell you which birds to cover. Write sections the way people ask ("sounds like a flute", "can I bring my dog?").
