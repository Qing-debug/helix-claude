# DES-B3: the class kit as data, Kanna's kit, and the profile file

Status: design, 2026-12-22, unit DES-B3. Parent: `2026-12-22-full-bot-system-design.md` ("the design"); its §4.11 fixes every shared name used here. Written for agents (H179).

Source keys. `wiki` = https://maplestorywiki.net/w/Kanna/Skills, "last edited on 17 December 2026", raw page read 2026-12-22 by this unit. `v266` = official notes, https://g.nexonstatic.com/maplestory/cms/v1/news/35483 (live 2026-02-03, updated 2/17), read 2026-12-22 by this unit. `R1c`, `R2b`, `R3a`, `R3b`, `R1g` = notes of this run. `RUN-1` = the icon match of §2.7, run by this unit on 2026-12-22. `[first value]` = nobody measured or published it. `[inference]` = deduced here.

**Findings that change what the design assumed**
1. **O7 is settled for the keys.** The official notes carry every skill's icon. Matched against the saved picture of the quickslot bar (RUN-1): Q = Soul-Shatter Talisman: Icon, W = Summon Oni, E = Leap Talisman (teleport), R = Evil's End Talisman, 2 = Peacock's Plumage, D = [Order] Spinning Strike. Nobody had to be at the PC. A tool does the same for any class with icon files (§2.7).
2. **All five farming skills of level 53 are learned and on a key**, Evil's End too (R2b was unsure). Inference from "it is on the bar".
3. **Skill points change almost no timer.** On the wiki the cooldown and duration of Oni, Tengu, Spinning Strike, Evil's End, Heart-Wreck, Orochi are the same at level 1 and at master level. Only Peacock's Plumage (20 s at level 1, 200 s at level 10) and Barrier: Curse Ward (cooldown 114 s, 60 s; not used) depend on points. So the skill window is not needed; Plumage's level shows in its MP cost (11 at level 1, 20 at level 10; §2.6).
4. **v266 has no numbers at all**: skill names, one sentence each, icons. It confirms the list of skills per job and "Can be used if Oni is summoned". So every number of the kit rests on the wiki, cross-checked by R2b against the MapleSEA official notes for jobs 1 to 3.
5. **An Order skill's slot is drawn grey while its summon is away.** Slot D has colour saturation 0.0, the official icon is red (92.0), and in the same picture all three medallions of the summon widget are grey. [inference; one picture] A cheap check for P2 that Oni is out (§2.8).

---

## 1. Scope, inputs, what it gives and takes

Scope: `src/classes/kit.py`, `src/classes/kanna_kit.py`, `src/profile/` (all of it), `assets/skill_icons/<class_key>/`, `tools/read_keys.py`, the first profile file. Not in scope: `ClassData`, `CLASS_TABLE`, `MoveSet` (B10); timing of casts, choosing (B2); reading gauges and bars (B1); any editor (B7).

| Name | Direction | Module | Thread | Remarks |
|---|---|---|---|---|
| `SkillKind`, `Role`, `Reach`, `KitSkill` | gives to B2, B7, B8, B9 | `src/classes/kit.py` | import time | exactly the fields of §4.11 |
| `KANNA_KIT: tuple[KitSkill, ...]` | gives to B10's `CLASS_TABLE["kanna"].kit` | `src/classes/kanna_kit.py` | import time | B10 leaves `kit=()`; unit U1 here fills it |
| `Profile`, `SkillSetting`, `new_profile`, `load_profile`, `save_profile`, `KEY_NAMES` | gives to B2, B5, B6, B7 | `src/profile/profile.py`, re-exported by `src/profile/__init__.py` | route-run; Tk for the editor | |
| `ActiveSkill`, `ActiveKit`, `kit_for` | gives to B2, B7, B8 | `src/profile/active_kit.py`, re-exported | route-run; Tk | |
| `NOT_BUILT`, `DEFAULT_LOCK_MS` | own; B2 removes an entry of `NOT_BUILT` when it builds the kind | `src/profile/active_kit.py` | | |
| `rows_for(kit, level)` | own; B7's editor uses it | `src/classes/kit.py` | pure | the rows usable at a level |
| `SlotRead`, `read_quickslots`, `draft_profile` | own; B7's "read my keys" (P2) and the tool use it | `src/profile/quickslots.py`, **not** re-exported (needs cv2) | any | pure |
| `ClassData`, `CLASS_TABLE`, `MoveSet`, `MoveNumber`, `moves_for`, `SideKind`, `UpKind` | takes from B10 | `src/classes/` | | |
| `Key`, `key_from_name`, `key_name`, `MoveKeys` | takes from B4 | `src/input/protocol.py` | | the only module of `src.input` it may import |

Units: `_s` seconds, `_ms` milliseconds, `Reach` in game px. This unit makes no time stamps and has no thread, no clock, no key press. All its values are frozen and safe to hand between threads.

---

## 2. The design

### 2.1 `src/classes/kit.py`

The types of §4.11 word for word, plus:

```python
def rows_for(kit: Sequence[KitSkill], level: int) -> tuple[KitSkill, ...]:
    # from_level <= level and (until_level is None or level <= until_level), in kit order
def kit_problems(kit: Sequence[KitSkill]) -> list[str]
    # the rules of the table below; run by a test over every class of CLASS_TABLE, never at runtime
```

| Rule checked by `kit_problems` | Why |
|---|---|
| ids unique, matching `[a-z][a-z0-9_]*` | they are JSON names in three kinds of file |
| at every level from the first `from_level` of a FILLER to 300: exactly one FILLER, and it is an `ATTACK` or `HOLD` with `cooldown_s` 0 and no `needs` | row 5 falls back to it, so it must always be ready |
| `needs` and `steps` name ids of the same kit that are rows at every level at which the skill itself is one | else it could never be ready |
| a `needs` target has a `duration_s`, or is a `TOGGLE` | the engine knows "active" only by time or by a toggle's state |
| `KEEP_UP` has `duration_s`; `HOLD` has 0 < `hold_s` <= 10; `SEQUENCE` has `steps`; no other kind has these two | §4.3 of the design |
| `order` differs between any two rows that share a level | the choice must not depend on the place in the file |
| `source` not empty | rule of the brief |

