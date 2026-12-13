# 天天看小說 (ttkan.co)
# group: 小说 书源
# bookSourceUrl: https://www.ttkan.co/
# 2026-12-13 新增：雲端被 gatekeeper 403 擋，待手機驗證後改 0.。
# 2026-12-13 修正：搜尋標題接受 h3/h2；gatekeeper 403 / 驗證頁改走後台 WebView，再不行彈驗證窗。
# 2026-12-13 v2：修目錄列表為空——_WV_WAIT_JS 驗證頁改回 null；目錄改直接取詳情頁 #chapters_list（完整 470 章），
#   章節網址由 page_direct 改寫為 /novel/pagea/{slug}_{N}.html；API 後援可解析 WebView 包在 <pre> 裡的 JSON；書名/作者 meta 改讀 property=。

# Subset of Legado rule evaluation used by translated book sources.
# Supports CSS/JSoup-style selectors, a small JSONPath subset, a small XPath
# subset, || / && / ##, {{ }} rule templates, and @put / @get.
# Legado JavaScript (<js>, @js:, java.*, method calls) is rejected.

import json
import re
from urllib.parse import quote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)
TOC_PAGE_LIMIT = 40
CONTENT_PAGE_LIMIT = 15
_MODES = {"text", "owntext", "textnodes", "html", "all"}
_ATTRS = {
    "href", "src", "content", "alt", "title", "id", "class", "name",
    "value", "action", "datetime", "onclick",
}


class Unsupported(Exception):
    pass


def _split_top(rule, sep):
    parts = []
    buf = []
    curly = 0
    paren = 0
    brack = 0
    quote = None
    i = 0
    n = len(rule)
    while i < n:
        if quote:
            buf.append(rule[i])
            if rule[i] == "\\" and i + 1 < n:
                buf.append(rule[i + 1])
                i += 2
                continue
            if rule[i] == quote:
                quote = None
            i += 1
            continue
        if rule.startswith("{{", i):
            curly += 1
            buf.append("{{")
            i += 2
            continue
        if rule.startswith("}}", i) and curly:
            curly -= 1
            buf.append("}}")
            i += 2
            continue
        ch = rule[i]
        if curly == 0 and ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if curly == 0 and ch == "(":
            paren += 1
        elif curly == 0 and ch == ")" and paren:
            paren -= 1
        elif curly == 0 and ch == "[":
            brack += 1
        elif curly == 0 and ch == "]" and brack:
            brack -= 1
        if curly == 0 and paren == 0 and brack == 0 and rule.startswith(sep, i):
            parts.append("".join(buf))
            buf = []
            i += len(sep)
            continue
        buf.append(ch)
        i += 1
    parts.append("".join(buf))
    return parts


