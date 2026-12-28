#!/usr/bin/env python3
"""mocotch データ形式 v1 の検証スクリプト（Python 標準ライブラリのみ）。

使い方:
    python3 tools/validate.py [データのルート]   # 省略時は examples/

仕様: docs/mocotch-format.md
検証内容: 必須フィールド / 型 / 値の制約 / マップ寸法 / 参照整合性。
YAML は仕様で定めたサブセットのみを自前パーサで読む（外部依存なし）。
終了コード: 0 = OK, 1 = エラーあり。
"""
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- YAML subset parser
# 対応: マップ / リスト / ブロックスカラー(|) / フロー式([..], {..}) /
#       クォート文字列 / 数値 / 真偽値 / null / コメント。アンカー等は非対応。

class YamlError(Exception):
    pass


def _strip_inline_comment(text):
    in_s = in_d = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and i > 0 and text[i - 1] in " \t":
            return text[:i].rstrip()
    return text


def _logical_lines(raw_lines):
    """(indent, text, lineno, forced_value) の列を作る。ブロックスカラーはここで解決する。"""
    out = []
    i = 0
    while i < len(raw_lines):
        raw = raw_lines[i]
        lineno = i + 1
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        text = _strip_inline_comment(raw.strip())
        m = re.match(r"^(.*?):\s*\|[-+]?$", text)
        if m:
            # ブロックスカラー: 次行以降で indent が深い行を集める
            body = []
            j = i + 1
            while j < len(raw_lines):
                nxt = raw_lines[j]
                if nxt.strip() == "":
                    body.append("")
                    j += 1
                    continue
                nindent = len(nxt) - len(nxt.lstrip(" "))
                if nindent <= indent:
                    break
                body.append(nxt)
                j += 1
            while body and body[-1] == "":
                body.pop()
            nonblank = [b for b in body if b.strip()]
            base = min((len(b) - len(b.lstrip(" ")) for b in nonblank), default=indent + 2)
            value = "\n".join(b[base:] if b.strip() else "" for b in body) + "\n"
            out.append((indent, m.group(1) + ":", lineno, value))
            i = j
            continue
        out.append((indent, text, lineno, None))
        i += 1
    return out


def _split_flow(s):
    parts, depth, cur, in_s, in_d = [], 0, "", False, False
    for ch in s:
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        if not in_s and not in_d:
            if ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append(cur)
                cur = ""
                continue
        cur += ch
    if cur.strip():
        parts.append(cur)
    return [p.strip() for p in parts]


def _scalar(s):
    s = s.strip()
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [_scalar(p) for p in _split_flow(inner)] if inner else []
    if s.startswith("{") and s.endswith("}"):
        inner = s[1:-1].strip()
        d = {}
        if inner:
            for part in _split_flow(inner):
                k, _, v = part.partition(":")
                k = k.strip()
                if k in d:
                    raise YamlError(f"キーが重複しています: {k}")
                d[k] = _scalar(v)
        return d
    if s.startswith("'"):
        raise YamlError(f"シングルクォート文字列は使用できません（ダブルクォート \"...\" を使ってください）: {s}")
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return s[1:-1]
    if s[:1] in ("&", "*"):
        raise YamlError(f"アンカー/エイリアス（& / *）は使用できません: {s}")
    if s in ("true", "false"):
        return s == "true"
    if s.lower() in ("true", "false"):
        raise YamlError(f"真偽値は true / false（小文字）で書いてください: {s}")
    if s in ("null", "~", ""):
        return None
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    return s


_KEY_RE = re.compile(r"^[^:\[\]{},]+:(\s|$)")


