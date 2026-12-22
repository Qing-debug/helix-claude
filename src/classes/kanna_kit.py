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