def _string_concat(expr):
    """Translate a JS expression that is only quoted strings joined by +."""
    expr = expr.strip()
    if not expr or expr[0] not in ("'", '"'):
        return None
    parts = []
    i = 0
    n = len(expr)
    expect_string = True
    while i < n:
        while i < n and expr[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if not expect_string:
            if expr[i] != "+":
                return None
            i += 1
            expect_string = True
            continue
        if expr[i] not in ("'", '"'):
            return None
        quote = expr[i]
        i += 1
        buf = []
        closed = False
        while i < n:
            c = expr[i]
            if c == "\\":
                if i + 1 >= n:
                    return None
                nxt = expr[i + 1]
                buf.append({"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"'}.get(nxt, nxt))
                i += 2
                continue
            if c == quote:
                i += 1
                closed = True
                break
            buf.append(c)
            i += 1
        if not closed:
            return None
        parts.append("".join(buf))
        expect_string = False
    if expect_string or not parts:
        return None
    return "".join(parts)


def _js_forbidden(expr):
    body = _split_top(expr, "##")[0]
    stripped = re.sub(r":contains\([^)]*\)|:matchesOwn\([^)]*\)|:matches\([^)]*\)", "", body)
    markers = (
        "(", "?", "java.", "<js>", "</js>", "@js:", "function ", "cookie.",
        "source.", "encodeURI", ".replace(", ".match(", "=>",
    )
    if any(item in stripped for item in markers):
        return True
    if re.search(r"[*/]|[+\-]\s|\s[+\-]", stripped):
        return True
    return False


def _template_exprs(text):
    exprs = []
    i = 0
    while True:
        start = text.find("{{", i)
        if start < 0:
            break
        depth = 1
        j = start + 2
        while j < len(text) and depth:
            if text.startswith("{{", j):
                depth += 1
                j += 2
                continue
            if text.startswith("}}", j):
                depth -= 1
                if depth == 0:
                    exprs.append(text[start + 2:j])
                    i = j + 2
                    break
                j += 2
                continue
            j += 1
        else:
            break
    return exprs


def _is_mode(step):
    return step.lower() in _MODES


def _is_attr(step):
    name = step[4:] if step.startswith("abs:") else step
    if name.lower() in _ATTRS or name.startswith("data-"):
        return True
    return False


def _attr_name(step):
    return step[4:] if step.startswith("abs:") else step


def _split_steps(rule):
    prefix = ""
    for name in ("@css:", "@json:", "@xpath:", "@XPath:"):
        if rule.startswith(name):
            prefix = name
            rule = rule[len(name):]
            break
    parts = [part for part in rule.split("@") if part != ""]
    if prefix:
        if parts:
            parts[0] = prefix + parts[0]
        else:
            parts = [prefix]
    return parts


def _parse_step(step):
    raw = step
    if raw.startswith("@css:"):
        raw = raw[5:]
    slice_spec = None
    match = re.search(r"\[(-?\d*):(-?\d*)\]$", raw)
    if match and "=" not in match.group(0) and "!" not in match.group(0):
        slice_spec = (match.group(1), match.group(2))
        raw = raw[:match.start()]
    bracket = None
    match = re.search(r"\[(!?)([0-9,\-]+)\]$", raw)
    if match and re.fullmatch(r"[0-9,\-]+", match.group(2) or "0"):
        nums = [int(item) for item in match.group(2).split(",") if item != ""]
        bracket = (match.group(1) == "!", nums)
        raw = raw[:match.start()]
    exclude = False
    index = None
    match = re.search(r"!(-?\d+(?::-?\d+)*)$", raw)
    if match:
        exclude = True
        index = match.group(1)
        raw = raw[:match.start()]
    else:
        match = re.search(r"\.(-?\d+(?::-?\d+)*)$", raw)
        if match:
            index = match.group(1)
            raw = raw[:match.start()]
    return raw, index, bracket, exclude, slice_spec


def _expand_eq(body):
    if ":eq(" not in body:
        return [(body, None)]
    parts = []
    rest = body
    while ":eq(" in rest:
        match = re.search(r":eq\((-?\d+)\)", rest)
        if not match:
            break
        parts.append((rest[:match.start()].strip(), match.group(1)))
        rest = rest[match.end():].strip()
    if rest:
        parts.append((rest, None))
    return parts or [(body, None)]


def _apply_index(elements, index, bracket):
    if bracket:
        exclude, nums = bracket
        if exclude:
            banned = set()
            n = len(elements)
            for num in nums:
                banned.add(num if num >= 0 else n + num)
            elements = [el for i, el in enumerate(elements) if i not in banned]
        else:
            picked = []
            n = len(elements)
            for num in nums:
                pos = num if num >= 0 else n + num
                if 0 <= pos < n:
                    picked.append(elements[pos])
            elements = picked
    if index is None:
        return elements
    n = len(elements)

    def norm(value):
        return value if value >= 0 else n + value

    pieces = [int(item) for item in index.split(":") if item != ""]
    if len(pieces) == 1:
        pos = norm(pieces[0])
        return [elements[pos]] if 0 <= pos < n else []
    if len(pieces) == 2:
        start, end = norm(pieces[0]), norm(pieces[1])
        if start > end:
            start, end = end, start
        return [elements[i] for i in range(start, end + 1) if 0 <= i < n]
    out = []
    for piece in pieces:
        pos = norm(piece)
        if 0 <= pos < n:
            out.append(elements[pos])
    return out


def _select_text(node, text):
    hits = []
    elements = []
    if getattr(node, "name", None):
        elements.append(node)
    elements.extend(node.find_all(True))
    for el in elements:
        own = "".join(str(node_text) for node_text in el.find_all(string=True, recursive=False))
        if text and text in own:
            hits.append(el)
    return hits


def _quote_attr_values(css):
    def repl(match):
        name, op, value = match.group(1), match.group(2), match.group(3)
        if op == "~=":
            return match.group(0)
        if any(ch in value for ch in ":/ \t"):
            value = value.replace("\\", "\\\\").replace('"', '\\"')
            return '[%s%s"%s"]' % (name, op, value)
        return match.group(0)
    return re.sub(r"\[([\w:-]+)([*^$~|]?=)([^\]\"']+)\]", repl, css)


def _css_contains(css):
    def repl(match):
        inner = match.group(1).replace("\\", "\\\\").replace('"', '\\"')
        return ':-soup-contains("%s")' % inner
    return re.sub(r":contains\((.*?)\)", repl, css)


def _select_css(node, body):
    if body == "children":
        return [child for child in getattr(node, "children", []) if getattr(child, "name", None)]
    if body.startswith("text."):
        return _select_text(node, body[5:])
    regex_attr = re.fullmatch(r"(.*)\[([\w:-]+)~=([^\]]+)\]", body.strip())
    if regex_attr:
        prefix, attr, pattern = regex_attr.group(1).strip(), regex_attr.group(2), regex_attr.group(3)
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise Unsupported("attr regex %s" % exc)
        base = _select_css(node, prefix) if prefix else node.find_all(True)
        return [el for el in base if compiled.search(el.get(attr) or "")]
    if body.startswith("class."):
        classes = [item for item in body[6:].split() if item]
        css = "." + ".".join(classes) if classes else ""
    elif body.startswith("tag."):
        css = body[4:]
    elif body.startswith("id."):
        css = "#" + body[3:]
    else:
        css = body
    css = _quote_attr_values(_css_contains(css))
    if not css:
        return [node]
    try:
        return node.select(css)
    except Exception as exc:
        raise Unsupported("selector %s: %s" % (css, exc))


def _finish_index(current, index, bracket, exclude, slice_spec):
    if slice_spec is not None:
        start_text, end_text = slice_spec
        start = int(start_text) if start_text != "" else None
        end = int(end_text) if end_text != "" else None
        if end is not None:
            end = end + 1 if end >= 0 else end
        current = current[start:end]
    if exclude and index is not None:
        length = len(current)
        banned = set()
        for piece in index.split(":"):
            if piece == "":
                continue
            number = int(piece)
            banned.add(number if number >= 0 else length + number)
        return [el for pos, el in enumerate(current) if pos not in banned]
    return _apply_index(current, index, bracket)


def _step_nodes(nodes, step):
    body, index, bracket, exclude, slice_spec = _parse_step(step)
    out = []
    for node in nodes:
        current = [node]
        for sel, eq_index in _expand_eq(body):
            nxt = []
            for item in current:
                found = _select_css(item, sel) if sel else [item]
                if eq_index is not None:
                    found = _apply_index(found, eq_index, None)
                nxt.extend(found)
            current = nxt
        out.extend(_finish_index(current, index, bracket, exclude, slice_spec))
    return out


def _element_text(el):
    if not hasattr(el, "decode_contents"):
        return str(el).strip()
    raw = el.decode_contents()
    raw = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</p\s*>", "\n", raw)
    raw = re.sub(r"(?i)<script\b[^>]*>.*?</script>", "", raw, flags=re.S)
    raw = re.sub(r"(?i)<style\b[^>]*>.*?</style>", "", raw, flags=re.S)
    raw = re.sub(r"<[^>]+>", "", raw)
    import html as html_lib
    raw = html_lib.unescape(raw).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
    return "\n".join(line for line in lines if line)


def _nodes_text(nodes, mode, attr):
    values = []
    for node in nodes:
        if attr:
            if hasattr(node, "get") and node.get(attr):
                values.append(node.get(attr))
            continue
        if mode == "html":
            values.append(node.decode_contents() if hasattr(node, "decode_contents") else str(node))
        elif mode == "all":
            values.append(str(node))
        elif mode == "owntext":
            if hasattr(node, "find_all"):
                own = "".join(str(text) for text in node.find_all(string=True, recursive=False))
                values.append(own.strip())
        elif mode == "textnodes":
            parts = []
            if hasattr(node, "find_all"):
                for text in node.find_all(string=True):
                    if getattr(getattr(text, "parent", None), "name", None) in ("script", "style"):
                        continue
                    piece = str(text).strip()
                    if piece:
                        parts.append(piece)
            values.append("\n".join(parts))
        else:
            values.append(_element_text(node))
    return [value for value in values if value and str(value).strip()]


def _apply_selector(nodes, rule):
    steps = _split_steps(rule)
    current = list(nodes)
    mode = None
    attr = None
    for index, step in enumerate(steps):
        if _is_mode(step):
            mode = step.lower()
            continue
        if _is_attr(step) and index == len(steps) - 1:
            attr = _attr_name(step)
            continue
        current = _step_nodes(current, step)
    return current, mode, attr


def _json_tokens(path):
    raw = path.strip()
    if raw.startswith("@json:"):
        raw = raw[6:].strip()
    if raw.startswith("$"):
        raw = raw[1:]
    if raw.startswith("."):
        raw = raw[1:]
    tokens = []
    while raw:
        if raw.startswith(".."):
            raw = raw[2:]
            match = re.match(r"([A-Za-z0-9_\u0080-\uffff]+)", raw)
            if not match:
                raise Unsupported("json path %s" % path)
            tokens.append(("desc", match.group(1)))
            raw = raw[match.end():]
            continue
        if raw.startswith("."):
            raw = raw[1:]
            continue
        match = re.match(r"([A-Za-z0-9_\u0080-\uffff]+)", raw)
        if match:
            tokens.append(("key", match.group(1)))
            raw = raw[match.end():]
            continue
        match = re.match(r"\[(\*|\d+)\]", raw)
        if match:
            tokens.append(("index", match.group(1)))
            raw = raw[match.end():]
            continue
        raise Unsupported("json path %s" % path)
    return tokens


def _find_key(data, key):
    found = []
    if isinstance(data, dict):
        for name, value in data.items():
            if name == key:
                found.append(value)
            found.extend(_find_key(value, key))
    elif isinstance(data, list):
        for item in data:
            found.extend(_find_key(item, key))
    return found


def _json_values(data, path):
    path = path.strip()
    if re.fullmatch(r"[A-Za-z0-9_\u0080-\uffff]+", path):
        if isinstance(data, dict):
            return [data[path]] if path in data else []
        if isinstance(data, list):
            return [item[path] for item in data if isinstance(item, dict) and path in item]
        return []
    values = [data]
    for kind, val in _json_tokens(path):
        nxt = []
        for item in values:
            if kind == "key":
                if isinstance(item, dict) and val in item:
                    nxt.append(item[val])
                elif isinstance(item, list):
                    for child in item:
                        if isinstance(child, dict) and val in child:
                            nxt.append(child[val])
            elif kind == "index":
                if val == "*":
                    if isinstance(item, list):
                        nxt.extend(item)
                    elif isinstance(item, dict):
                        nxt.extend(item.values())
                elif isinstance(item, list):
                    pos = int(val)
                    if 0 <= pos < len(item):
                        nxt.append(item[pos])
            elif kind == "desc":
                nxt.extend(_find_key(item, val))
        values = nxt
    return values


def _json_string(values):
    parts = []
    for value in values:
        if value is None:
            continue
        if isinstance(value, (dict, list)):
            continue
        text = str(value).strip()
        if text:
            parts.append(text)
    return "\n".join(parts)


def _is_json_rule(rule):
    raw = rule.strip()
    if raw.startswith("@json:") or raw.startswith("$"):
        return True
    if re.fullmatch(r"[A-Za-z0-9_\u0080-\uffff]+(?:(?:\.[A-Za-z0-9_\u0080-\uffff]+)|(?:\[(?:\*|\d+)\]))+", raw):
        return True
    return False


def _is_xpath_rule(rule):
    raw = rule.strip()
    return raw.startswith("@XPath:") or raw.startswith("@xpath:") or raw.startswith("//") or raw.startswith(".//")


def _split_xpath_and(pred):
    parts = []
    buf = []
    quote = None
    i = 0
    while i < len(pred):
        ch = pred[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            i += 1
            continue
        if pred.startswith(" and ", i):
            parts.append("".join(buf).strip())
            buf = []
            i += 5
            continue
        buf.append(ch)
        i += 1
    if buf or parts:
        parts.append("".join(buf).strip())
    return [part for part in parts if part]


def _attr_value(el, name):
    value = el.get(name) or ""
    if isinstance(value, list):
        return " ".join(value)
    return str(value)


def _pred_ok(el, pred):
    pred = pred.strip()
    if re.fullmatch(r"\d+", pred):
        return True
    match = re.fullmatch(r"@([\w:-]+)\s*=\s*(?:'([^']*)'|\"([^\"]*)\")", pred)
    if match:
        expected = match.group(2) if match.group(2) is not None else match.group(3)
        return _attr_value(el, match.group(1)) == expected
    match = re.fullmatch(r"contains\(\s*@([\w:-]+)\s*,\s*(?:'([^']*)'|\"([^\"]*)\")\s*\)", pred)
    if match:
        expected = match.group(2) if match.group(2) is not None else match.group(3)
        return expected in _attr_value(el, match.group(1))
    match = re.fullmatch(r"contains\(\s*text\(\)\s*,\s*(?:'([^']*)'|\"([^\"]*)\")\s*\)", pred)
    if match:
        expected = match.group(1) if match.group(1) is not None else match.group(2)
        own = "".join(str(text) for text in el.find_all(string=True, recursive=False))
        return expected in own or expected in el.get_text()
    if re.fullmatch(r"[\w:-]+", pred):
        return el.find(pred, recursive=False) is not None
    raise Unsupported("xpath predicate %s" % pred)


def _parse_xpath(expr):
    raw = expr.strip()
    for prefix in ("@XPath:", "@xpath:"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):].strip()
    grouped = re.fullmatch(r"\((.+)\)\[(\d+)\]", raw)
    if grouped:
        return ("group", grouped.group(1), int(grouped.group(2)))
    if raw.startswith("."):
        raw = raw[1:]
    if "::" in raw:
        raise Unsupported("xpath axis")
    steps = []
    i = 0
    while i < len(raw):
        if raw.startswith("//text()", i) or raw.startswith("/text()", i):
            steps.append(("text",))
            i += 8 if raw.startswith("//text()", i) else 7
            continue
        if raw.startswith("//html()", i) or raw.startswith("/html()", i):
            steps.append(("html",))
            i += 8 if raw.startswith("//html()", i) else 7
            continue
        if raw.startswith("//@", i) or raw.startswith("/@", i) or raw.startswith("@", i):
            if raw.startswith("//@", i):
                i += 3
            elif raw.startswith("/@", i):
                i += 2
            else:
                i += 1
            match = re.match(r"([\w:-]+)", raw[i:])
            if not match:
                raise Unsupported("xpath attr")
            steps.append(("attr", match.group(1)))
            i += match.end()
            continue
        if raw.startswith("//", i):
            axis = "desc"
            i += 2
        elif raw.startswith("/", i):
            axis = "child"
            i += 1
        else:
            raise Unsupported("xpath %s" % raw[i:i + 24])
        match = re.match(r"(\*|[\w:-]+)", raw[i:])
        if not match:
            raise Unsupported("xpath %s" % raw[i:i + 24])
        name = match.group(1)
        i += match.end()
        preds = []
        while i < len(raw) and raw[i] == "[":
            end = raw.find("]", i)
            if end < 0:
                raise Unsupported("xpath bracket")
            preds.append(raw[i + 1:end])
            i = end + 1
        steps.append(("node", axis, name, preds))
    if not steps:
        raise Unsupported("empty xpath")
    return ("steps", steps)


def _xpath_step(node, axis, name, preds):
    if axis == "desc":
        found = node.find_all(True)
    elif axis == "child":
        found = [child for child in node.find_all(recursive=False) if getattr(child, "name", None)]
    else:
        raise Unsupported("xpath axis")
    if name != "*":
        found = [el for el in found if (el.name or "").lower() == name.lower()]
    position = None
    filters = []
    for pred in preds:
        pieces = _split_xpath_and(pred)
        numbers = [piece for piece in pieces if re.fullmatch(r"\d+", piece.strip())]
        rest = [piece for piece in pieces if piece not in numbers]
        if len(numbers) > 1:
            raise Unsupported("xpath position")
        if numbers:
            position = int(numbers[0])
        filters.extend(rest)
    matched = []
    for el in found:
        if all(_pred_ok(el, pred) for pred in filters):
            matched.append(el)
    if position is not None:
        if 1 <= position <= len(matched):
            return [matched[position - 1]]
        return []
    return matched


def _xpath_query(node, expr):
    parsed = _parse_xpath(expr)
    if parsed[0] == "group":
        nodes = _xpath_query(node, parsed[1])
        nodes = [item for item in nodes if hasattr(item, "find_all")]
        pos = parsed[2]
        return [nodes[pos - 1]] if 1 <= pos <= len(nodes) else []
    current = [node]
    for step in parsed[1]:
        if step[0] == "node":
            nxt = []
            for item in current:
                if hasattr(item, "find_all"):
                    nxt.extend(_xpath_step(item, step[1], step[2], step[3]))
            current = nxt
        elif step[0] == "text":
            texts = []
            for item in current:
                if not hasattr(item, "find_all"):
                    continue
                own = [str(text).strip() for text in item.find_all(string=True, recursive=False)]
                own = [text for text in own if text]
                texts.extend(own or ([item.get_text(" ", strip=True)] if item.get_text(strip=True) else []))
            return texts
        elif step[0] == "html":
            return [item.decode_contents() if hasattr(item, "decode_contents") else str(item) for item in current if hasattr(item, "find_all")]
        elif step[0] == "attr":
            return [item.get(step[1]) for item in current if hasattr(item, "get") and item.get(step[1])]
    return current


def _compile_regex(pattern):
    pattern = pattern.replace("{{chapter.title}}", "\x00").replace("{{title}}", "\x00")
    return re.compile(pattern, re.M)


def _apply_regex(text, pattern, repl):
    if text is None:
        text = ""
    compiled = _compile_regex(pattern)
    repl = re.sub(r"\$(\d+)", r"\\\1", repl or "")
    return compiled.sub(repl, text)


def _regex_pairs(parts):
    text_out = None
    return parts


def _apply_pairs(text, parts):
    index = 0
    while index < len(parts):
        pattern = parts[index]
        repl = parts[index + 1] if index + 1 < len(parts) else ""
        text = _apply_regex(text, pattern, repl if index + 1 < len(parts) else "")
        index += 2 if index + 1 < len(parts) else 1
    return text


def _join(values):
    return "\n".join(value.strip() for value in values if value and str(value).strip())


def eval_rule(rule, node, root, ctx):
    if rule is None:
        return ""
    rule = str(rule).strip()
    if not rule:
        return ""
    if any(marker in rule for marker in ("<js>", "</js>", "@js:", "java.")):
        raise Unsupported("Legado JS")
    if rule.startswith("@put:") or rule.startswith("@get:"):
        return _eval_atomic(rule, node, root, ctx)
    alts = _split_top(rule, "||")
    if len(alts) > 1:
        for alt in alts:
            value = eval_rule(alt.strip(), node, root, ctx)
            if value and str(value).strip():
                return value
        return ""
    parts = _split_top(rule, "&&")
    if len(parts) > 1:
        values = []
        for part in parts:
            value = eval_rule(part.strip(), node, root, ctx)
            if value and str(value).strip():
                values.append(str(value).strip())
        return "\n".join(values)
    pieces = _split_top(rule, "##")
    if len(pieces) > 1:
        body = pieces[0]
        text = eval_rule(body, node, root, ctx) if body.strip() else _element_text(node)
        return _apply_pairs(text or "", pieces[1:])
    return _eval_atomic(rule, node, root, ctx)


def _eval_atomic(rule, node, root, ctx):
    rule = rule.strip()
    if rule.startswith("@@"):
        return _eval_atomic(rule[2:], root, root, ctx)
    if rule.startswith("@") and not rule.startswith(("@css:", "@json:", "@xpath:", "@XPath:", "@put:", "@get:")):
        return _eval_atomic(rule[1:], node, root, ctx)
    if rule.startswith("@put:"):
        match = re.match(r"@put:\s*\{(.*)\}\s*$", rule, re.S)
        if not match:
            raise Unsupported("@put syntax")
        pairs = re.findall(r'([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"((?:\\.|[^"\\])*)"', match.group(1), re.S)
        if not pairs:
            raise Unsupported("@put has no entries")
        for key, value in pairs:
            ctx.setdefault("vars", {})[key] = eval_rule(value, node, root, ctx)
        return ""
    if rule.startswith("@get:"):
        match = re.match(r"@get:\s*\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\s*$", rule)
        if not match:
            raise Unsupported("@get syntax")
        return str(ctx.get("vars", {}).get(match.group(1), "") or "")
    if "{{" in rule:
        return _eval_template(rule, node, root, ctx)
    single = _single_brace(rule, node, ctx)
    if single is not None:
        return single
    if _is_xpath_rule(rule):
        base_node = node if hasattr(node, "find_all") else root
        return _join([str(item) for item in _xpath_query(base_node, rule) if not hasattr(item, "find_all")])
    if isinstance(node, (dict, list)) and (_is_json_rule(rule) or re.fullmatch(r"[A-Za-z0-9_\u0080-\uffff]+", rule.strip())):
        return _json_string(_json_values(node, rule[6:].strip() if rule.startswith("@json:") else rule))
    if _is_json_rule(rule):
        return ""
    host = node if hasattr(node, "select") else root
    nodes, mode, attr = _apply_selector([host], rule)
    return _join(_nodes_text(nodes, mode or "text", attr))


def _single_brace(rule, node, ctx):
    if "{{" in rule or not re.search(r"(?<!\{)\{", rule):
        return None

    def repl(match):
        inner = match.group(1).strip()
        if inner == "baseUrl":
            return str(ctx.get("base", "") or "")
        if inner in ("key", "page", "title"):
            return str(ctx.get(inner, "") or "")
        if inner.startswith("$"):
            data = node if isinstance(node, (dict, list)) else {}
            return _json_string(_json_values(data, inner))
        raise Unsupported("brace {%s}" % inner[:60])

    return re.sub(r"(?<!\{)\{([^{}]+)\}(?!\})", repl, rule)


def _eval_template(rule, node, root, ctx):
    pieces = _split_top(rule, "##")
    body = pieces[0]
    out = []
    cursor = 0
    for expr in _template_exprs(body):
        start = body.find("{{" + expr + "}}", cursor)
        out.append(body[cursor:start])
        out.append(_eval_expr(expr, node, root, ctx))
        cursor = start + len(expr) + 4
    out.append(body[cursor:])
    text = "".join(out)
    if len(pieces) > 1:
        text = _apply_pairs(text, pieces[1:])
    return text


def _eval_expr(expr, node, root, ctx):
    expr = expr.strip()
    literal = _string_concat(expr)
    if literal is not None:
        return literal
    if expr in ("baseUrl", "key", "page", "title", "chapter.title"):
        if expr == "chapter.title":
            key = "title"
        elif expr == "baseUrl":
            key = "base"
        else:
            key = expr
        return str(ctx.get(key, "") or "")
    if _js_forbidden(expr):
        raise Unsupported("JS expression: %s" % expr[:80])
    return str(eval_rule(expr, node, root, ctx) or "")


def eval_list(rule, node, root, ctx):
    rule = str(rule or "").strip()
    reverse = False
    if rule.startswith("-") and not rule.startswith("--"):
        reverse = True
        rule = rule[1:].strip()
    if not rule:
        return []
    alts = _split_top(rule, "||")
    if len(alts) > 1:
        for alt in alts:
            found = eval_list(alt.strip(), node, root, ctx)
            if found:
                return list(reversed(found)) if reverse else found
        return []
    pieces = _split_top(rule, "##")
    rule = pieces[0].strip()
    if "{{" in rule:
        return []
    if _is_xpath_rule(rule):
        base_node = node if hasattr(node, "find_all") else root
        found = [item for item in _xpath_query(base_node, rule) if hasattr(item, "find_all")]
        return list(reversed(found)) if reverse else found
    if isinstance(node, (dict, list)) or _is_json_rule(rule):
        data = node if isinstance(node, (dict, list)) else None
        if data is None:
            return []
        path = rule[6:].strip() if rule.startswith("@json:") else rule
        values = _json_values(data, path)
        found = []
        for value in values:
            if isinstance(value, list):
                found.extend(item for item in value if isinstance(item, (dict, list)))
            elif isinstance(value, dict):
                found.append(value)
        return list(reversed(found)) if reverse else found
    host = root if hasattr(root, "select") else node
    nodes, mode, attr = _apply_selector([host], rule)
    if mode or attr:
        return []
    return list(reversed(nodes)) if reverse else nodes


def eval_multi(rule, node, root, ctx):
    rule = str(rule or "").strip()
    if not rule:
        return []
    if "{{" in rule or "##" in rule or rule.startswith("@get") or rule.startswith("@put"):
        value = eval_rule(rule, node, root, ctx)
        return [value] if value else []
    alts = _split_top(rule, "||")
    if len(alts) > 1:
        for alt in alts:
            found = eval_multi(alt.strip(), node, root, ctx)
            if any(str(item).strip() for item in found):
                return found
        return []
    if _is_xpath_rule(rule):
        base_node = node if hasattr(node, "find_all") else root
        values = _xpath_query(base_node, rule)
        if values and not hasattr(values[0], "find_all"):
            return [str(item) for item in values if str(item).strip()]
        return [_element_text(item) for item in values if hasattr(item, "find_all")]
    if isinstance(node, (dict, list)) and (_is_json_rule(rule) or re.fullmatch(r"[A-Za-z0-9_\u0080-\uffff]+", rule)):
        text = _json_string(_json_values(node, rule[6:].strip() if rule.startswith("@json:") else rule))
        return [text] if text else []
    host = node if hasattr(node, "select") else root
    nodes, mode, attr = _apply_selector([host], rule)
    if attr:
        return [node_item.get(attr) for node_item in nodes if hasattr(node_item, "get") and node_item.get(attr)]
    return _nodes_text(nodes, mode or "text", None)


def _apply_replace_field(text, field):
    if not field:
        return text
    for line in str(field).splitlines():
        line = line.strip()
        if not line:
            continue
        for chunk in _split_top(line, "||"):
            chunk = chunk.strip()
            if not chunk:
                continue
            if chunk.startswith("##"):
                text = _apply_pairs(text, _split_top(chunk, "##")[1:])
            elif "##" in chunk:
                text = _apply_pairs(text, _split_top(chunk, "##")[1:])
            else:
                text = _apply_regex(text, chunk, "")
    return text


def validate_rule(rule):
    if rule is None:
        return
    rule = str(rule).strip()
    if not rule:
        return
    if any(marker in rule for marker in ("<js>", "</js>", "@js:", "java.")):
        raise Unsupported("Legado JS")
    if rule.startswith("@put:"):
        match = re.match(r"@put:\s*\{(.*)\}\s*$", rule, re.S)
        if not match:
            raise Unsupported("@put syntax")
        pairs = re.findall(r'([A-Za-z_][A-Za-z0-9_]*)\s*:\s*"((?:\\.|[^"\\])*)"', match.group(1), re.S)
        if not pairs:
            raise Unsupported("@put has no entries")
        for _key, value in pairs:
            validate_rule(value)
        return
    if rule.startswith("@get:"):
        if not re.match(r"@get:\s*\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\s*$", rule):
            raise Unsupported("@get syntax")
        return
    alts = _split_top(rule, "||")
    if len(alts) > 1:
        for alt in alts:
            validate_rule(alt.strip())
        return
    parts = _split_top(rule, "&&")
    if len(parts) > 1:
        for part in parts:
            validate_rule(part.strip())
        return
    pieces = _split_top(rule, "##")
    if len(pieces) > 1:
        if pieces[0].strip():
            validate_rule(pieces[0].strip())
        _apply_pairs("", pieces[1:])
        return
    _validate_atomic(rule)


def _validate_atomic(rule):
    if rule.startswith("@@"):
        return _validate_atomic(rule[2:])
    if rule.startswith("@") and not rule.startswith(("@css:", "@json:", "@xpath:", "@XPath:", "@put:", "@get:")):
        return _validate_atomic(rule[1:])
    if re.search(r"(?<!\{)\{", rule) and "{{" not in rule:
        for inner in re.findall(r"(?<!\{)\{([^{}]+)\}(?!\})", rule):
            inner = inner.strip()
            if inner in ("baseUrl", "key", "page", "title"):
                continue
            if inner.startswith("$"):
                _json_tokens(inner)
                continue
            raise Unsupported("brace {%s}" % inner[:60])
        return
    if "{{" in rule:
        for expr in _template_exprs(rule):
            if _string_concat(expr) is not None:
                continue
            if expr.strip() in ("baseUrl", "key", "page", "title", "chapter.title"):
                continue
            if _js_forbidden(expr):
                raise Unsupported("JS expression: %s" % expr.strip()[:80])
            validate_rule(expr.strip())
        pieces = _split_top(rule, "##")
        if len(pieces) > 1:
            _apply_pairs("", pieces[1:])
        return
    if _is_xpath_rule(rule):
        _parse_xpath(rule)
        return
    if _is_json_rule(rule) or re.fullmatch(r"[A-Za-z0-9_\u0080-\uffff]+", rule.strip()):
        if _is_json_rule(rule) or rule.strip().startswith("$") or rule.strip().startswith("@json:"):
            _json_tokens(rule[6:].strip() if rule.startswith("@json:") else rule)
        return
    steps = _split_steps(rule)
    import soupsieve
    for index, step in enumerate(steps):
        if _is_mode(step):
            continue
        if _is_attr(step) and index == len(steps) - 1:
            continue
        body, _index, _bracket, _exclude, _slice_spec = _parse_step(step)
        for sel, _eq in _expand_eq(body):
            _check_css(sel)


def _check_css(body):
    import soupsieve
    if not body or body.startswith("text.") or body == "children":
        return
    regex_attr = re.fullmatch(r"(.*)\[([\w:-]+)~=([^\]]+)\]", body.strip())
    if regex_attr:
        re.compile(regex_attr.group(3))
        if regex_attr.group(1).strip():
            _check_css(regex_attr.group(1).strip())
        return
    if body.startswith("class."):
        classes = [item for item in body[6:].split() if item]
        css = "." + ".".join(classes) if classes else ""
    elif body.startswith("tag."):
        css = body[4:]
    elif body.startswith("id."):
        css = "#" + body[3:]
    else:
        css = body
    css = _quote_attr_values(_css_contains(css))
    if not css:
        return
    try:
        soupsieve.compile(css)
    except Exception as exc:
        raise Unsupported("selector %s: %s" % (css, exc))


def _enc_key(key, charset):
    cs = charset or "utf-8"
    if cs.lower() in ("utf8", "utf-8"):
        cs = "utf-8"
    return quote_plus(key, encoding=cs)


def _apply_page_block(url, page):
    def repl(match):
        return match.group(1) if page > 1 else ""
    return re.sub(r"<,(.*?)>", repl, url, flags=re.S)


def resolve_search(source, query):
    spec = source["search"]
    charset = spec.get("charset")
    url = _apply_page_block(spec["url"], 1)
    url = url.replace("{{key}}", _enc_key(query, charset)).replace("{{page}}", "1")
    body = spec.get("body")
    if body:
        body = _apply_page_block(body, 1)
        body = body.replace("{{key}}", _enc_key(query, charset)).replace("{{page}}", "1")
    if not url.startswith("http://") and not url.startswith("https://"):
        base = source["site"]
        if url.startswith("/"):
            parsed = urlparse(base)
            base = "%s://%s/" % (parsed.scheme, parsed.netloc)
        elif not base.endswith("/"):
            base += "/"
        url = urljoin(base, url)
    return url, body


def _parse_doc(text):
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    return BeautifulSoup(text, "html.parser")


# ---- WebView / 驗證窗 後援（SJJ-dot-Reader master 既有 API）----
# master 提供：
#   WebViewClient.web_get(url, headers, javaScript, timeout) / web_post(url, postData, javaScript, timeout, encoding)
#   SessionManager.verification_activity_get(url, headers, html, encoding, verificationKey) / verification_activity_post(url, postData, verificationKey)
# 兩者都回傳 JSON 字串 {"url": ..., "html": ...}。WebView 與驗證窗共用全域 CookieManager。
# App 內建的 Cloudflare 自動降級只處理 403/503 的 HTML 驗證頁，不會處理
# gatekeeper 的 JSON 403 或 HTTP 200 的「載入中…」JS 驗證頁，所以這裡自行後援。
# 不在 App 內（本機測試）時 import 失敗，直接略過。

_WV_SESSION = requests.Session()

# 驗證頁還在時回 null：BackstageWebView 只把 evaluateJavascript 的 "null" 當成「再等 1 秒重試」
# （最多約 30 次）；回空字串 '' 會變成 '""'（非空白），被當成結果立刻回傳空 HTML，
# 等於完全沒等驗證頁跑完。真正的頁面才回 HTML。
_WV_WAIT_JS = (
    "(function(){"
    "var t=(document.title||'').replace(/^\\s+|\\s+$/g,'');"
    "var h=document.documentElement?document.documentElement.outerHTML:'';"
    "if(/^(just a moment|\\u8f09\\u5165\\u4e2d|\\u8bf7\\u7a0d\\u5019|\\u8acb\\u7a0d\\u5019|\\u6b63\\u5728\\u9a8c\\u8bc1\\u6d4f\\u89c8\\u5668|\\u6b63\\u5728\\u9a57\\u8b49\\u700f\\u89bd\\u5668)/i.test(t))return null;"
    "if(h.indexOf('__gatekeeper_challenge')>=0||h.indexOf('gatekeeperChallenge')>=0||h.indexOf('challenge_required')>=0)return null;"
    "if(h.indexOf('cf-turnstile-response')>=0&&h.indexOf('challenge-platform')>=0)return null;"
    "return h;})()"
)

_WV_READY_JS = (
    "(function(){"
    "var t=(document.title||'').replace(/^\\s+|\\s+$/g,'');"
    "var h=document.documentElement?document.documentElement.outerHTML:'';"
    "if(/^(just a moment|\\u8f09\\u5165\\u4e2d|\\u8bf7\\u7a0d\\u5019|\\u8acb\\u7a0d\\u5019|\\u6b63\\u5728\\u9a8c\\u8bc1\\u6d4f\\u89c8\\u5668|\\u6b63\\u5728\\u9a57\\u8b49\\u700f\\u89bd\\u5668)/i.test(t))return false;"
    "if(h.indexOf('__gatekeeper_challenge')>=0||h.indexOf('gatekeeperChallenge')>=0||h.indexOf('challenge_required')>=0)return false;"
    "if(h.indexOf('cf-turnstile-response')>=0&&h.indexOf('challenge-platform')>=0)return false;"
    "return true;})()"
)


def _wv_is_challenge(status, text):
    """回應是否為機器人驗證頁（gatekeeper JSON 403、Cloudflare、載入中 JS 驗證）。"""
    raw = text or ""
    low = raw[:200000].lower()
    if "challenge_required" in low or "__gatekeeper_challenge" in low:
        return True
    head = raw.lstrip()[:4000]
    if re.search(r"<title>\s*(載入中| just a moment|just a moment|请稍候|請稍候|正在验证浏览器|正在驗證瀏覽器)", head, re.I):
        return True
    if "gatekeeperchallenge" in low or "正在验证浏览器" in raw[:20000]:
        return True
        return True
    if status in (403, 503) and any(m in low for m in (
            "just a moment", "cf-challenge", "challenge-platform", "cf-turnstile",
            "checking your browser", "attention required")):
        return True
    return False


def _wv_sync_cookies(url):
    """把 WebView 全域 CookieManager 的 cookie 同步進本模組 Session。"""
    try:
        from android.webkit import CookieManager
        raw = CookieManager.getInstance().getCookie(url)
    except Exception:
        return 0
    if not raw:
        return 0
    host = urlparse(url).hostname or ""
    count = 0
    for part in raw.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            continue
        try:
            _WV_SESSION.cookies.set(name, value.strip(), domain=host)
            count += 1
        except Exception:
            pass
    return count


def _wv_parse_payload(raw):
    if not raw:
        return "", ""
    if not isinstance(raw, str):
        try:
            raw = str(raw)
        except Exception:
            return "", ""
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return str(data.get("url") or ""), str(data.get("html") or "")
    except Exception:
        pass
    return "", raw if raw.lstrip().startswith("<") else ""


def _wv_backstage(method, url, body=None):
    try:
        from WebViewClient import web_get, web_post
    except Exception:
        return "", ""
    try:
        if method == "POST":
            raw = web_post(url, body or "", _WV_WAIT_JS, 30000, "UTF-8")
        else:
            raw = web_get(url, {}, _WV_WAIT_JS, 30000)
    except BaseException as exc:
        if "ScriptAborted" in type(exc).__name__ or "Cancelled" in type(exc).__name__:
            raise
        return "", ""
    return _wv_parse_payload(raw)


_WV_VERIFIED_HOSTS = set()


def _wv_verification(method, url, body=None):
    """彈出可見驗證窗讓使用者完成驗證；同一網域一次搜尋流程中最多彈一次。"""
    host = urlparse(url).hostname or ""
    if host in _WV_VERIFIED_HOSTS:
        return "", ""
    _WV_VERIFIED_HOSTS.add(host)
    try:
        from SessionManager import verification_activity_get, verification_activity_post
    except Exception:
        return "", ""
    try:
        if method == "POST":
            raw = verification_activity_post(url, body or "", "")
        else:
            raw = verification_activity_get(url, {}, None, "utf-8", "")
    except BaseException as exc:
        if "ScriptAborted" in type(exc).__name__ or "Cancelled" in type(exc).__name__:
            raise
        return "", ""
    final, html = _wv_parse_payload(raw)
    _wv_sync_cookies(url)
    return final, html


def fetch(url, source, method="GET", body=None, charset=None, extra_headers=None):
    headers = {}
    headers.update(source.get("headers") or {})
    if extra_headers:
        headers.update({str(key): str(value) for key, value in extra_headers.items()})
    if not any(key.lower() == "user-agent" for key in headers):
        headers["User-Agent"] = DEFAULT_UA
    method = (method or "GET").upper()
    data = None
    if method == "POST":
        cs = charset or "utf-8"
        if cs.lower() == "utf8":
            cs = "utf-8"
        data = (body or "").encode(cs)
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    kwargs = {"headers": headers, "timeout": (8, 20), "allow_redirects": True}
    _wv_sync_cookies(url)
    response = None
    net_error = None
    try:
        try:
            response = _WV_SESSION.request(method, url, data=data, **kwargs)
        except requests.exceptions.SSLError:
            if not source.get("insecure"):
                raise
            import urllib3
            urllib3.disable_warnings()
            response = _WV_SESSION.request(method, url, data=data, verify=False, **kwargs)
    except requests.exceptions.RequestException as exc:
        net_error = exc

    if response is not None:
        if charset:
            response.encoding = charset
        elif not response.encoding or response.encoding.lower() == "iso-8859-1":
            response.encoding = response.apparent_encoding or "utf-8"
        text = response.text
        if not _wv_is_challenge(response.status_code, text):
            response.raise_for_status()
            return _parse_doc(text), response.url, text

    # 被驗證頁擋住（或連線失敗）：先用後台 WebView，再用可見驗證窗
    post_body = body if method == "POST" else None
    final, html = _wv_backstage(method, url, post_body)
    if html and not _wv_is_challenge(200, html):
        _wv_sync_cookies(final or url)
        return _parse_doc(html), (final or url), html

    final, html = _wv_verification(method, url, post_body)
    verified_html = html if html and not _wv_is_challenge(200, html) else ""
    if final or html:
        # 驗證後 cookie 已同步：用原本的請求方式重送一次（POST 搜尋尤其需要，
        # 因為驗證窗 loadInitial 會先 GET 一次同一網址，回傳的可能不是搜尋結果頁）
        _wv_sync_cookies(url)
        try:
            retry = _WV_SESSION.request(method, url, data=data, **kwargs)
            if charset:
                retry.encoding = charset
            elif not retry.encoding or retry.encoding.lower() == "iso-8859-1":
                retry.encoding = retry.apparent_encoding or "utf-8"
            retry_text = retry.text
            if retry.status_code < 400 and not _wv_is_challenge(retry.status_code, retry_text):
                return _parse_doc(retry_text), retry.url, retry_text
        except requests.exceptions.RequestException:
            pass
    if verified_html and (method != "POST" or _wv_post_echoed(verified_html, body)):
        return _parse_doc(verified_html), (final or url), verified_html
    if response is not None:
        response.raise_for_status()
        raise RuntimeError("站方驗證頁未能通過：%s" % url)
    raise net_error


def _wv_post_echoed(html, body):
    """POST 驗證窗回傳的頁面是否帶回了送出的關鍵字（避免把首頁誤當成搜尋結果）。"""
    if not body:
        return True
    from urllib.parse import parse_qs, unquote_plus
    try:
        fields = parse_qs(body, keep_blank_values=False)
    except Exception:
        return True
    keys = [v for name in ("searchkey", "keyword", "q", "searchword") for v in fields.get(name, [])]
    if not keys:
        return True
    text = html or ""
    for key in keys:
        key = unquote_plus(key).strip()
        if key and key in text:
            return True
    # 關鍵字可能被站方轉成繁/簡體而對不上；只要不是首頁、且頁面有書連結就接受
    title = re.search(r"<title>\s*([^<]*)", text, re.I)
    title = title.group(1).strip() if title else ""
    if title == "繁體小說" and "search();" in text:
        return False
    return "/novels/no" in text or "/novel/" in text

def abs_url(value, base):
    value = (value or "").strip()
    if not value or value.startswith("javascript:") or value.startswith("#"):
        return ""
    if value.startswith("data:"):
        return value
    if value.startswith("//"):
        return "https:" + value
    if value.startswith("http://") or value.startswith("https://"):
        return value
    return urljoin(base, value)


def _ctx(base, key="", page="1", title=""):
    return {"vars": {}, "base": base, "key": key, "page": page, "title": title}


def _apply_init(rule, node, root, ctx):
    if not rule or not str(rule).strip():
        return node
    rule = str(rule).strip()
    if rule.startswith("@put:"):
        eval_rule(rule, node, root, ctx)
        return node
    found = eval_list(rule, node, root, ctx)
    if found:
        return found[0]
    return node


def _chapters_from(source, doc, root, base, ctx):
    toc = source.get("ruleToc") or {}
    items = eval_list(toc.get("chapterList") or "", doc, root, ctx)
    chapters = []
    seen = set()
    for item in items:
        title = eval_rule(toc.get("chapterName") or "", item, root, ctx).strip()
        href = eval_rule(toc.get("chapterUrl") or "", item, root, ctx).strip()
        chapter_url = abs_url(href, base)
        if not chapter_url:
            continue
        if chapter_url in seen:
            continue
        seen.add(chapter_url)
        chapters.append({"title": title, "url": chapter_url})
    return chapters


def _collect_chapters(source, start, ctx):
    seen_pages = set()
    out = []
    seen_chapters = set()
    queue = [start]
    pages = 0
    def _page_num(u):
        nums = re.findall(r"(\d+)", urlparse(u).path)
        return int(nums[-1]) if nums else 0
    while queue and pages < TOC_PAGE_LIMIT:
        # Pagination links often list first pages plus the last page;
        # visit queued pages in numeric order so chapters stay ordered.
        if pages:
            queue.sort(key=_page_num)
        page = queue.pop(0)
        if not page or page in seen_pages:
            continue
        seen_pages.add(page)
        pages += 1
        doc, final, _text = fetch(page, source)
        root = doc
        page_ctx = _ctx(final)
        page_ctx["vars"] = dict(ctx.get("vars") or {})
        for chapter in _chapters_from(source, doc, root, final, page_ctx):
            if chapter["url"] in seen_chapters:
                continue
            seen_chapters.add(chapter["url"])
            out.append(chapter)
        nxt_rule = (source.get("ruleToc") or {}).get("nextTocUrl")
        if not nxt_rule:
            break
        for nxt in eval_multi(nxt_rule, doc, root, page_ctx):
            absolute = abs_url(str(nxt), final)
            if absolute and absolute not in seen_pages:
                queue.append(absolute)
    return out


def run_search(source, query):
    url, body = resolve_search(source, query)
    spec = source["search"]
    doc, final, _text = fetch(
        url, source, spec.get("method") or "GET", body, spec.get("charset"), spec.get("headers")
    )
    ctx = _ctx(final, key=query, page="1")
    root = doc
    items = eval_list((source.get("ruleSearch") or {}).get("bookList") or "", doc, root, ctx)
    rules = source.get("ruleSearch") or {}
    results = []
    for item in items:
        item_ctx = _ctx(final, key=query, page="1")
        title = eval_rule(rules.get("name") or "", item, root, item_ctx).strip()
        book_url = abs_url(eval_rule(rules.get("bookUrl") or "", item, root, item_ctx), final)
        if not book_url:
            continue
        author = eval_rule(rules.get("author") or "", item, root, item_ctx).strip()
        cover = abs_url(eval_rule(rules.get("coverUrl") or "", item, root, item_ctx), final)
        latest = eval_rule(rules.get("lastChapter") or "", item, root, item_ctx).strip()
        results.append({
            "bookTitle": title,
            "bookUrl": book_url,
            "bookAuthor": author,
            "bookCover": cover or None,
            "latestChapter": latest or None,
        })
    return results


def run_details(source, url, last_chapter_url=""):
    doc, final, _text = fetch(url, source)
    ctx = _ctx(final)
    root = doc
    info = source.get("ruleBookInfo") or {}
    node = _apply_init(info.get("init") or "", doc, root, ctx)
    title = eval_rule(info.get("name") or "", node, root, ctx).strip()
    author = eval_rule(info.get("author") or "", node, root, ctx).strip()
    cover = abs_url(eval_rule(info.get("coverUrl") or "", node, root, ctx), final)
    intro = eval_rule(info.get("intro") or "", node, root, ctx).strip()
    toc_url = ""
    if info.get("tocUrl"):
        toc_url = abs_url(eval_rule(info.get("tocUrl") or "", node, root, ctx), final)
    if toc_url:
        chapters = _collect_chapters(source, toc_url, ctx)
    else:
        chapters = _collect_chapters(source, final, ctx)
    return {
        "url": url,
        "title": title,
        "author": author,
        "cover": cover or None,
        "intro": intro,
        "chapterList": chapters,
    }


def run_content(source, url):
    rule = source.get("ruleContent") or {}
    seen = set()
    parts = []
    current = url
    pages = 0
    title = ""
    while current and current not in seen and pages < CONTENT_PAGE_LIMIT:
        seen.add(current)
        pages += 1
        doc, final, _text = fetch(current, source)
        root = doc
        ctx = _ctx(final, title=title)
        if rule.get("title"):
            title = eval_rule(rule.get("title") or "", doc, root, ctx).strip()
            ctx["title"] = title
        text = eval_rule(rule.get("content") or "", doc, root, ctx)
        if text and text.strip():
            parts.append(text.strip())
        nxt_rule = rule.get("nextContentUrl")
        current = ""
        if not nxt_rule:
            break
        for nxt in eval_multi(nxt_rule, doc, root, ctx):
            absolute = abs_url(str(nxt), final)
            if absolute and absolute not in seen:
                current = absolute
                break
    body = "\n".join(parts)
    body = _apply_replace_field(body, rule.get("replaceRegex") or "")
    return body.strip()

_SOURCE = json.loads(r"""{
  "name": "天天看小說",
  "group": "小说 书源",
  "bookSourceUrl": "https://www.ttkan.co/",
  "site": "https://www.ttkan.co/",
  "headers": {},
  "insecure": false,
  "search": {
    "url": "/novel/search?q={{key}}",
    "method": "GET",
    "body": null,
    "charset": null,
    "headers": {}
  },
  "ruleSearch": {
    "author": "li.1@text",
    "bookList": ".novel_cell",
    "bookUrl": "a.0@href",
    "coverUrl": "amp-img@src",
    "intro": "li.2@text##簡介：|简介：",
    "name": "h3@text||h2@text"
  },
  "ruleBookInfo": {
    "author": "[name$=author]@content",
    "coverUrl": "[property=\"og:image\"]@content",
    "intro": "[name$=description]@content",
    "kind": "[name~=category|status]@content",
    "lastChapter": "[name$=_chapter_name]@content",
    "name": "[name$=book_name]@content"
  },
  "ruleToc": {
    "chapterList": "$.items[*]",
    "chapterName": "$.chapter_name",
    "chapterUrl": "$.chapter_id"
  },
  "ruleContent": {
    "content": ".content@p@html"
  }
}""")


# ---- 天天看小說 (ttkan.co) 站點邏輯 ----
# 規則來源：yckceo 墨辰包「天天看书（优+++）」cn.ttkan.co 原始 Legado 規則，
# 原規則 tocUrl / chapterUrl 含 JS 被轉換器拒絕，這裡改用自訂 Python：
# 目錄走 /api/nq/amp_novel_chapters JSON，章節網址 /novel/pagea/{slug}_{chapter_id}.html。
# 2026-12-13 雲端實測：www/cn/tw 三個子網域皆回 403 gatekeeper challenge
# （機房 IP 被擋），手機網路需再驗證，故前綴先標 2.。

from urllib.parse import quote as _quote
from urllib.parse import parse_qs as _parse_qs, unquote as _unquote

_TTKAN_HOSTS = ("https://www.ttkan.co", "https://tw.ttkan.co", "https://cn.ttkan.co")
_TTKAN_MAIN = "https://www.ttkan.co"


def _ttkan_slug(url):
    url = url or ""
    match = re.search(r"/novel/chapters/([^/?#]+)", url)
    if match:
        return _unquote(match.group(1))
    match = re.search(r"[?&]novel_id=([^&#]+)", url)
    if match:
        return _unquote(match.group(1))
    match = re.search(r"/novel/pagea/([^/?#]+?)_\d+(?:_\d+)?\.html", url)
    if match:
        return _unquote(match.group(1))
    return ""


def _ttkan_search(query):
    last_error = None
    for host in _TTKAN_HOSTS:
        try:
            doc, final, _text = fetch(
                host + "/novel/search?q=" + _quote(query), _SOURCE)
        except Exception as exc:  # 403 等，換下一個子網域
            last_error = exc
            continue
        results = []
        cells = doc.select(".novel_cell") if hasattr(doc, "select") else []
        for cell in cells:
            link = cell.select_one("a[href]")
            title_node = cell.select_one("h3") or cell.select_one("h2")
            if not link or not title_node:
                continue
            lis = cell.select("li")
            author = lis[1].get_text(" ", strip=True) if len(lis) > 1 else ""
            cover_node = cell.select_one("amp-img[src], img[src]")
            results.append({
                "bookTitle": title_node.get_text(" ", strip=True),
                "bookUrl": abs_url(link.get("href", ""), final),
                "bookAuthor": author,
                "bookCover": abs_url(cover_node.get("src", ""), final) if cover_node else None,
                "latestChapter": None,
            })
        if results:
            return results
    if last_error is not None:
        raise last_error
    return []


def _ttkan_json(data, text):
    """API 回應轉 dict。直接請求時是 JSON；經後台 WebView 時 Chrome 會把 JSON
    包成 <html><body><pre>{...}</pre></body></html>，要從 <pre> 取回原文。"""
    if isinstance(data, dict):
        return data
    candidates = []
    if hasattr(data, "select_one"):
        pre = data.select_one("pre")
        if pre is not None:
            candidates.append(pre.get_text())
        body = data.body if getattr(data, "body", None) is not None else data
        candidates.append(body.get_text())
    candidates.append(text or "")
    for raw in candidates:
        raw = (raw or "").strip()
        start = raw.find("{")
        if start < 0:
            continue
        try:
            parsed = json.loads(raw[start:raw.rfind("}") + 1])
        except Exception:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _ttkan_chapter_url(slug, cid):
    return _TTKAN_MAIN + "/novel/pagea/%s_%s.html" % (slug, cid)


def _ttkan_chapters_from_page(doc, slug):
    """詳情頁 /novel/chapters/{slug} 伺服器端就輸出完整目錄：
    #chapters_list .chapter_cell a[href="/novel/user/page_direct?novel_id=..&page=N"]。
    page_direct 會轉址到 wa01.com（另一個 gatekeeper），所以章節網址改寫成
    同站的 /novel/pagea/{slug}_{N}.html（N 與 API 的 chapter_id 相同）。"""
    chapters = []
    if not hasattr(doc, "select"):
        return chapters
    # 前 24 章在 #chapters_list，其餘在 <details id="chapters_more"> 內的 #full_chapters
    links = doc.select(".chapters_frame .chapter_cell a[href]") or doc.select(".chapter_cell a[href]")
    if not links:
        links = doc.select('a[href*="page_direct"], a[href*="/novel/pagea/"]')
    seen = set()
    for link in links:
        href = link.get("href", "") or ""
        name = link.get_text(" ", strip=True) or (link.get("aria-label") or "").strip()
        if not name:
            continue
        cid = None
        m = re.search(r"[?&]page=(\d+)", href)
        if m:
            cid = m.group(1)
        else:
            m = re.search(r"/novel/pagea/[^/?#]+?_(\d+)(?:_\d+)?\.html", href)
            if m:
                cid = m.group(1)
        if cid is None or not slug:
            continue
        if cid in seen:
            continue
        seen.add(cid)
        chapters.append({"title": name, "url": _ttkan_chapter_url(slug, cid), "_cid": int(cid)})
    chapters.sort(key=lambda c: c["_cid"])
    for c in chapters:
        c.pop("_cid", None)
    return chapters


def _ttkan_chapters_from_api(slug):
    chapters = []
    for host in _TTKAN_HOSTS:
        for lang in ("tw", "cn"):
            api = (host + "/api/nq/amp_novel_chapters?language=" + lang
                   + "&novel_id=" + _quote(slug)
                   + "&__amp_source_origin=" + _quote(host, safe=""))
            try:
                data, _final, text = fetch(api, _SOURCE)
            except Exception:
                continue
            data = _ttkan_json(data, text)
            items = data.get("items") if isinstance(data, dict) else None
            if not items:
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("chapter_name") or "").strip()
                cid = item.get("chapter_id")
                if not name or cid is None:
                    continue
                chapters.append({"title": name, "url": _ttkan_chapter_url(slug, cid)})
            if chapters:
                return chapters
    return chapters


def _ttkan_details(url):
    slug = _ttkan_slug(url)
    detail_url = url
    if slug and "/novel/chapters/" not in (url or ""):
        detail_url = _TTKAN_MAIN + "/novel/chapters/" + _quote(slug)
    doc, final, _text = fetch(detail_url, _SOURCE)
    if not slug:
        slug = _ttkan_slug(final)

    def meta(suffix):
        if not hasattr(doc, "select_one"):
            return ""
        # 站方用 property="og:novel:book_name" / property="og:novel:author"，不是 name=
        node = (doc.select_one('[property$="%s"]' % suffix)
                or doc.select_one('[name$="%s"]' % suffix))
        return (node.get("content", "").strip() if node else "")

    title = meta("book_name")
    if not title and hasattr(doc, "select_one"):
        h1 = doc.select_one(".novel_info h1") or doc.select_one("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
    author = meta("author")
    intro = meta("description")
    cover_node = doc.select_one('[property="og:image"]') if hasattr(doc, "select_one") else None
    cover = abs_url(cover_node.get("content", ""), final) if cover_node else None

    # 先用詳情頁本身的完整目錄（同一次請求，不再多打 API）；沒有才退回 JSON API。
    chapters = _ttkan_chapters_from_page(doc, slug)
    if not chapters and slug:
        chapters = _ttkan_chapters_from_api(slug)
    return {
        "url": url,
        "title": title,
        "author": author,
        "cover": cover or None,
        "intro": intro,
        "chapterList": chapters,
    }


def _ttkan_normalize_content_url(url):
    """page_direct / wa01.com 章節網址一律改成 www.ttkan.co/novel/pagea/{slug}_{N}.html。"""
    url = url or ""
    m = re.search(r"/novel/user/page_direct\?([^#]*)", url)
    if m:
        q = _parse_qs(m.group(1))
        slug = (q.get("novel_id") or [""])[0]
        page = (q.get("page") or ["1"])[0]
        if slug and page.isdigit():
            return _ttkan_chapter_url(slug, page)
    m = re.search(r"^https?://(?:www\.)?wa01\.com(/novel/pagea/.*)$", url)
    if m:
        return _TTKAN_MAIN + m.group(1)
    return url


def _ttkan_content(url):
    doc, final, _text = fetch(_ttkan_normalize_content_url(url), _SOURCE)
    node = None
    if hasattr(doc, "select_one"):
        node = doc.select_one(".content") or doc.select_one("#content") \
            or doc.select_one("article")
    if node is None:
        return ""
    for junk in node.select("script, style, .ad_center_wrap, .mobadsq, amp-ad, ins"):
        junk.decompose()
    paragraphs = [p.get_text(" ", strip=True) for p in node.select("p")]
    paragraphs = [p for p in paragraphs if p]
    if paragraphs:
        return "\n".join(paragraphs)
    return node.get_text("\n", strip=True)


def getSiteUrl():
    return _SOURCE["site"]


def search(query):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    return _ttkan_search(query)


def getDetails(url, lastChapterUrl):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    return _ttkan_details(url)


def getChapterContent(url):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    return _ttkan_content(url)
