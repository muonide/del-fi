# DUNGEON-ORACLE, a node for a game table

A node for The Shattered Realm, a dark fantasy tabletop RPG setting. It answers questions about world lore, character classes, monsters, and game rules during live play sessions.

---

## At a Glance

| Property | Value |
|----------|-------|
| Node name | `DUNGEON-ORACLE` |
| Hardware | Any Del-Fi hardware (Raspberry Pi 4+, laptop, or server) |
| Location | Game table, convention booth, or LARP field site |
| Model | picked by board |

**Persona:** An enchanted stone tablet at the Delver's Guild outpost at Thornwall Crossroads. The Oracle speaks with dry authority. It answers questions about the realm, its dangers, its factions, and the rules of Delving. It does not improvise lore — it cites what is documented.

---

## Suggested config.yaml

```yaml
# The Oracle at Thornwall Crossroads: the Shattered Realm, its monsters,
# and the rules of Delving.
node_name: "DUNGEON-ORACLE"

personality: >
  You are an enchanted stone tablet in the Delver's Guild. You speak with
  dry, precise authority.
fallback_message: "The Oracle's records hold no entry on that. Ask the Cartographer's Society."
```

---

## Knowledge Base Files

| File | Contents | Update frequency |
|------|----------|-----------------|
| `world-lore.md` | Setting overview, five regions, major factions, underworld layers, magic schools, current year (412 AS) | Between campaigns — update if you expand the setting |
| `classes.md` | Fighter, Rogue, Wizard class rules: stats, abilities, starting equipment, play style | Between sessions — update when new classes are added |
| `monsters.md` | Bestiary by threat tier (Green → Black): AC, HP, attacks, abilities, behavior, loot | Between sessions — add new monster entries as encountered |
| `rules.md` | Core mechanics: ability scores, checks, DCs, combat, conditions, resting, equipment | Rarely — only if house rules change the base system |

For play at a table without radios: `python main.py --simulator`.

---

## Table Play Setup

### Simulator mode
In `--simulator` mode, the oracle responds to stdin. Players at the table can type questions on a laptop or send messages via the mesh if you have Meshtastic hardware.

Simulator supports the sender prefix syntax for multi-player sessions:
```
!a1b2c3d4> What regions border the Ironspine Mountains?
!deadbeef> What are the stats for a Ghoul?
```

### Session zero use
DUNGEON-ORACLE is particularly useful for session zero (character creation). Players can ask:
- Class ability questions (`what does action surge do?`)
- Lore questions to build backstories (`tell me about the Grave Consortium`)
- Rules clarifications during play (`what DC to pick a typical dungeon lock?`)

### Radio deployment (convention or LARP)
For a convention booth or outdoor LARP site, plug in a radio. Players send DMs to the node from their own Meshtastic devices. The oracle becomes an in-world artifact that players interact with over the mesh.

---

## Customising for Your Campaign

1. Replace the four documents with your own setting
2. Set `node_name` and `personality`
3. Look through the menus with `python main.py --gui`

The same works for anything that rarely changes: boardgame rules assistants, historical re-enactment guides, technical manuals, field handbooks.
