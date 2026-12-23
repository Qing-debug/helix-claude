# src/profile

A character's profile (`profiles/<name>.json`, gitignored) and the kit it makes active (DES-B3; design 4.11). May import `src.classes` and, of `src.input`, only `protocol` (contract "k profile is low"). No thread, clock or key press. Nothing reads it yet: the farm (B2), the rune visits (B5), focus (B6) and the editor (B7) will.

## Seams

- `profile.py`: `Profile`, `SkillSetting`, `new_profile`, `load_profile`, `save_profile`, `KEY_NAMES` (every key name, the arrows included: a picker drops them). `active_kit.py`: `ActiveSkill`, `ActiveKit`, `kit_for`, and `NOT_BUILT` and `DEFAULT_LOCK_MS` (not re-exported). Read final values from `ActiveSkill`, not from `ActiveSkill.skill`.
- One function, `profile._read`, checks a file that is read and a profile about to be written, so what `save_profile` wrote also loads. The checks run in DES-B3 2.4's order and the first one that fails is the message, `<file>: <entry>: <what and how to fix it>`.
- A new field of `Profile` needs: a default (in the dataclass or `_DEFAULTS`), its type and range checks, and, if it holds keys, lines in `_key_name_problem`, `key_twice`, `_document` and `_profile_of`. The file's entries are the dataclass's fields in their order.
- `load_profile` does not check that a skill with a key is a skill of the level; `kit_for` does, so an editor can load such a file and repair it.
- Two skills may share one `order` number (H220): nothing refuses it, the engine takes the longer cooldown first, then the kit's order.
- The names inside `rune` are not checked here (this package may not import the rune solver): whoever builds `RunePolicy(**profile.rune)` reports a wrong one. Numbers keep the type JSON gave them, because `RunePolicy` refuses `4.0` for `max_tries`.
- `NOT_BUILT`: an entry goes when the engine can do that kind or field. `tests/profile/made_up_kits.EVERYTHING` has one skill per entry and a test holds the two lists equal.

## Traps

- `MoveKeys.teleport` defaults to `Key.E`. Never build `MoveKeys(**given)` from a file: an absent teleport must be `None`, or a class without one gets a teleport key.
- `Key` is an `IntFlag` and `Key(0)` is false: compare keys with `is None`.
- Which keys of `MoveKeys` a class must have follows from its moves at the level, with the profile's measured numbers put in (`_move_keys_needed`), so a measured `down_teleport_px` of 0 can take the need for a teleport key away.

## Tests

`python -m pytest tests/profile -q`. A made-up class enters the table with `monkeypatch.setitem(CLASS_TABLE, "hero", HERO)`. A test that looks at a refusal cuts the file's path off the message first: pytest's folder name holds the words of the test.
