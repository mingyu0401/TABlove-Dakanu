"""把两队排位数据整理成提示词，交给 LLM 估算胜率。"""

TEAM_SIZE = 5

RULE = ("规则：只比较下面列出的玩家。如果上下两队已经分析出来的人数不对等，"
        "请去掉人数多的那队里数据最少、最不可靠的玩家，使两队人数相等后再比较。")
FORMAT = ("请按下面的格式回答，不要长篇大论：\n"
          "第一行：上方队伍胜率 XX% / 下方队伍胜率 YY%（两个数相加等于 100%）\n"
          "随后写 3 到 5 条判断依据，每条一行，以“· ”开头，总共不超过 200 字。")


def usable(row):
    """查询成功、有结果可用的行。"""
    return bool(row) and not row.get("error")


def _weakness(row):
    """排序用：值越小越应该先从人数多的一队里去掉。"""
    if row.get("no_ranked"):
        rank = 0  # 本赛季没有排位爆破数据
    elif row.get("note") or row.get("warning") or row.get("incomplete"):
        rank = 1  # 近似匹配、更新未完成或资料不完整
    else:
        rank = 2
    return (rank, row.get("rounds") or 0)


def balance(top, bottom):
    """只保留有效数据，并把人数多的一队削到和另一队一样多。

    返回 (上方名单, 下方名单, 被去掉的人)。
    """
    top = [row for row in top if usable(row)]
    bottom = [row for row in bottom if usable(row)]
    dropped = []
    while len(top) != len(bottom):
        pool, other = (top, bottom) if len(top) > len(bottom) else (bottom, top)
        if not other:
            break  # 另一队一个人都没有，继续削下去没有意义
        index = min(range(len(pool)), key=lambda i: _weakness(pool[i]))
        dropped.append(pool.pop(index))
    return top, bottom, dropped


def _line(index, row):
    headshot = row.get("headshot")
    win_rate = row.get("win_rate")
    parts = [f"{index}. {row.get('name') or '-'}",
             f"UID {row.get('uid') or '-'}",
             f"等级 {row.get('level') or '-'}",
             f"当前段位 {row.get('current_rank') or '-'}",
             f"最高段位 {row.get('best') or '-'}",
             f"KD {row.get('kd') if row.get('kd') is not None else '-'}",
             f"回合伤害 {row.get('round_damage') if row.get('round_damage') is not None else '-'}",
             f"爆头率 {f'{headshot}%' if headshot is not None else '-'}",
             f"场次 {row.get('rounds') if row.get('rounds') is not None else '-'}",
             f"胜率 {f'{win_rate}%' if win_rate is not None else '-'}",
             f"最常用英雄 {row.get('hero') or '-'}"]
    if row.get("privacy"):
        parts.append(f"开启了{row['privacy']}")
    if row.get("no_ranked"):
        parts.append("本赛季无排位爆破数据")
    if row.get("note"):
        parts.append(f"（{row['note']}）")
    return "｜".join(parts)


def _team_text(title, rows):
    if not rows:
        return f"{title}：没有可用的玩家数据。"
    lines = [f"{title}（{len(rows)} 人）："]
    lines.extend(_line(index, row) for index, row in enumerate(rows, start=1))
    return "\n".join(lines)


def build_prompt(top, bottom, dropped=()):
    """拼出给 LLM 的完整提问。"""
    note = ""
    if dropped:
        names = "、".join(row.get("name") or "-" for row in dropped)
        note = f"\n（已按规则去掉数据不完整的 {len(dropped)} 人：{names}）"
    return "\n".join([
        "你是《卡拉彼丘》排位爆破的赛前分析师。下面是一局对战结算里上下两队玩家"
        "本赛季的排位爆破数据。",
        _team_text("上方队伍", top),
        _team_text("下方队伍", bottom),
        RULE + note,
        "请综合考虑段位、KD、回合伤害、爆头率、场次、胜率、常用英雄熟练度和隐私保护，"
        "判断哪一边更可能赢下这局。",
        FORMAT,
    ])


def prepare(top, bottom):
    """平衡两队人数，返回 (提示词, 说明文字)。人数不够时抛 RuntimeError。"""
    balanced_top, balanced_bottom, dropped = balance(top, bottom)
    if not balanced_top or not balanced_bottom:
        raise RuntimeError("两队都至少要有 1 名查询成功的玩家才能分析胜率")
    summary = f"上方 {len(balanced_top)} 人 · 下方 {len(balanced_bottom)} 人"
    if dropped:
        names = "、".join(row.get("name") or "-" for row in dropped)
        summary += f"（已去掉 {names}）"
    return build_prompt(balanced_top, balanced_bottom, dropped), summary


def analyze(top, bottom):
    """整理数据并调用 LLM，返回 (回答文本, 说明文字)。"""
    import llm_ocr

    prompt, summary = prepare(top, bottom)
    return llm_ocr.complete(prompt), summary
