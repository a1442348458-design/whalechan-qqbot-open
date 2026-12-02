"""TRPG 骰子引擎：表达式解析 + D&D/COC 检定（参考 nodice/dicepp 语法）。"""

import random
import re

# 骰子表达式：NdM[klK][+|-N]...（N 次数、M 面数、k 取高、l 取低）
_DIE_RE = re.compile(r"(?:(\d*)d(\d+)([kl]\d*)?|(\d+))", re.IGNORECASE)
_MOD_RE = re.compile(r"([+-])(\d+)")


def roll_dice(sides: int, count: int = 1) -> list[int]:
    """掷 count 个 sides 面骰，返回结果列表。"""
    return [random.randint(1, sides) for _ in range(max(1, count))]


def parse_roll(expression: str) -> tuple[str, int, list[int]]:
    """解析并掷一个骰子表达式。

    返回 ``(描述, 总和, 每个骰子的结果列表)``。
    支持：``3d6``、``d20``、``4d6k3``（取最高3个）、``2d10l1``（取最低1个）、``3d6+2``、``d100``。
    """
    expr = (expression or "").strip() or "d20"
    total = 0
    dice_results: list[int] = []
    desc_parts: list[str] = []

    for m in _DIE_RE.finditer(expr):
        if m.group(4) is not None:
            # 常量
            total += int(m.group(4))
            desc_parts.append(m.group(4))
            continue
        count = int(m.group(1)) if m.group(1) else 1
        sides = int(m.group(2))
        keep = m.group(3) or ""
        rolls = roll_dice(sides, count)
        dice_results.extend(rolls)
        if keep:
            mode = keep[0].lower()
            n = int(keep[1:]) if keep[1:] else 1
            n = min(n, len(rolls))
            kept = sorted(rolls, reverse=(mode == "k"))[:n]
            total += sum(kept)
            desc_parts.append(f"{count}d{sides}{keep}")
        else:
            total += sum(rolls)
            desc_parts.append(f"{count}d{sides}" if count != 1 else f"d{sides}")

    # 加减修饰
    for m in _MOD_RE.finditer(expr):
        val = int(m.group(2)) * (1 if m.group(1) == "+" else -1)
        total += val
        desc_parts.append(m.group(0))

    return "".join(desc_parts) if desc_parts else expr, total, dice_results


def roll_d20(modifier: int = 0) -> tuple[int, int]:
    """掷 d20 + 调整值，返回 (自然骰, 总和)。"""
    nat = random.randint(1, 20)
    return nat, nat + modifier


def roll_d100() -> int:
    """掷 d100（1-100）。"""
    return random.randint(1, 100)


def check_d20(dc: int, modifier: int = 0) -> dict:
    """D&D 技能/攻击检定：d20 + modifier vs DC。

    返回 dict：natural / total / dc / success / critical(20) / fumble(1)。
    """
    nat, total = roll_d20(modifier)
    return {
        "natural": nat,
        "total": total,
        "dc": dc,
        "success": total >= dc,
        "critical": nat == 20,
        "fumble": nat == 1,
    }


def check_coc(skill_value: int) -> dict:
    """COC 7e 技能检定：d100 vs 技能值。

    返回 dict：roll / skill / level（大成功/困难成功/成功/失败/大失败）。
    """
    roll = roll_d100()
    if roll <= max(1, skill_value // 5):
        level = "大成功"
    elif roll <= max(1, skill_value // 2):
        level = "困难成功"
    elif roll <= skill_value:
        level = "成功"
    elif roll >= 96:
        level = "大失败"
    else:
        level = "失败"
    return {"roll": roll, "skill": skill_value, "level": level, "success": roll <= skill_value}


# ═══════════════════════════════════════════════════════════════
# 规则引擎 lite：属性派生 / 统一检定 / 伤害与理智
# ═══════════════════════════════════════════════════════════════


def ability_modifier(score: int) -> int:
    """D&D 属性调整值：(属性-10)//2。"""
    return (int(score) - 10) // 2


def proficiency_bonus(level: int) -> int:
    """D&D 熟练加值：2 + (等级-1)//4。"""
    return 2 + (max(1, int(level)) - 1) // 4


def coc_derived(attrs: dict) -> dict:
    """COC 7e 派生数值：HP=(CON+SIZ)//10，MP=POW//5，SAN=POW。"""
    con = int(attrs.get("体质", 50))
    siz = int(attrs.get("体型", 50))
    pow_ = int(attrs.get("意志", 50))
    return {"hp": max(1, (con + siz) // 10), "mp": max(1, pow_ // 5), "san": pow_}


def dnd5e_derived(attrs: dict, level: int = 1) -> dict:
    """D&D 5e 派生数值：HP（按 d8 生命骰）、AC（10+敏捷）、熟练加值。"""
    dex = int(attrs.get("敏捷", 10))
    con = int(attrs.get("体质", 10))
    con_mod = ability_modifier(con)
    hp = max(1, 8 + con_mod + (max(1, level) - 1) * (5 + con_mod))
    return {"hp": hp, "ac": 10 + ability_modifier(dex), "prof": proficiency_bonus(level)}


def roll_initiative(dex_mod: int = 0) -> dict:
    """先攻：d20 + 敏捷调整值。"""
    nat = random.randint(1, 20)
    return {"natural": nat, "total": nat + int(dex_mod)}


def check_skill(system: str, target: int, modifier: int = 0) -> dict:
    """统一技能检定：COC 用 d100 对抗技能值，其余用 d20+调整值 对抗 DC。

    返回 dict：system / roll / target / success（COC 附 level；D&D 附 natural/critical/fumble）。
    """
    if system == "coc7e":
        res = check_coc(int(target))
        return {"system": "coc7e", "roll": res["roll"], "target": target, "level": res["level"], "success": res["success"]}
    res = check_d20(int(target), int(modifier))
    return {
        "system": system,
        "roll": res["total"],
        "natural": res["natural"],
        "target": target,
        "success": res["success"],
        "critical": res["critical"],
        "fumble": res["fumble"],
    }


# COC 理智损失表：成功损失 / 失败损失
SANITY_TABLE: dict[str, tuple[str, str]] = {
    "mild": ("1", "1d3"),        # 轻微（看到尸体、怪异现象）
    "moderate": ("1d3", "1d6"),  # 中度（遭遇超自然）
    "severe": ("1d6", "1d10"),   # 重度（直面神话生物）
    "extreme": ("1d10", "1d100"),  # 极端（目睹不可名状之物）
}


def sanity_loss(severity: str = "mild") -> dict:
    """COC 理智损失掷骰，返回 ``{expr, success_loss, fail_loss}``。"""
    success_expr, fail_expr = SANITY_TABLE.get(severity, SANITY_TABLE["mild"])
    return {"expr": f"{success_expr}/{fail_expr}", "success_loss": parse_roll(success_expr)[1], "fail_loss": parse_roll(fail_expr)[1]}


def apply_damage(current_hp: int, amount: int) -> dict:
    """扣血/回血（amount 为负即治疗），返回新 HP 与是否倒地。"""
    new_hp = int(current_hp) - int(amount)
    return {"hp": new_hp, "down": new_hp <= 0}