**What the fields mean for the engine** (B2 implements it, this fixes the data's meaning):
- *When is a skill due again?* `ATTACK`: `cooldown_s` after the cast. `KEEP_UP`: `max(cooldown_s, duration_s)` after the cast. So Oni (55 s, 60 s) is due after 60 s, Plumage (200 s, 0 s) after 200 s.
- *Is a `needs` target active?* Its last cast was sent and is less than its `duration_s` ago.
- *A `needs` that is not active* makes the skill not ready. It is never an error.

### 2.2 Kanna's kit (`src/classes/kanna_kit.py`)

Every `lock_ms` and every `reach` is `None` = to measure (M6, M7); no source publishes one (R2b §2 "Ranges", §3; looked for again in wiki and v266: nothing).

| id | Name | From to | Kind, role | Order | Cooldown s | Duration s | Special fields | Placement, facing | Lock | MP (level 1, max) | Source |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `soul_shatter_scores` | Soul-Shatter Talisman: Scores | 10 to 29 | ATTACK, FILLER | 100 | 0 | none | | in front, so facing matters | M6 | 5, 10 | wiki, v266 |
| `soul_shatter_icon` | Soul-Shatter Talisman: Icon | 30 to 59 | ATTACK, FILLER | 101 | 0 | none | | in front | M6 | 15, 20 | wiki, v266 |
| `soul_shatter_spirit` | Soul-Shatter Talisman: Spirit | 60 to 99 | ATTACK, FILLER | 102 | 0 | none | | in front | M6 | 25, 30 | wiki, v266 |
| `soul_shatter_dance` | Soul-Shatter Talisman: Dance | 100 on | ATTACK, FILLER | 103 | 0 | none | | in front | M6 | 30, 40 | wiki, v266 |
| `summon_oni` | Summon Oni | 10 on | KEEP_UP, SETUP | 10 | 60 | 55 | `lives="follows"`, `gauge`, `before_rune` | none; she runs to monsters | M6 | 49, 40 | wiki, v266 |
| `summon_tengu` | Summon Tengu | 60 on | KEEP_UP, SETUP | 11 | 60 | 25 | `lives="follows"`, `gauge` | none; hovers over her (R2b §3) | M6 | 31, 50 | wiki, v266 |
| `summon_orochi` | Summon Orochi | 100 on | KEEP_UP, SETUP | 12 | 120 | 25 | `lives="follows"`, `gauge` | none | M6 | 51, 80 | wiki, v266 |
| `true_name_revelation` | True Name Revelation | 140 on | KEEP_UP, BURST | 13 | 120 | 30 | `needs` Oni, Tengu, Orochi. All three is our choice: each one that is out makes it stronger; the wiki asks only for skill levels | on her | M6 | 150 | R2b §2 (duration, cooldown); wiki |
| `call_of_unity` | Call of Unity | 100 on | KEEP_UP, BURST | 14 | 60 | 20 | `needs` Oni, Tengu | on her; one stack per summon that is out, so after the summons | M6 | 51, 60 | wiki, v266 |
| `akatsuki_blessing` | Akatsuki Blessing | 190 on | KEEP_UP, BUFF | 15 | 120 | 60 | | on her | M6 | 100 | wiki; level 190: R2b §2 |
| `peacocks_plumage` | Peacock's Plumage | 30 on | KEEP_UP, BUFF | 19 | 0 | 200 (skill level 10; 20 at level 1) | | on her | M6 | 11, 20 | wiki, v266 |
| `order_pulverizing_strike` | [Order] Pulverizing Strike | 160 on | ATTACK, AREA | 30 | 30 | none | `needs` Oni, `arrow="down"` | in front of her with Down | M6 | 300 | wiki |
| `heart_wreck` | Heart-Wreck Talisman | 100 on | ATTACK, AREA | 31 | 30 | none | | "across a wide area"; facing not stated | M6 | 42, 60 | wiki, v266 |
| `order_shade_arrow` | [Order] Shade-Fletched Arrow | 100 on | ATTACK, AREA | 32 | 35 | none | `needs` Tengu, `arrow="down"` | in front of her with Down | M6 | 42, 100 | wiki: 30 s, plus 5 s of Obsidian Feather II ("Steady Aim") |
| `order_execute` | [Order] Execute | 100 on | ATTACK, AREA | 33 | 30 | none | `needs` Orochi, `arrow="down"` | in front of her with Down | M6 | 42, 100 | wiki |
| `order_spinning_strike` | [Order] Spinning Strike | 30 on | ATTACK, AREA | 34 | 12 | none | `needs` Oni, `arrow="down"` | in front of her with Down; alone it strikes where Oni stands | M6 | 25, 30 | wiki, v266 |
| `evils_end` | Evil's End Talisman | 30 on | ATTACK, AREA | 35 | 8 | none | | around her, no facing | M6 | 20, 25 | wiki, v266 |

All others keep the defaults of `KitSkill` (one press, `ground="stand"`, one charge). `ground` stays "stand": nobody tested any of them in the air, and an Order with Down in the air is reported to misbehave (R2b §3).

**Why this order.** Summons first: the recovery, the damage and every Order rest on them (R1c §3, §7). Among attacks the one with the most damage per press goes first, targets x hits x percent x activations at the lowest and highest skill level [computed from wiki]: Spinning Strike 38,016 and 48,960 (12 x 8 x 132 % / 170 % x 3; dealt by Oni), Evil's End 5,166 and 7,560, Icon 2,016 and 2,700. So Evil's End beats the filler even with one point in it. From 100, long cooldowns go before short ones, as every guide does (R2b §5: one big skill per wave).
Dance at 142 % to 200 % x 8 x 6 passes Evil's End (180 % x 7 x 6 = 7,560) at 157.5 %, about skill level 9 [inference, linear]; from there a user may switch `evils_end` off. It stays on by default because it hits on both sides.

**Not rows, and why.** Leap Talisman: a move (§4.12 of the design). Shikigami Charm (60): an up jump, so a move; her way up stays the teleport. Commune: only in town. Return of the Five Planets: leaves the map. Haku the Familiar, Akatsuki Warrior, all passives: nothing to keep up (R1c §4; Haku read as a cosmetic companion [inference]). [Order] Standby: parks the summons, harmful (R2b §3). Barrier: Curse Ward: 3 s of invincibility; no rule of §3.2 presses a defence, potions do that. Barrier: Spirit Chains: a bind for bosses. Akatsuki Will: removes status effects; nothing reads them yet. Hero's Echo: +4 % attack, needs level 200 by tradition (R2b).

**From 200 on: rows for later, not in the file now.** No character needs them, and most use fields in `NOT_BUILT`. A Kanna above 200 runs with the rows above meanwhile.

| Reserved id | From | Cooldown, duration s | Shape | Source |
|---|---|---|---|---|
| `erda_fountain` | 200 | 60, 60 | KEEP_UP, `lives="placed"`, `arrow="down"`, `cooldown_group="erda"`, HP cost | R1c §3, R3b §2 |
| `erda_shower` | 200 | 40 less 2 per monster hit | ATTACK, `cooldown_group="erda"` | R1c §3 |
| `decent_holy_symbol` | 200 | 180, 270 | KEEP_UP, BUFF | R1c §4 |
| `spirit_radiant_flame`, `spirit_juubi` | 200 | 120, 30 · 120, 15 | KEEP_UP, BURST | R1c §3 |
| `spirit_black_winged`, `spirit_soul_searing` | 200 | 120 | ATTACK, BURST | R1c §3 |
| `sol_janus_dawn` | 260 | 60, 120 | KEEP_UP, `placed`, `max_active=3`, `arrow_timing="after"` | R1c §3, R3b §2 |

**The file.** Unit U1 copies this block; `KitSkill` and the enums are as in §4.11. It was run by this unit against `kit_problems` (§2.9).

```python
"""Kanna's skills as data. Numbers: maplestorywiki.net/w/Kanna/Skills, 17 December 2026; ids are never changed."""
from src.classes.kit import KitSkill, Role, SkillKind

_WIKI = "wiki Kanna/Skills 2026-12-17"


def _row(id: str, name: str, kind: SkillKind, role: Role, order: int, from_level: int, until_level: int | None,
         cooldown_s: float, duration_s: float | None = None, **special) -> KitSkill:
    return KitSkill(id=id, name=name, kind=kind, role=role, order=order, from_level=from_level,
                    until_level=until_level, cooldown_s=cooldown_s, duration_s=duration_s, lock_ms=None,
                    reach=None, source=_WIKI, **special)


_A, _K = SkillKind.ATTACK, SkillKind.KEEP_UP
KANNA_KIT: tuple[KitSkill, ...] = (
    _row("summon_oni", "Summon Oni", _K, Role.SETUP, 10, 10, None, 60.0, 55.0, lives="follows", gauge=True, before_rune=True),
    _row("summon_tengu", "Summon Tengu", _K, Role.SETUP, 11, 60, None, 60.0, 25.0, lives="follows", gauge=True),
    _row("summon_orochi", "Summon Orochi", _K, Role.SETUP, 12, 100, None, 120.0, 25.0, lives="follows", gauge=True),
    _row("true_name_revelation", "True Name Revelation", _K, Role.BURST, 13, 140, None, 120.0, 30.0,
         needs=("summon_oni", "summon_tengu", "summon_orochi")),
    _row("call_of_unity", "Call of Unity", _K, Role.BURST, 14, 100, None, 60.0, 20.0, needs=("summon_oni", "summon_tengu")),
    _row("akatsuki_blessing", "Akatsuki Blessing", _K, Role.BUFF, 15, 190, None, 120.0, 60.0),
    _row("peacocks_plumage", "Peacock's Plumage", _K, Role.BUFF, 19, 30, None, 0.0, 200.0),
    _row("order_pulverizing_strike", "[Order] Pulverizing Strike", _A, Role.AREA, 30, 160, None, 30.0, needs=("summon_oni",), arrow="down"),
    _row("heart_wreck", "Heart-Wreck Talisman", _A, Role.AREA, 31, 100, None, 30.0),
    _row("order_shade_arrow", "[Order] Shade-Fletched Arrow", _A, Role.AREA, 32, 100, None, 35.0, needs=("summon_tengu",), arrow="down"),
    _row("order_execute", "[Order] Execute", _A, Role.AREA, 33, 100, None, 30.0, needs=("summon_orochi",), arrow="down"),
    _row("order_spinning_strike", "[Order] Spinning Strike", _A, Role.AREA, 34, 30, None, 12.0, needs=("summon_oni",), arrow="down"),
    _row("evils_end", "Evil's End Talisman", _A, Role.AREA, 35, 30, None, 8.0),
    _row("soul_shatter_scores", "Soul-Shatter Talisman: Scores", _A, Role.FILLER, 100, 10, 29, 0.0),
    _row("soul_shatter_icon", "Soul-Shatter Talisman: Icon", _A, Role.FILLER, 101, 30, 59, 0.0),
    _row("soul_shatter_spirit", "Soul-Shatter Talisman: Spirit", _A, Role.FILLER, 102, 60, 99, 0.0),
    _row("soul_shatter_dance", "Soul-Shatter Talisman: Dance", _A, Role.FILLER, 103, 100, None, 0.0),
)
```

### 2.3 What the bot does at her level and at each later step

`Profile.level` means **the level whose kit is used. It may be lower than hers, never higher.** She gains levels during runs while the profile stays, and a new job's skill exists only once somebody has spent a point on it and put it on a key. Nothing of ours spends points or moves a skill on the bar.

| Step | What the bot does | What a person must have done first |
|---|---|---|
| **53, now** | Every 60 s Oni; every 200 s Plumage. At a stop: turn, Down + Spinning Strike every 12 s while Oni is out, Evil's End every 8 s, else Soul-Shatter. In the 5 s of each minute without Oni only the last two. Before a rune: Oni when she is ready | nothing: all are on keys (RUN-1) |
| 54 to 59 | the same; the profile stays at 53 | points in 2nd-job skills, any order |
| 60 | nothing changes until the profile says 60 | job advancement; a point in Tengu; Spirit when it is better than Icon (from 25 MP, 82 % x 7 at level 1 against 75 % x 6: at once); both on keys. Then `tools/read_keys.py` with `--level 60` |
| 60 to 99 | plus Tengu every 60 s (out for 25 s); filler Spirit | |
| 100 | plus Orochi every 120 s, Heart-Wreck 30 s, Shade-Fletched Arrow while Tengu is out (35 s, so one per Tengu), Execute while Orochi is out, Call of Unity after the summons; filler Dance. Free uses by Resonance are not used: a timer is late, never early | as for 60 |
| 140, 160, 190 | True Name Revelation after the summons; Pulverizing Strike 30 s; Akatsuki Blessing 120 s | the skill on a key |
| 200, 260 | the rows of 190. The rows reserved in §2.2 come with a character that has them | |

A skill of the level without a key is simply left out with one line, so a profile set to 60 with only Tengu on a new key runs, provided the filler of the level (Spirit) has one too. A profile without a filler key is legal (§4.8 of the design allows a profile without skills): then row 5 does nothing when nothing is ready.

*A profile level above hers* (read by `HudState.level`): one log line by the engine, "the profile is for level 60, she is level 59", and the run goes on. The keys she lacks do nothing.

### 2.4 The profile file (`src/profile/profile.py`)

`profiles/<name>.json`, UTF-8, `version` 1. Field names are those of `Profile`; `name` is not stored, it is the file's stem, so the two can never differ. The folder `profiles/` is added to `.gitignore`.

This is the first profile, for the character logged in on 2026-12-22 (unit U3 writes it as `profiles/kanna-main.json`):

```json
{
  "version": 1,
  "class_key": "kanna",
  "level": 53,
  "keys": {"summon_oni": "W", "peacocks_plumage": "2", "order_spinning_strike": "D", "evils_end": "R", "soul_shatter_icon": "Q"},
  "move_keys": {"jump": "ALT", "teleport": "E"},
  "interact_key": "SPACE",
  "pickup_key": "Z",
  "skills": {},
  "move_numbers": {},
  "rune": {"after_rune_wait_s": 7.0},
  "hp_key": "1", "mp_key": null,
  "hp_low": 0.5, "mp_low": 0.2, "hp_before_rune": 0.8,
  "loot": "pet", "focus": "auto", "minutes": null, "solve_runes": true
}
```

| Value | Where it comes from |
|---|---|
| `keys`, `teleport` | RUN-1 |
| `jump`, `pickup_key` | the labels JUMP on Alt and PICK UP on Z (R1g §2) |
| `interact_key` | Space reaches a rune (H165) and `src/rune_solver/solve.py` taps `Key.SPACE` today. The bar shows no label for it |
| `rune.after_rune_wait_s` = 7 | H194. Equal to `RunePolicy`'s default, written out so that whoever edits the file sees it |
| `hp_key` = 1 | slot 1 holds a potion, 186 left. Which kind is unknown; its red liquid suggests HP [inference]. A wrong guess ends the run by itself: three drinks without a rise of HP are `supplies` (§3.2, row 2). Settled by M9 |
| `mp_key` null | no second potion on the bar; Oni gives back 3 % MP every 3 s (R1c §7) |
| `loot` "pet" | the design's default; O8 open, settled by M9. If it is wrong, drops stay on the ground and nothing else happens. Then set "key" |
| limits, `focus`, `solve_runes` | the design's defaults (§4.11) |

**Reading.** `load_profile(path)` returns the first thing it finds wrong as `Failure("<file>: <entry>: <what and how to fix it>")`. In this order:
1. File missing or unreadable, not UTF-8, not JSON, top level not an object. An entry that stands twice in one object is refused through `object_pairs_hook`: `json` would keep the last one in silence, and a hand-edited key list is where that happens.
2. `version` is not the integer 1.
3. An unknown entry (a typing mistake must not become a silent default). Missing entries take the default of the dataclass; `keys`, `skills`, `move_numbers` and `rune` read as empty, `pickup_key`, `hp_key` and `mp_key` as null; `version`, `class_key`, `level`, `move_keys` and `interact_key` must be there. Inside `move_keys` a missing `teleport` or `up` means `None`, **not** `MoveKeys`' default `Key.E`; `jump` must be there.
4. Types. `bool` is not a number (in Python it is an `int`). Every number is finite: `json` accepts `NaN` and `Infinity`.
5. Ranges: `level` 1 to 300; the three limits 0 to 1; `minutes` above 0; own `cooldown_s` at least 0, own `duration_s` above 0; `move_numbers` entries are `{"value": number, "source": text}` with a text that is not empty, because an entry there means "measured"; its number is at least 0, and above 0 for `walk_px_per_s`; `loot` and `focus` one of their words.
6. Key names through `key_from_name`. An arrow key is refused everywhere, because the walker owns the arrows.
7. `class_key` is in `CLASS_TABLE` (the message lists the known ones).
8. The moves: `moves_for(data, level, move_numbers)` must succeed, which also refuses a wrong name of a number. Then the keys of the moves, by the table below.
9. The skills: every id in `keys` and `skills` is in the class's kit. An own `duration_s` for a skill whose kit row has none is refused.
10. `pickup_key` is set when `loot` is "key".
11. No key stands twice among `keys`, `move_keys`, `interact_key`, `pickup_key`, `hp_key`, `mp_key`, except that `mp_key` may be `hp_key`, one potion for both bars (H260); the message names both places. A skill that is switched off counts too, because the game has one thing on a key.

The names inside `rune` are not checked here: `src.profile` may not import the rune solver, and `FarmExtras.prepare()` refuses them (§4.11).

| Key of a move | Needed when the class's `MoveSet` has | Refused when |
|---|---|---|
| `jump` | always | |
| `teleport` | `side.kind` or `up.kind` is `TELEPORT`, or `down_teleport_px.value` > 0 | none of these |
| `up` | `up.kind` is `UP_JUMP` with trigger `own_key` or `jump_up_key` | otherwise |

**Writing.** `save_profile` runs the same checks on the profile first (one function, `_problem(profile) -> str | None`, serves both), refuses a `path` whose stem is not `profile.name`, creates the folder, writes `<file>.tmp` beside it and calls `os.replace`, which replaces an existing file on Windows too and is atomic (https://docs.python.org/3/library/os.html#os.replace). An `OSError` is a `Failure` that names the file; the old file is then untouched. Entries are written in the order above, all of them, keys as names.

So whatever was saved also loads. A profile without skill keys passes (`_problem` does not ask for them).

**`new_profile(class_key, name, level)`** is pure. It gives `keys={}`, `skills={id: SkillSetting()}` for every row of `rows_for(kit, level)`, `move_keys` with `Key.ALT` for the jump and `Key.E` for a teleport the class has, `interact_key=Key.SPACE`, `pickup_key=None`, `rune={"after_rune_wait_s": 7.0}`, everything else at its default. For a class whose up jump needs a key of its own it leaves `up=None`; `save_profile` then refuses, naming that key, until the user has set it. `name`: 1 to 60 letters, digits, `-`, `_` or spaces, no space at the ends, because it becomes a file name.

"It cannot start yet" (§4.11) is held by two rules: a missing move key fails in `save_profile` and `load_profile`; a profile without skill keys loads, and its `ActiveKit` is empty with one line per skill left out.

**Settings per skill.** `None` = the kit's value. A profile's `cooldown_s` is for gear that shortens it (Oni's gap closes with a 2 s hat, R1c); one that is shorter than the truth makes the bot press too early, which costs a key press and a wrong timer.

### 2.5 `kit_for` (`src/profile/active_kit.py`)

```python
DEFAULT_LOCK_MS = 900                # [first value], see below
NOT_BUILT: tuple[tuple[str, Callable[[KitSkill], bool]], ...]      # text for the user, test. An entry goes when the engine can do it
```

`kit_for(kit, profile)`, pure:
1. `CLASS_TABLE[profile.class_key].hp_is_cost` → `Failure("Helix cannot play a <name> yet: her attacks cost HP")`. A `class_key` that is not in the table is no error here, so tests can hand in a made-up kit.
2. An id in `profile.keys` or `profile.skills` that is not in `kit` → `Failure`.
3. A key for a skill with `from_level` above, or `until_level` below, `profile.level` → `Failure`: "Summon Tengu has the key T, but it starts at level 60 and the profile is for level 53"; "Soul-Shatter Talisman: Icon has the key Q, but it is not used after level 59: give the key to the skill that replaced it, or set the profile's level to 59". This is the one place where the levels of keys are checked; `load_profile` leaves it here, so that the editor can load and repair such a file.
4. One key given twice → `Failure` (the same helper as in §2.4, for profiles that never were a file).
5. For every row of `rows_for(kit, profile.level)`, in kit order: without a key → `left_out` "<name>: no key"; switched off → `left_out` "<name>: switched off". The rest are wanted.
6. A wanted skill for which a test of `NOT_BUILT` is true → `Failure("Helix cannot use <name> yet (<text>): switch it off in the profile")`.
7. Repeat until nothing changes: a wanted skill with a `needs` that is not wanted → `left_out` "<name>: needs <other name>". Not a `Failure`: the farm works without it.
8. Each wanted skill becomes an `ActiveSkill` with the profile's `order`, `cooldown_s`, `duration_s` where set, and `lock_ms` or `DEFAULT_LOCK_MS`. One line per default is **not** put in `left_out`; the engine logs "lock time of <name> not measured, using 900 ms" where `skill.lock_ms is None`.

`NOT_BUILT` in this run: kind `HOLD`, `TOGGLE`, `SEQUENCE`; `presses` > 1; `second_press_s` set; `arrow_timing == "after"`; `max_active` > 1; `charges` > 1; `cooldown_group` set; `ground == "air"`; `moves_character`. `arrow == "side"` is built: B2 passes the arrow of the side she faces as `hold_with`.

*Why 900 ms.* No source has a number for any class (R3b §2). The two errors do not cost the same. Too long: the difference, on every cast, until M6. Too short: the game ignores the next key; when that is a summon, `CooldownBook` counts it as sent and Oni is away for 60 s. So it starts on the long side. With a filler that really takes 600 ms, a stop of three attacks loses 0.9 s.
M6 measures the filler **without** Plumage, because attack speed +2 shortens animations (R1c §8): the slower value is right in both cases.

### 2.6 How the numbers get checked in the game without a person

| What | How | Measurement |
|---|---|---|
| Each key casts the skill it should | The M6 plan casts each skill once from full MP, before the first Oni (she refills MP). The printed MP number must fall by the cost in §2.2: W 40 to 49, Q 15 to 20, R 20 to 25, 2 11 to 20, D 25 to 30 with Oni out. Q, R and 2 can cost the same, so the picture decides between them. The agent reads the recorded pictures | M6 |
| Plumage's duration | Its MP cost gives its skill level: 11 at level 1, 20 at level 10, so cost - 10, and 20 s per level [inference: linear between the two published ends]. If the cost is not 20: `"skills": {"peacocks_plumage": {"duration_s": 20 * level}}`. Start value 200 s: the usual guide fills this skill first (R2b §2), and if it is wrong she only loses attack speed for a while | M6, M10 |
| Oni 55 s, 60 s | the widget's gauge over 3 minutes of pictures | M10 |
| Lock, reach | | M6, M7 |

A result goes into the class's data file when it holds for the class (`lock_ms`, `reach`; `source` = measurement id and date) and into the profile when it hangs on this character (`duration_s` of Plumage, `move_numbers`).

### 2.7 Learning the keys from a picture (`src/profile/quickslots.py`, `tools/read_keys.py`)

This is the answer to O7: **the quickslot bar shows which skill is on which key, and the publisher publishes the icons.** It needs one picture of the game with the bar visible: no key press, no mouse, no person.

```python
@dataclass(frozen=True)
class SlotRead: key: Key; icon: str | None; score: float; margin: float      # icon: a KitSkill.id or "move.teleport" / "move.up"; None = empty or not known
def read_quickslots(game_bgr: np.ndarray, icons: Mapping[str, np.ndarray], slot_keys: Sequence[Sequence[Key | None]] = SLOT_KEYS) -> tuple[SlotRead, ...]   # pure
def load_icons(class_key: str) -> Result[dict[str, np.ndarray], str]         # assets/skill_icons/<class_key>/*.png, 48 x 48 BGRA; the file's stem is the name in SlotRead.icon
def draft_profile(class_key: str, name: str, level: int, slots: Sequence[SlotRead]) -> Result[Profile, str]   # new_profile + the keys found; rows of the level only
```

Algorithm, with its numbers. All were read from one screen (R1g) and tested in RUN-1.
- Slots: two rows of 16, pitch 35 px, first slot's corner 560 px left of and 80 px above the **bottom right** corner of the game picture. Anchored there, so a cut with or without the title bar gives the same places.
- `SLOT_KEYS` for this bar: `Q W E R 1 2 3 4 5 6 7 8 9 0 O P` and `A S D F CTRL ALT Z X C U I J K L N M`. The user can change the bar in the game, so the table is only right for this layout: the agent, or in P2 the user, compares it with the labels in the picture once.
- Icon: 48 x 48 scaled to 32 x 32 (`INTER_AREA`), searched within 4 px around the slot with `cv2.matchTemplate(TM_CCOEFF_NORMED, mask=...)`. The mask leaves out the icon's transparent pixels, a 2 px edge and the 10 x 10 px corner with the key's letter. Values that are not finite count as -1 (a flat patch divides by zero).
- Found when the best score is at least 0.80 and at least 0.10 above the second best; else `None`.

RUN-1, three saved frames of 2026-12-22 (`data/full-bot/screens/`), 18 icons, 32 slots, the same result in all three:

| Slot | Best | Score | Ahead of the second by |
|---|---|---|---|
| Q | Soul-Shatter Talisman: Icon | 0.936 | 0.145 (Spirit, the same drawing with small changes) |
| W | Summon Oni | 0.946 | 0.619 |
| E | Leap Talisman | 0.963 | 0.686 |
| R | Evil's End Talisman | 0.942 | 0.616 |
| 2 | Peacock's Plumage | 0.942 | 0.603 |
| D | [Order] Spinning Strike (drawn grey) | 0.878 | 0.523 |
| any other slot | nothing | at most 0.473 | |

Limits. A slot in cooldown is shaded; that was not seen, so it may read as `None`: take the picture while nothing is on cooldown. Skills on keys that the bar does not show are not found. Both cases end as "no key" and the user adds the key by hand.

`tools/read_keys.py --picture <png> --class kanna --level 53 [--name kanna-main --write]` prints one line per slot and the rows of the level that were not found. With `--write` it saves the draft, and refuses when the file exists. It opens files only, so it may run at any time. In P2 the editor calls the same three functions on the picture of `HudWatch.picture()`.

*Move keys.* A slot read as `move.teleport` or `move.up` sets that key in `move_keys` and replaces the value of `new_profile`. When the class needs such a key and the picture does not show it, `draft_profile` keeps `new_profile`'s value and the tool prints "The teleport was not found in the picture. The profile now says E: check this in the game, and correct the file if it is another key." When the picture shows a skill on that very key, `save_profile` refuses because one key is used twice (§2.4), and the tool prints both entries. An up jump that is not found has no default: `up` stays `None` and `save_profile` refuses as in §2.4, naming the key. The potion, jump, interact and pick-up keys cannot be read from the bar: jump and interact come from `new_profile` and are printed with the same request, the rest stay `None`.

*One icon on two slots.* When two slots show the same icon, the one with the higher score is used and the tool prints both. This holds for skills and for moves.

*Another layout of the bar.* Then every key is named wrongly with a high score, and no check in the code can notice it. So with `--write` the tool ends with: "These key names hold only for the standard bar layout. Compare them with the letters on the bar before the first run." What still slips through shows in M6 (§2.6): the MP does not fall by the skill's cost.

Icon files: the publisher's own, downloaded unchanged from the official notes (addresses in the feed `35483`; copies in `scripts/desb3/icons/`, RUN-1). One per kit row plus `move.teleport.png` (Leap Talisman). A class without the folder has no "read my keys"; everything else works.

### 2.8 For P2: is the summon really out?

For B1 and B2, not built here. Today `needs` trusts the timer. Two signs in the picture tell the truth without reading a gauge's height: the slot of an Order skill is grey while its summon is away, and the medallion of the summon in the widget is grey. Both were seen once, with nothing summoned. The first works for every class whose skill `needs` another one. It fits into `HudState.summons` as it is (a value = out, `None` = not known), so no shared name changes.

### 2.9 What this unit ran

- RUN-1 (above): `scripts/desb3/match.py`, OpenCV from `.venv`.
- RUN-2: the code block of §2.2 taken out of this file and run with stand-ins for the types of §4.11, against the rules of §2.1: 17 Kanna rows and the Hero's 4, no problem at any level from 1 to 300; the table and the code block of §2.2 agree row by row; the profile of §2.4 has ten different keys and exactly the skills of level 53. Also run: `json.loads` keeps the last of two equal entries and accepts `NaN`, `object_pairs_hook` sees both entries, `os.replace` overwrites on this PC. `kit_for` and `load_profile` themselves were not run; they are specified only.

### 2.10 Another class without touching the engine: a Hero

Skills from R3b §1 and Appendix A; levels, orders and every value marked * are **invented** for the example. This is the second kit of the tests (`tests/profile/made_up_kits.py`), so the claim is tested and not only written.

```python
HERO_KIT = (
    KitSkill("burning_soul_blade", "Burning Soul Blade", SkillKind.KEEP_UP, Role.SETUP, 10, 200, None, 120.0, 120.0, None, None, "R3b App. A",
             arrow="down", lives="placed"),                                              # stays where it is cast with Down
    KitSkill("spirit_blade", "Spirit Blade", SkillKind.KEEP_UP, Role.BUFF, 20, 30, None, 0.0, 200.0, None, None, "R3b App. A"),
    KitSkill("rising_rage", "Rising Rage", SkillKind.ATTACK, Role.AREA, 30, 140, None, 10.0, None, None, None, "R3b §1"),      # level *
    KitSkill("raging_blow", "Raging Blow", SkillKind.ATTACK, Role.FILLER, 100, 100, None, 0.0, None, None, None, "R3b §1"),    # level *
)
# profile: class_key "hero", level 200, move_keys {"jump": "ALT"}, keys for the four skills
```

What the engine gets is the same shape: at 200 the due keep-up with the lowest order is Burning Soul Blade, only at the stop whose `StopPlan.place` names it; then Spirit Blade; attacks are Rising Rage when ready, else Raging Blow. No Kanna word, no teleport, no `needs`. What he needs besides: his `MoveSet` (B10), one line in `CLASS_TABLE`, his icons (optional). `load_profile` refuses `"teleport": "E"` for him, `params_for` refuses the air jump until it is built (§4.12 of the design). A class with a held attack (Bowmaster's Hurricane) loads its data too, and `kit_for` answers "Helix cannot use Hurricane yet (held attacks): switch it off in the profile".

### 2.11 Every error and stop path

This unit never runs during a run: everything happens in `make_farm_session`, `ready()` or the editor, before the first key.

| Missing or wrong | Result |
|---|---|
| profile file missing, damaged, unknown version, wrong entry | `Failure` naming file and entry; no session |
| class not in the table | `Failure` in `load_profile` |
| key for a skill she cannot have, unknown id, key twice, kind not built | `Failure` in `kit_for` |
| skill without key, switched off, `needs` without a key | the run starts; one line each in `ActiveKit.left_out` |
| lock not measured | 900 ms, one log line by the engine |
| reach not measured | `None`; the validator then does not check attacks against positions (§4.11, `game_px_per_minimap_px`) |
| file cannot be written | `Failure`, the old file stays |
| profile changed on disk during a run | no effect; it is read once at the start |

---

## 3. Traps in the code it touches

- `src/input/protocol.py`, `Key` on p2-bot has seven names only (arrows, E, ALT, SPACE). Q, W, R, D, Z and the digits come with B4. Until B4 is merged no Kanna profile can load, so U2 is built after B4.
- `Key` is an `IntFlag`: `Key.E | Key.ALT` is a legal `Key`, and `Key(0)` is false. Compare with `is None`, never by truth.
- `MoveKeys.teleport` defaults to `Key.E`. Building it from a file with `MoveKeys(**given)` would hand a Hero a teleport key. Pass all three fields always.
- `src/classes/` has no `__init__.py` on p2-bot (namespace package). Contract b makes it a leaf: `kit.py` may not import `src.input`, so a key can never slip into the kit.
- `src/input/__init__.py` is empty and `protocol.py` imports only the standard library and `returns`. That is why `src.profile` can reach it without the link; an import added there would break contract k.
- `CLASSES` in `src/route/session.py`, `_CLASSES` in `src/route/sim/run.py` and in `src/route_view/model.py` are three copies of the class list. B10 replaces them by `CLASS_TABLE`; do not add a fourth.
- `src/input/actions.py` presses `Key.E` and `Key.ALT` by name for teleport, jump and drop. B4 makes that `MoveKeys`; before that a profile's move keys have no effect.
- `src/rune_solver/solve.py` taps `Key.SPACE` by name; `interact_key` takes effect with `RuneHooks` (B5).
- `tests/test_anti_cheat_names.py` scans every `.py` under `src/` and `tools/`, comments and strings too. `cv2`'s functions for showing a window are on its list: `read_keys.py` prints, it never shows.
- `import cv2` in `src/profile/__init__.py` or `profile.py` would load OpenCV into every process that only needs a profile. It stays inside `quickslots.py`.

---

## 4. Build plan

Order: U1, U2, U3. Needs merged first: B10's unit (a) (`moves.py`, `kanna_moves.py`, `table.py`) and B4's `Key`, `key_from_name`, `key_name`, `MoveKeys`. U1 needs only B10. None is subtle: no thread, no timing, no firmware. The one data-loss path is `save_profile` (U2). Every unit ends with `python tools/check.py --full` green and a new-code baseline of nothing in `.basedpyright/baseline.json`.

### U1. Kit types and Kanna's rows (~50k tokens)
- Files: new `src/classes/kit.py`, `src/classes/kanna_kit.py`; `src/classes/table.py` (one line: Kanna's `kit=KANNA_KIT`; if B10 wrote stand-in types for `KitSkill`, import these instead); new `tests/classes/test_kit.py`.
- Tests first:

| Test | Fails before the code because |
|---|---|
| `test_kit_skill_defaults_are_an_ordinary_tap` | no module |
| `test_rows_for_level[9, 29, 30, 53, 59, 60, 99, 100, 140, 160, 190, 300]` compares ids with the table of §2.2: at 53 `summon_oni, peacocks_plumage, order_spinning_strike, evils_end, soul_shatter_icon`; at 9 none | no rows |
| `test_every_class_in_the_table_has_a_sound_kit` (`kit_problems` is empty for each entry of `CLASS_TABLE`) | |
| `test_kit_problems_finds[two fillers, no filler at a level, filler with cooldown, needs unknown, needs that ends earlier, keep-up without duration, hold over 10 s, equal order, id with a capital, no source]`, one broken made-up kit each | `kit_problems` returns nothing |
| `test_kanna_numbers`: cooldown, duration, needs, arrow of all 17 rows against a table typed into the test from §2.2 | guards against a slip in the data file |
| `test_ids_are_frozen`: the 17 ids as a literal set, with the comment that files on disk use them | |

- Done: contract b still kept; nothing in `src/` outside the data file contains a Kanna id (`grep` in the unit's notes).

### U2. Profile file and active kit (~90k tokens)
- Files: new `src/profile/__init__.py`, `profile.py`, `active_kit.py`; `pyproject.toml` contract k and `src.profile` in the forbidden lists of a, b, c, g, h, m and as a source of "route_view is a leaf", as §2.5 of the design says (those lines that B2 has not added yet; m only if it exists); `.gitignore` + `profiles/`; new `tests/profile/test_profile_file.py`, `test_active_kit.py`, `made_up_kits.py` (Hero of §2.10; "everything", with one row per entry of `NOT_BUILT`).
- `CLASS_TABLE` in tests: a fixture puts a made-up `ClassData` in with `monkeypatch.setattr` on the name `profile.py` looks it up by; production code has no hook for tests.
- Tests first, file: `test_round_trip` (load(save(p)) == p, for Kanna's profile of §2.4 and the Hero) · `test_first_profile_loads` (the JSON of §2.4 as a literal) · `test_refuses[...]` with one case per point of the reading list, each checking that the message holds the file name and the entry: missing file, broken JSON, list on top, entry twice, version 2, version true, unknown entry, no level, level 0, `NaN`, true as a number, `hp_low` 1.5, `minutes` 0, empty source, wrong word for `loot`, unknown key name, arrow key as a skill key, unknown class, unknown number name, no teleport key for Kanna, teleport key for the Hero, unknown skill id, own duration for an attack, `loot` "key" without a key, one key twice · `test_missing_teleport_is_none_not_e` (Hero without the entry) · `test_save_keeps_the_old_file_when_writing_fails` (`os.replace` raises `PermissionError`; old bytes unchanged, `Failure`) · `test_save_refuses_what_load_would_refuse` · `test_new_profile_has_the_rows_of_the_level_and_no_keys` · `test_new_profile_bad_name[...]`.
- Tests first, kit: `test_kit_53` (five skills, order as in the kit, 900 ms each, `left_out` empty) · `test_no_key_is_left_out` · `test_switched_off_is_left_out` · `test_needs_without_key_leaves_the_order_out` (at 53 no key for Oni: Spinning Strike left out with the reason; a made-up kit with a chain A needs B needs C, no key for C: A and B left out) · `test_profile_values_win` · `test_measured_lock_wins` · `test_refuses[key above the level, key below the level, unknown id, key twice, hp_is_cost]` · `test_not_built[one per entry]` and the same skill switched off passes · `test_hero_needs_no_engine_word`.
- Test that joins B5, added by whichever of U2 and B5 comes second: `RunePolicy().after_rune_wait_s == new_profile(...).rune["after_rune_wait_s"]`.
- Done: the interpreter does not load cv2 on `import src.profile` (a test in a subprocess looks at `sys.modules`); `lint-imports` 0 broken.
- Stand-ins: none beyond the made-up classes.

### U3. Keys from the picture, icons, first profile (~65k tokens)
- Files: new `src/profile/quickslots.py`, `tools/read_keys.py`, `assets/skill_icons/kanna/*.png` (17 rows + `move.teleport.png`), `tests/profile/test_quickslots.py`, a test picture `tests/fixtures/quickslots/kanna_53.png`: the bar only (560 x 80 px, cut from `data/full-bot/screens/crop-client.png`), so no name, chat or other window gets into git; docs: `src/profile/CLAUDE.md`, one line in the root `CLAUDE.md`. Local, not in git: `profiles/kanna-main.json` as in §2.4. `data/full-bot/screens/` and `scripts/desb3/icons/` are gitignored: read them from the main checkout `C:/Users/Qing_programming/Desktop/helix-claude-clone`. `profiles/kanna-main.json` is written in the checkout the bot runs from (`.worktrees/p2-bot`), after the merge.
- Tests first: `test_reads_the_six_slots` (Q, W, E, R, 2, D as in RUN-1; every other slot `None`) · `test_a_cut_with_a_title_bar_gives_the_same` (rows added on top) · `test_two_equal_icons_give_none` (the same file under two names: margin 0) · `test_flat_picture_gives_none_not_nan` · `test_too_small_picture_gives_no_slot` · `test_every_row_has_an_icon` for each class that has an icon folder · `test_draft_leaves_out_icons_of_other_levels` · `test_tool_refuses_to_overwrite` · `test_teleport_on_another_key_is_taken_from_the_picture` (slot E painted over and the Leap Talisman icon pasted on slot F, which is empty in the picture: the draft says `"teleport": "F"`) · `test_teleport_not_seen_keeps_the_default_and_says_so` · `test_same_icon_on_two_slots_uses_the_better_and_prints_both` · `test_write_ends_with_the_layout_warning` · `test_a_skill_on_the_default_teleport_key_is_refused_naming_both` (Evil's End pasted on slot E: nothing is written, the output names `evils_end` and `teleport`) · `test_an_up_jump_that_is_not_seen_is_refused` (made-up class with trigger `own_key`: the draft has `up=None`, `save_profile` names the entry).
- Done: the tool run on `crop-client.png` prints the table of RUN-1; `load_profile` and `kit_for` accept `profiles/kanna-main.json` with five skills and nothing left out.

**Only in the game, and the check that comes before it**

| In the game | Before, without the game |
|---|---|
| each key casts its skill (M6, §2.6) | RUN-1; B2's farm simulator accepts any key and shows the pattern of casts at 53 for 20 laps: Oni every 60 s or the first decision point after it, no Order without Oni |
| lock, reach, Plumage's level (M6, M7, M10) | the engine with 900 ms and `reach=None` in the simulator |
| what the potion on 1 does, whether a pet loots (M9) | `supplies` after three drinks without a rise, in the simulator |

---

## 5. Open facts

None blocks a unit of any sibling.

| Fact | Until then | Settled by |
|---|---|---|
| Skill points in each skill (rest of O7) | not needed; only Plumage's duration hangs on them, start 200 s | its MP cost in the first M6 pictures (§2.6) |
| Lock times (O6) | 900 ms | M6 |
| Reach (O5) | `None` | M7 |
| Kind of the potion on 1; pet (O8) | `hp_key` "1", `mp_key` null, `loot` "pet" | M9 |
| Grey slot = summon away | not used | one picture with Oni out (M13's picture serves) |
| How a slot looks in cooldown | read while idle | M10 |
| Does the game put Spirit on Icon's key by itself at 60 | `read_keys` again after the job advancement | seen at 60 |
| Orders with Down: does she crouch or slide on a platform she can drop through | Down never overlaps Jump (B4's `cast`) | M6 |
| Levels 60 and 100 for the 3rd and 4th job (R2b: inferred from skill points, no page states them for the new Kanna) | the rows say 60 and 100; a wrong level costs a refused key, not a wrong press | seen when she gets there |

---

## Proposed shared changes

No name, type or field of §4.11 changes. Five sentences of the design should be corrected or added:

1. §4.11, `Profile.level`: add "the level whose kit is used; it may be lower than hers, never higher". Without it nobody knows what happens when she levels up during a run.
2. §4.11, `KitSkill`: add "due again after `cooldown_s` (ATTACK) or `max(cooldown_s, duration_s)` (KEEP_UP) from `done_ns`; a `needs` target counts as active for its `duration_s`". B2 and B9 both compute it.
3. §4.2 (B2): one log line at the start when `HudState.level` is below `Profile.level` (§2.3 here), and one per skill whose `skill.lock_ms` is `None` (§2.5).
4. §4.3, "Durations also depend on the points in the skill": true only for Peacock's Plumage and Curse Ward among Kanna's rows. §4.3, "perhaps Evil's End Talisman": it is there, on R.
5. §10.2, O7: settled for the keys (RUN-1); the points are no longer needed. Nobody has to open the skill window.
