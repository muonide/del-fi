# Writing Documents That Work Well

People read your documents a few lines at a time, on a small screen, over a slow radio. This guide is about writing for that. How loading works is in the [README](../README.md#load-your-documents).

- [How a document becomes menus](#how-a-document-becomes-menus)
- [Tips](#tips)
- [Checking it](#checking-it)
- [What to load](#what-to-load)
- [Templates](#templates)

---

## How a Document Becomes Menus

```markdown
# Trails                          the name in the menu above

## Cedar Trail                    line 1
0.8 miles through the forest.     its page

## Parking                        line 2: a menu, because it has headings below it
### North lot
Six spaces, no fee.
### South lot
Twenty spaces, $5.
```

- **A heading is a menu line.** Lines are cut at about 28 letters, so put the important word first: "Water: finding and treating it" shows as "Water".
- **Text above the first heading** becomes a page called "About".
- **A page over 200 bytes** is sent in parts, each asked for with `M`. Up to about 600 bytes reads well. A page of thousands is cut into several.
- **Numbers in front of file names** set the order and are not shown: `1-start-here.md`, `2-trails.md`.
- **Names starting with `.` or `_`** are skipped, which is handy for drafts.
- **Tables** become lines, like "Cedar Trail: Miles 0.8; Dogs no". Two or three columns work well.

---

## Tips

**One subject per page.** Someone who asks about dogs gets the page about dogs. If the dog rule is the last line of a page about parking, it's harder to find.

**Make each page make sense by itself.** People jump straight into it, and so does the model. Write "The Cedar Trail is 0.8 miles", not "It is 0.8 miles".

**Put the answer first,** and the background after it. Many people read only the first message.

**Be specific.** The model can only repeat what's there.

| Weak | Strong |
|---|---|
| "Trail may flood" | "The lower Greenway floods when the creek is over 4.5 ft, two or three times a year, mostly January to March." |
| "Contact the city for outages" | "Report outages: (555) 329-8800, day or night." |

**Use the words people use,** also in headings. "Sounds like a flute" finds more than "Upward-spiralling song". Search by meaning helps, but not on every board.

**Date anything that changes.** "As of April 22: lower trail closed, expected to open April 25." Keep logs in their own file, newest first.

**Say what isn't so.** "No dogs on the Cedar Trail" and "There is no water at the trailhead" answer questions that silence can't.

**Don't load secrets.** Anyone on the mesh can read everything in the folder.

---

## Checking It

1. `python main.py --check` lists the menus and any file that couldn't be read.
2. `python main.py --gui` shows every page as visitors get it. Look for "needs a name" and for pages of many messages.
3. In **Try it**, ask the ten questions you expect most, in the words a stranger would use. When an answer is wrong, first look at the page it came from: a clearer page usually fixes it.
4. Ask something that isn't there. The node should say so.
5. Write the good ones down as a script, and run them again after changes:

```yaml
- visit: Someone with a dog
  messages:
    - say: cedar trail
    - say: can I bring my dog?
      expect: \bno\b|not allowed       # a regular expression
      avoid: \byes\b
```

```bash
python main.py --bench visits.yaml
```

---

## What to Load

### The Observatory

**Examples:** RIDGELINE wilderness station; DAWN-CHORUS birding oracle with live BirdNET detections

A deployed sensor array collects continuous data (cameras, weather, soil moisture) plus manual field observations. The node answers questions about what's happening, what to expect, and what's been recorded.

**Files:**
- `area-overview.md` — location, terrain, infrastructure, access routes
- `wildlife-guide.md` — species reference, identification, behavior, ecology
- `flora-guide.md` — plant reference, phenology, identification
- `trail-camera-log.md` — date-stamped observation events
- `weather-station.md` — current conditions, thresholds, historical norms
- `seasonal-notes.md` — what to expect by month or season

**Update cadence:** Guides — annually. Logs and station data — as events occur.

**Key challenge:** Keep reference guides (timeless) and logs (time-sensitive) in separate files. A query about "elk behavior" should retrieve the wildlife guide, not last week's camera log.

---

### The Community Hub

**Example:** NEIGHBORHOOD mesh node

A shared reference for a residential or commercial area. The node answers "who do I call," "what's open," "what's the status of X," and "what's happening in the neighborhood."

**Files:**
- `area-overview.md` — geography, node location, neighboring nodes
- `local-resources.md` — businesses, services, addresses, hours, phone numbers
- `organizations-guide.md` — community groups, governance, contacts
- `infrastructure.md` — roads, utilities, flood status, outage history
- `community-log.md` — recent events, volunteer activity, announcements
- `seasonal-notes.md` — city services calendar, local event patterns

**Update cadence:** Resources and orgs — quarterly. Infrastructure and activity log — continuously.

**Key challenge:** Contact information goes stale quickly. Build a "last verified" date into every entry that has a phone number, address, or hours.

---

### The Emergency Node

A node for disaster response, search and rescue, or field medical operations. Answers need to be immediate and unambiguous.

**Files:**
- `procedures.md` — triage protocols, evacuation steps, search patterns
- `shelter-locations.md` — addresses, capacity, access, opening criteria
- `contacts.md` — ICS roles, radio channels, agency numbers
- `medical-reference.md` — field treatments, dosing, contraindications
- `map-reference.md` — grid coordinates, landmarks, known hazards
- `phrase-book.md` — language translations for common emergency phrases

**Update cadence:** Procedures — after every exercise or incident. Contacts — before each deployment.

**Key challenge:** Answers must be crisp and actionable. Avoid hedging language. Every entry should end with a clear action ("go to," "call," "do not"). The short message is a feature here — it forces concision.

---

### The Event Node

A temporary node for a festival, market, maker faire, conference, or similar event. Active for days or weeks.

**Files:**
- `schedule.md` — stage/venue times, set durations, day-by-day breakdown
- `map.md` — vendor locations, stages, entrances, services (first aid, water, toilets)
- `exhibitors.md` — names, descriptions, locations, what they're showing or selling
- `faq.md` — parking, tickets, pets, re-entry, rules, lost and found
- `logistics.md` — volunteer shifts, setup/teardown, load-in access

**Update cadence:** Before the event (build it out). During the event (update cancellations, changes, emergencies in real time).

**Key challenge:** The exhibitor list is often the most-queried file. Give each exhibitor their own section with a clear heading. Include their booth number/location in the heading or first line so people can find it.

---

### The Trade Node

A node for a farm, workshop, makerspace, or small business. Answers questions about procedures, equipment, materials, and schedules.

**Files:**
- `equipment.md` — tools and machines, operating procedures, maintenance, safety
- `materials.md` — supplies, vendors, substitutions, specifications
- `procedures.md` — how to do recurring tasks (planting, brewing, wiring, etc.)
- `calendar.md` — seasonal or recurring task schedule
- `troubleshooting.md` — common problems and fixes
- `contacts.md` — suppliers, service providers, emergency contacts

**Update cadence:** Equipment and procedures — when things change. Calendar — annually.

**Key challenge:** Procedures need to be numbered and action-oriented. "Mix fertilizer at 2 tbsp per gallon of water" beats "fertilizer should be diluted appropriately."

---

### The Lore Node

A mystery, art installation, museum, or community memory project. Answers are narrative rather than factual.

**Files:**
- `history.md` — chronological narrative, key events and dates
- `people.md` — individuals, roles, stories, quotes
- `places.md` — locations, descriptions, what happened there
- `artifacts.md` — objects, their origins, provenance, significance
- `oral-histories.md` — transcribed or paraphrased first-person accounts

**Update cadence:** Rarely. This knowledge is stable; the point is depth, not currency.

**Key challenge:** Give each person, place or story its own heading, so it becomes a page people can open.

---

## Templates

Copy one, fill in the brackets, and delete the comments.

---

### Template 1: Area Overview

```markdown
# Area Overview

<!-- 1-2 sentences: what is this place, where is it, what is the node's purpose -->
[Node Name] is located at [location description]. This oracle serves [community/purpose].

---

## Location & Terrain

<!-- Specific geography: elevation, boundaries, notable landmarks, coordinates if relevant -->
[Terrain description with measurements and named features]

---

## Node Infrastructure

**Hardware:** [Radio model, compute hardware]
**Power:** [Battery/solar/grid, runtime estimate]
**Coverage:** [Approximate radio range, known dead spots]

---

## Access

### Primary Access
[Route description with distance, surface, seasonal conditions]

### Alternative Access
[Backup route or conditions when primary is unavailable]

**Seasonal closures:** [Dates/conditions when access is restricted]

---

## Neighboring Nodes

<!-- Other Del-Fi nodes within range. Include their node IDs if peering is configured -->
- **[NODE-NAME]** ([node_id if peered]): [Topics they cover, distance, signal quality]

---

## General Notes

[Practical tips: best times to query, known hazards, local context that helps interpret answers.]
```

---

### Template 2: Field Guide (Species / Entities)

```markdown
# [Topic] Guide

<!-- What this document covers: scope, geographic area, methodology, last updated -->
[Topic] documented at [location]. Data current through [Month Year].

---

## [Category 1]

### [Entity Name] ([alternate name or Latin name if relevant])

**Status:** [Presence / frequency / operational status]

[2-4 sentences: key facts about this entity. Include specific numbers, dates,
behaviors, locations, measurements. Be as concrete as possible.]

- **[Fact category]:** [Specific value with units]
- **[Fact category]:** [Specific value]

---

### [Next Entity]

...

---

## [Category 2]

...
```

---

### Template 3: Activity / Event Log

```markdown
# [Log Name]

<!-- What is being logged, who logs it, how often updated. -->
[Activity/event] log for [location]. Updated [frequency]. Covers [date range].

---

## [Most Recent Date]

**[Time, if relevant] · [Location]**
[Description. Include counts, measurements, named individuals, specific outcomes. 2-3 sentences.]

**[Time] · [Location]**
[Description]

---

## [Previous Date]

...

---

## Summary

<!-- Running totals -->
Total events this month: [N]. Notable: [key highlights]. As of [date].
```

---

### Template 4: Resource Directory

```markdown
# [Resource Category] Directory

<!-- What types of resources are listed, geographic scope, last comprehensive review -->
Local [category] resources within [distance] of [node location]. Last reviewed: [Month Year].

---

## [Category: e.g., Emergency & Safety]

### [Resource Name]

**Address:** [Street address] ([distance and direction from node])
**Phone:** [Number]
**Hours:** [Hours or "24/7"]
**Services:** [What they provide — be specific, include what they do NOT provide]
**Notes:** [Access, parking, language services, any caveats]
**Last verified:** [Month Year]

---

### [Next Resource]

...
```

---

### Template 5: Infrastructure & Status

```markdown
# [Infrastructure Topic]

<!-- What infrastructure, what monitoring source, what "normal" looks like -->
[Description] serving [area]. Monitored by [source/party]. As of [date].

---

## Current Status

*As of [date/time]:* [Normal / Elevated / Alert]
[1-2 sentences on what users need to know right now.]

---

## Thresholds & What They Mean

| Level | Condition | What it means |
|---|---|---|
| Normal | [Measurement range] | [User-facing meaning] |
| Elevated | [Measurement range] | [What users should know or do] |
| Alert | [Measurement range] | [Clear action users should take] |

---

## Recent History

| Date | Reading | Status | Notes |
|---|---|---|---|
| [Date] | [Value] | [Status] | [Brief note] |

---

## Reporting & Contacts

**Report issues:** [Phone or URL]
**Emergency:** [Number]
**Responsible party:** [Name/org]
```

---

### Template 6: Seasonal Notes

```markdown
# Seasonal Notes

<!-- What location, climate zone, what the document covers, last reviewed -->
Seasonal patterns at [location]. Covers [topics]. Last reviewed [Month Year].

---

## Quick Reference

| Event | Typical Timing |
|---|---|
| [Key event] | [Month or date range] |
| [Hazard window] | [Month or date range] |
| [Service change] | [Month or date range] |

---

## Winter ([Months])

### Conditions
[Temperature range with specific numbers, precipitation type, typical extremes.]

### [Topic: e.g., Key Hazards]
**Hazard:** [Specific trigger conditions and mitigation.]

### [Topic: e.g., Community Rhythms]
[What changes in this season. Named events, dates, who's involved.]

---

## Spring ([Months])

...

---

## Summer ([Months])

...

---

## Fall ([Months])

...
```