class _Parser:
    def __init__(self, lines):
        self.lines = lines  # list of [indent, text, lineno, forced]

    def parse(self):
        if not self.lines:
            return None
        value, idx = self._block(0, self.lines[0][0])
        if idx != len(self.lines):
            raise YamlError(f"line {self.lines[idx][2]}: 解釈できない行があります: {self.lines[idx][1]}")
        return value

    def _block(self, idx, indent):
        text = self.lines[idx][1]
        if text == "-" or text.startswith("- "):
            return self._list(idx, indent)
        return self._map(idx, indent)

    def _map(self, idx, indent):
        result = {}
        while idx < len(self.lines):
            ind, text, lineno, forced = self.lines[idx]
            if ind != indent or text == "-" or text.startswith("- "):
                break
            key, sep, rest = text.partition(":")
            if not sep:
                raise YamlError(f"line {lineno}: 'key: value' 形式ではありません: {text}")
            key = key.strip()
            if key in result:
                raise YamlError(f"line {lineno}: キーが重複しています: {key}")
            rest = rest.strip()
            idx += 1
            if forced is not None:
                result[key] = forced
            elif rest:
                result[key] = _scalar(rest)
            elif idx < len(self.lines) and self.lines[idx][0] > indent:
                result[key], idx = self._block(idx, self.lines[idx][0])
            elif idx < len(self.lines) and self.lines[idx][0] == indent and (
                self.lines[idx][1] == "-" or self.lines[idx][1].startswith("- ")
            ):
                result[key], idx = self._list(idx, indent)
            else:
                result[key] = None
        return result, idx

    def _list(self, idx, indent):
        result = []
        while idx < len(self.lines):
            ind, text, lineno, _forced = self.lines[idx]
            if ind != indent or not (text == "-" or text.startswith("- ")):
                break
            content = text[1:].strip()
            if not content:
                idx += 1
                if idx < len(self.lines) and self.lines[idx][0] > indent:
                    value, idx = self._block(idx, self.lines[idx][0])
                    result.append(value)
                else:
                    result.append(None)
            elif _KEY_RE.match(content):
                # '- key: value' はマップの開始。行を書き換えて _map に任せる
                self.lines[idx] = [indent + 2, content, lineno, _forced]
                value, idx = self._map(idx, indent + 2)
                result.append(value)
            else:
                result.append(_scalar(content))
                idx += 1
        return result, idx


def load_yaml(path):
    text = Path(path).read_text(encoding="utf-8")
    lines = [list(t) for t in _logical_lines(text.splitlines())]
    return _Parser(lines).parse()


# ---------------------------------------------------------------- validation

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
FLAG_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
MAP_TYPES = {"dungeon", "town", "world"}
TILES = set("#.D")
DIRS = {"north", "south", "east", "west"}
SKILL_TYPES = {"fire", "ice", "thunder", "heal", "other"}
BULLET_TYPES = {"straight", "wave", "spiral", "random", "homing", "split"}
ITEM_TYPES = {"consumable", "weapon", "armor", "key"}
TRIGGER_TYPES = {"enter_map", "talk", "step"}
STEP_KEYS = {"dialogue", "set_flag", "clear_flag", "bgm", "give_item", "move_map"}

errors = []


def err(where, msg):
    errors.append(f"{where}: {msg}")


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def is_num(v):
    return (isinstance(v, (int, float)) and not isinstance(v, bool))


def check_pos(where, v):
    if not (isinstance(v, list) and len(v) == 2 and all(is_int(x) for x in v)):
        err(where, f"座標は [x, y]（整数2つ）が必要です: {v!r}")
        return None
    return v


def check_str(where, data, fields):
    if not isinstance(data, dict):
        return
    for f in fields:
        if f in data and not (isinstance(data[f], str) and data[f] != ""):
            err(where, f"'{f}' は空でない文字列が必要です: {data[f]!r}")


def require(where, data, fields):
    """fields: {name: predicate, description}"""
    ok = True
    if not isinstance(data, dict):
        err(where, "マップ（key: value の集まり）である必要があります")
        return False
    for name in fields:
        if name not in data:
            err(where, f"必須フィールド '{name}' がありません")
            ok = False
    return ok


def no_unknown(where, data, allowed):
    for k in data:
        if k not in allowed:
            err(where, f"未定義のフィールド '{k}' があります（v1 では使用できません）")


