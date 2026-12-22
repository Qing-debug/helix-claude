"""Made-up classes for the profile tests (DES-B3 2.10): a Hero, whose moves and kit hold no word of Kanna's, and a kit
with one skill per entry of `NOT_BUILT`. Levels, orders and lengths are invented. A test that needs the Hero in
`CLASS_TABLE` uses `monkeypatch.setitem(CLASS_TABLE, "hero", HERO)`."""
from src.classes.classes import CharacterClass
from src.classes.kit import KitSkill, Role, SkillKind
from src.classes.moves import MoveNumber, MoveSet, SideKind, SideMove, UpKind, UpMove
from src.classes.table import ClassData


def _n(value: float) -> MoveNumber:
    return MoveNumber(value, "made up")


class _HeroCharacter(CharacterClass):
    movement_type = "double_jump"
    max_horizontal_traversal_dist = 30
    max_vertical_traversal_dist = 14


HERO_MOVES = MoveSet(
    from_level=1,
    side=SideMove(SideKind.AIR_JUMP, _n(30), _n(26), _n(34), _n(0.9), _n(3), rise_px=_n(6)),
    up=UpMove(UpKind.UP_JUMP, _n(14), _n(0.8), trigger="jump_up_jump"),
    down_teleport_px=_n(0),
    walk_px_per_s=_n(10),
)

HERO_KIT = (
    KitSkill("burning_soul_blade", "Burning Soul Blade", SkillKind.KEEP_UP, Role.SETUP, 10, 200, None, 120.0, 120.0,
             None, None, "R3b App. A", arrow="down", lives="placed"),
    KitSkill("spirit_blade", "Spirit Blade", SkillKind.KEEP_UP, Role.BUFF, 20, 30, None, 0.0, 200.0, None, None,
             "R3b App. A"),
    KitSkill("rising_rage", "Rising Rage", SkillKind.ATTACK, Role.AREA, 30, 140, None, 10.0, None, None, None,
             "R3b 1"),
    KitSkill("raging_blow", "Raging Blow", SkillKind.ATTACK, Role.FILLER, 100, 100, None, 0.0, None, None, None,
             "R3b 1"),
)

HERO = ClassData("hero", "Hero", _HeroCharacter, (HERO_MOVES,), HERO_KIT)

FILLER = KitSkill("filler", "Filler", SkillKind.ATTACK, Role.FILLER, 100, 1, None, 0.0, None, None, None, "made up")


def _row(id: str, order: int, kind: SkillKind = SkillKind.ATTACK, **special) -> KitSkill:
    duration = 30.0 if kind is SkillKind.KEEP_UP else None
    return KitSkill(id, id.replace("_", " ").title(), kind, Role.AREA, order, 1, None, 10.0, duration, None, None,
                    "made up", **special)


# the text of the entry of `NOT_BUILT` the row is for, and a row that this entry alone finds
EVERYTHING: tuple[tuple[str, KitSkill], ...] = (
    ("held attacks", _row("hurricane", 1, SkillKind.HOLD, hold_s=2.0)),
    ("skills that are switched on and off", _row("aura", 2, SkillKind.TOGGLE)),
    ("skill sequences", _row("combo", 3, SkillKind.SEQUENCE, steps=("filler",))),
    ("skills pressed more than once", _row("flurry", 4, presses=2)),
    ("a second press", _row("trap", 5, second_press_s=(0.5, 1.0))),
    ("an arrow pressed after the skill", _row("turn", 6, arrow="side", arrow_timing="after")),
    ("more than one placed at once", _row("portal", 7, SkillKind.KEEP_UP, lives="placed", max_active=3)),
    ("skills with charges", _row("volley", 8, charges=2, charge_refill_s=10.0)),
    ("a cooldown shared with other skills", _row("erda", 9, cooldown_group="erda")),
    ("skills used in the air", _row("dive", 10, ground="air")),
    ("skills that move the character", _row("dash", 11, moves_character=True)),
)