def stat_block(where, data, names):
    if not isinstance(data, dict):
        err(where, "ステータスはマップである必要があります")
        return
    for n in names:
        if n not in data:
            err(where, f"必須ステータス '{n}' がありません")
        elif not is_int(data[n]) or data[n] < 0:
            err(where, f"ステータス '{n}' は 0 以上の整数が必要です: {data[n]!r}")


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "examples")
    if not root.is_dir():
        print(f"エラー: ディレクトリがありません: {root}")
        return 1

    def load_dir(sub):
        out = {}
        d = root / sub
        if not d.is_dir():
            err(str(d), "ディレクトリがありません")
            return out
        for p in sorted(d.glob("*.yaml")):
            stem = p.stem
            if not ID_RE.match(stem):
                err(str(p), f"ファイル名（ID）は英小文字・数字・ハイフンにしてください: {stem}")
            try:
                out[stem] = load_yaml(p)
            except YamlError as e:
                err(str(p), f"YAML として読めません: {e}")
            except Exception as e:  # noqa: BLE001
                err(str(p), f"読み込み失敗: {e}")
        return out

    maps = load_dir("maps")
    characters = load_dir("characters")
    enemies = load_dir("enemies")
    events = load_dir("events")

    # items: items/items.yaml のリスト
    items = {}
    items_path = root / "items" / "items.yaml"
    if not items_path.is_file():
        err(str(items_path), "ファイルがありません")
    else:
        try:
            raw_items = load_yaml(items_path)
            if not isinstance(raw_items, list):
                err(str(items_path), "アイテムはリスト形式である必要があります")
            else:
                for entry in raw_items:
                    where = f"{items_path}#{entry.get('id', '?') if isinstance(entry, dict) else '?'}"
                    if not isinstance(entry, dict) or "id" not in entry:
                        err(where, "各アイテムに 'id' が必要です")
                        continue
                    if not isinstance(entry["id"], str):
                        err(where, f"id は文字列が必要です: {entry['id']!r}")
                        continue
                    if entry["id"] in items:
                        err(where, f"id '{entry['id']}' が重複しています")
                    items[entry["id"]] = entry
        except YamlError as e:
            err(str(items_path), f"YAML として読めません: {e}")

    # マップのタイル表（接続先など他マップの座標検証にも使う）
    map_rows = {}
    for mid, mp in maps.items():
        if isinstance(mp, dict) and isinstance(mp.get("map"), str):
            map_rows[mid] = mp["map"].rstrip("\n").split("\n")

    def check_pos_in_map(where, map_id, pos, label):
        """pos が map_id の範囲内で壁でないことを検証する。"""
        if pos is None:
            return
        rows = map_rows.get(map_id)
        if rows is None:
            return  # 参照先マップ自体のエラーは別途報告される
        x, y = pos
        if not (0 <= y < len(rows) and 0 <= x < len(rows[y])):
            err(where, f"{label} の座標 {pos} がマップ '{map_id}' の範囲外です")
        elif rows[y][x] == "#":
            err(where, f"{label} の座標 {pos} がマップ '{map_id}' の壁（#）の上です")

    # ---- items ----
    for iid, it in items.items():
        where = f"items/{iid}"
        if not isinstance(iid, str):
            err(where, f"id は文字列が必要です: {iid!r}")
        elif not ID_RE.match(iid):
            err(where, "id は英小文字・数字・ハイフンにしてください")
        if not require(where, it, ["name", "type", "price"]):
            continue
        check_str(where, it, ["name"])
        # type ごとに付けられる追加フィールドを限定する（key に attack 等は不可）
        extra_by_type = {"consumable": {"effect"}, "weapon": {"attack"},
                         "armor": {"defense"}, "key": set()}
        allowed = {"id", "name", "type", "price"} | extra_by_type.get(it.get("type"), {"effect", "attack", "defense"})
        no_unknown(where, it, allowed)
        if it["type"] not in ITEM_TYPES:
            err(where, f"type は {sorted(ITEM_TYPES)} のいずれかです: {it['type']!r}")
        if not is_int(it["price"]) or it["price"] < 0:
            err(where, f"price は 0 以上の整数が必要です: {it['price']!r}")
        if it["type"] == "consumable":
            eff = it.get("effect")
            if not isinstance(eff, dict) or not eff:
                err(where, "consumable には effect（例: { heal_hp: 30 }）が必要です")
            else:
                for k, v in eff.items():
                    if k not in ("heal_hp", "heal_mp"):
                        err(where, f"effect のキーは heal_hp / heal_mp のみです: {k}")
                    elif not is_int(v) or v <= 0:
                        err(where, f"effect.{k} は正の整数が必要です: {v!r}")
        if it["type"] == "weapon" and (not is_int(it.get("attack")) or it["attack"] <= 0):
            err(where, "weapon には正の整数の attack が必要です")
        if it["type"] == "armor" and (not is_int(it.get("defense")) or it["defense"] <= 0):
            err(where, "armor には正の整数の defense が必要です")

    # ---- characters ----
    for cid, ch in characters.items():
        where = f"characters/{cid}"
        if not require(where, ch, ["name", "class", "base_stats"]):
            continue
        no_unknown(where, ch, {"name", "class", "base_stats", "skills"})
        check_str(where, ch, ["name", "class"])
        if isinstance(ch["base_stats"], dict):
            no_unknown(f"{where}.base_stats", ch["base_stats"], {"hp", "mp", "attack", "defense", "speed"})
        stat_block(f"{where}.base_stats", ch["base_stats"], ["hp", "mp", "attack", "defense", "speed"])
        if isinstance(ch["base_stats"], dict) and is_int(ch["base_stats"].get("hp")) and ch["base_stats"]["hp"] < 1:
            err(where, "base_stats.hp は 1 以上が必要です")
        skills = ch.get("skills")
        if skills is not None and not isinstance(skills, list):
            err(where, f"'skills' はリストが必要です: {skills!r}")
            skills = []
        for sk in skills or []:
            sw = f"{where}.skills"
            if not require(sw, sk, ["name", "mp", "type", "power", "learn_level"]):
                continue
            no_unknown(sw, sk, {"name", "mp", "type", "power", "learn_level"})
            check_str(sw, sk, ["name"])
            if sk["type"] not in SKILL_TYPES:
                err(sw, f"skill type は {sorted(SKILL_TYPES)} のいずれかです: {sk['type']!r}")
            for f in ("mp", "power", "learn_level"):
                if not is_int(sk[f]) or sk[f] < 0:
                    err(sw, f"skill '{f}' は 0 以上の整数が必要です: {sk[f]!r}")

    # ---- enemies ----
    for eid, en in enemies.items():
        where = f"enemies/{eid}"
        if not require(where, en, ["name", "hp", "attack", "defense", "exp", "gold", "patterns"]):
            continue
        no_unknown(where, en, {"name", "hp", "attack", "defense", "speed", "exp", "gold", "patterns"})
        check_str(where, en, ["name"])
        if "speed" in en and (not is_int(en["speed"]) or en["speed"] < 0):
            err(where, f"speed は 0 以上の整数が必要です: {en['speed']!r}")
        stat_block(where, {k: en.get(k) for k in ("hp", "attack", "defense", "exp", "gold")},
                   ["hp", "attack", "defense", "exp", "gold"])
        if is_int(en.get("hp")) and en["hp"] < 1:
            err(where, "hp は 1 以上が必要です")
        pats = en["patterns"]
        if not isinstance(pats, list) or not pats:
            err(where, "patterns は1つ以上のリストが必要です")
            continue
        for pat in pats:
            pw = f"{where}.patterns"
            if not require(pw, pat, ["name", "bullets"]):
                continue
            no_unknown(pw, pat, {"name", "bullets"})
            check_str(pw, pat, ["name"])
            b = pat["bullets"]
            if not require(f"{pw}.bullets", b, ["type", "count", "speed", "duration"]):
                continue
            no_unknown(f"{pw}.bullets", b, {"type", "count", "speed", "duration"})
            if b["type"] not in BULLET_TYPES:
                err(pw, f"bullets.type は {sorted(BULLET_TYPES)} のいずれかです: {b['type']!r}")
            if not is_int(b["count"]) or b["count"] < 1:
                err(pw, f"bullets.count は 1 以上の整数が必要です: {b['count']!r}")
            if not is_num(b["speed"]) or b["speed"] <= 0:
                err(pw, f"bullets.speed は正の数が必要です: {b['speed']!r}")
            if not is_int(b["duration"]) or b["duration"] <= 0:
                err(pw, f"bullets.duration は正の整数（ミリ秒）が必要です: {b['duration']!r}")

    # ---- maps ----
    for mid, mp in maps.items():
        where = f"maps/{mid}"
        if not require(where, mp, ["name", "type", "size", "map"]):
            continue
        no_unknown(where, mp, {"name", "type", "bgm", "size", "start", "map", "objects"})
        check_str(where, mp, ["name", "bgm"])
        if mp["type"] not in MAP_TYPES:
            err(where, f"type は {sorted(MAP_TYPES)} のいずれかです: {mp['type']!r}")
        size = check_pos(f"{where}.size", mp["size"])
        rows = None
        if isinstance(mp["map"], str):
            rows = mp["map"].rstrip("\n").split("\n")
        else:
            err(where, "map はブロックスカラー（|）の文字列が必要です")
        if size and rows is not None:
            w, h = size
            if len(rows) != h:
                err(where, f"map の行数 {len(rows)} が size の高さ {h} と一致しません")
            for y, row in enumerate(rows):
                if len(row) != w:
                    err(where, f"map {y} 行目の長さ {len(row)} が size の幅 {w} と一致しません")
                bad = set(row) - TILES
                if bad:
                    err(where, f"map {y} 行目に未定義のタイル文字があります: {sorted(bad)}")
            def tile_at(pos):
                x, y = pos
                if rows and 0 <= y < len(rows) and 0 <= x < len(rows[y]):
                    return rows[y][x]
                return None
            def check_on_floor(label, pos):
                if pos is None:
                    return
                t = tile_at(pos)
                if t is None:
                    err(where, f"{label} の座標 {pos} がマップ範囲外です")
                elif t == "#":
                    err(where, f"{label} の座標 {pos} が壁（#）の上です")
            start = mp.get("start")
            if start is not None:
                if require(f"{where}.start", start, ["pos"]):
                    no_unknown(f"{where}.start", start, {"pos", "dir"})
                    check_on_floor("start", check_pos(f"{where}.start.pos", start["pos"]))
                    if "dir" in start and start["dir"] not in DIRS:
                        err(where, f"start.dir は {sorted(DIRS)} のいずれかです: {start['dir']!r}")
            objs = mp.get("objects")
            if objs is not None and not isinstance(objs, list):
                err(where, f"'objects' はリストが必要です: {objs!r}")
                objs = []
            for obj in objs or []:
                ow = f"{where}.objects"
                if not isinstance(obj, dict) or "type" not in obj:
                    err(ow, "各オブジェクトに type が必要です")
                    continue
                t = obj["type"]
                if t == "npc":
                    require(ow, obj, ["pos", "name", "dialogue"])
                    no_unknown(ow, obj, {"type", "pos", "name", "dialogue"})
                    check_str(ow, obj, ["name", "dialogue"])
                    check_on_floor("npc", check_pos(f"{ow}.pos", obj.get("pos")))
                elif t == "chest":
                    require(ow, obj, ["pos", "item"])
                    no_unknown(ow, obj, {"type", "pos", "item", "flag"})
                    check_on_floor("chest", check_pos(f"{ow}.pos", obj.get("pos")))
                    if obj.get("item") not in items:
                        err(ow, f"chest の item '{obj.get('item')}' が items にありません")
                    if "flag" in obj and (not isinstance(obj["flag"], str) or not FLAG_RE.match(obj["flag"])):
                        err(ow, f"chest の flag 名が不正です: {obj['flag']!r}")
                elif t == "enemy_zone":
                    require(ow, obj, ["area", "enemies", "rate"])
                    no_unknown(ow, obj, {"type", "area", "enemies", "rate"})
                    area = obj.get("area")
                    if isinstance(area, list) and len(area) == 2:
                        p1 = check_pos(f"{ow}.area[0]", area[0])
                        p2 = check_pos(f"{ow}.area[1]", area[1])
                        if p1 and p2:
                            if not (p1[0] <= p2[0] and p1[1] <= p2[1]):
                                err(ow, f"area は [左上, 右下] の順が必要です: {area}")
                            for p in (p1, p2):
                                if tile_at(p) is None:
                                    err(ow, f"area の座標 {p} がマップ範囲外です")
                    else:
                        err(ow, f"area は [[x1, y1], [x2, y2]] が必要です: {area!r}")
                    if not isinstance(obj.get("enemies"), list) or not obj["enemies"]:
                        err(ow, "enemy_zone.enemies は1つ以上のリストが必要です")
                    else:
                        for e in obj["enemies"]:
                            if e not in enemies:
                                err(ow, f"enemy_zone の敵 '{e}' が enemies にありません")
                    if not is_num(obj.get("rate")) or not (0 < obj["rate"] <= 1):
                        err(ow, f"rate は 0 より大きく 1 以下の数が必要です: {obj.get('rate')!r}")
                elif t == "stairs":
                    require(ow, obj, ["pos", "dest"])
                    no_unknown(ow, obj, {"type", "pos", "dest", "dest_pos"})
                    check_on_floor("stairs", check_pos(f"{ow}.pos", obj.get("pos")))
                    if obj.get("dest") not in maps:
                        err(ow, f"stairs の dest '{obj.get('dest')}' が maps にありません")
                    if "dest_pos" in obj:
                        dp = check_pos(f"{ow}.dest_pos", obj["dest_pos"])
                        check_pos_in_map(ow, obj.get("dest"), dp, "stairs.dest_pos")
                else:
                    err(ow, f"未定義のオブジェクト type です: {t!r}")

    # ---- events ----
    npc_names = {}
    for mid, mp in maps.items():
        if isinstance(mp, dict):
            objs = mp.get("objects")
            npc_names[mid] = {o.get("name") for o in (objs if isinstance(objs, list) else [])
                              if isinstance(o, dict) and o.get("type") == "npc"}
    for evid, ev in events.items():
        where = f"events/{evid}"
        if not require(where, ev, ["trigger", "sequence"]):
            continue
        no_unknown(where, ev, {"trigger", "condition", "once", "sequence"})
        trg = ev["trigger"]
        if require(f"{where}.trigger", trg, ["type", "map"]):
            # trigger の追加キーは種別ごとに限定する（enter_map に npc 等は不可）
            trg_allowed = {"type", "map"} | {"talk": {"npc"}, "step": {"pos"}}.get(trg.get("type"), set())
            no_unknown(f"{where}.trigger", trg, trg_allowed)
            check_str(f"{where}.trigger", trg, ["npc"])
            if trg["type"] not in TRIGGER_TYPES:
                err(where, f"trigger.type は {sorted(TRIGGER_TYPES)} のいずれかです: {trg['type']!r}")
            if trg["map"] not in maps:
                err(where, f"trigger.map '{trg['map']}' が maps にありません")
            if trg["type"] == "talk":
                if "npc" not in trg:
                    err(where, "trigger.type=talk には npc が必要です")
                elif trg["map"] in npc_names and trg["npc"] not in npc_names[trg["map"]]:
                    err(where, f"talk の npc '{trg['npc']}' がマップ '{trg['map']}' にいません")
            if trg["type"] == "step" and "pos" not in trg:
                err(where, "trigger.type=step には pos が必要です")
            if "pos" in trg:
                tp = check_pos(f"{where}.trigger.pos", trg["pos"])
                check_pos_in_map(where, trg.get("map"), tp, "trigger.pos")
        cond = ev.get("condition")
        if cond is not None:
            if require(f"{where}.condition", cond, ["flag", "is"]):
                no_unknown(f"{where}.condition", cond, {"flag", "is"})
                if not isinstance(cond["flag"], str) or not FLAG_RE.match(cond["flag"]):
                    err(where, f"condition.flag 名が不正です: {cond['flag']!r}")
                if not isinstance(cond["is"], bool):
                    err(where, f"condition.is は true/false が必要です: {cond['is']!r}")
        if "once" in ev and not isinstance(ev["once"], bool):
            err(where, f"once は true/false が必要です: {ev['once']!r}")
        seq = ev["sequence"]
        if not isinstance(seq, list) or not seq:
            err(where, "sequence は1つ以上のリストが必要です")
            continue
        for step in seq:
            sw = f"{where}.sequence"
            if not isinstance(step, dict) or len(step) != 1:
                err(sw, f"各ステップはキーが1つだけのマップにしてください: {step!r}")
                continue
            key, val = next(iter(step.items()))
            if key not in STEP_KEYS:
                err(sw, f"未定義のステップです: {key!r}（使えるのは {sorted(STEP_KEYS)}）")
            elif key == "dialogue":
                if require(f"{sw}.dialogue", val, ["speaker", "text"]):
                    no_unknown(f"{sw}.dialogue", val, {"speaker", "text"})
                    check_str(f"{sw}.dialogue", val, ["speaker", "text"])
            elif key in ("set_flag", "clear_flag"):
                if not isinstance(val, str) or not FLAG_RE.match(val):
                    err(sw, f"{key} の値は flag 名（英小文字・数字・_）が必要です: {val!r}")
            elif key == "bgm":
                if not isinstance(val, str) or not val:
                    err(sw, "bgm の値はファイル名（文字列）が必要です")
            elif key == "give_item":
                if val not in items:
                    err(sw, f"give_item の '{val}' が items にありません")
            elif key == "move_map":
                if require(f"{sw}.move_map", val, ["map", "pos"]):
                    no_unknown(f"{sw}.move_map", val, {"map", "pos"})
                    if val["map"] not in maps:
                        err(sw, f"move_map の map '{val['map']}' が maps にありません")
                    mpos = check_pos(f"{sw}.move_map.pos", val["pos"])
                    check_pos_in_map(sw, val.get("map"), mpos, "move_map.pos")

    counts = f"maps={len(maps)} characters={len(characters)} enemies={len(enemies)} items={len(items)} events={len(events)}"
    if errors:
        print(f"NG: {len(errors)} 件のエラー（{counts}）")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"OK: mocotch データ形式 v1 の検証に合格しました（{counts}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
