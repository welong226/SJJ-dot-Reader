# 繁體小說 (novels.com.tw)
# group: 小说 书源
# bookSourceUrl: https://www.novels.com.tw/
# 2026-12-13 新增：雲端被 Cloudflare 403 擋，待手機驗證後改 0.。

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
# 等於完全沒等載入中/驗證頁跑完。真正的頁面才回 HTML。
_WV_WAIT_JS = (
    "(function(){"
    "var t=(document.title||'').replace(/^\\s+|\\s+$/g,'');"
    "var h=document.documentElement?document.documentElement.outerHTML:'';"
    "if(/^(just a moment|\\u8f09\\u5165\\u4e2d|\\u8bf7\\u7a0d\\u5019|\\u8acb\\u7a0d\\u5019)/i.test(t))return null;"
    "if(h.indexOf('challenge_required')>=0&&h.indexOf('__gatekeeper_challenge')>=0)return null;"
    "if(h.indexOf('cf-turnstile-response')>=0&&h.indexOf('challenge-platform')>=0)return null;"
    "return h;})()"
)

_WV_READY_JS = (
    "(function(){"
    "var t=(document.title||'').replace(/^\\s+|\\s+$/g,'');"
    "var h=document.documentElement?document.documentElement.outerHTML:'';"
    "if(/^(just a moment|\\u8f09\\u5165\\u4e2d|\\u8bf7\\u7a0d\\u5019|\\u8acb\\u7a0d\\u5019)/i.test(t))return false;"
    "if(h.indexOf('challenge_required')>=0&&h.indexOf('__gatekeeper_challenge')>=0)return false;"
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
    if re.search(r"<title>\s*(載入中| just a moment|just a moment|请稍候|請稍候)", head, re.I):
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
    backstage_html = ""
    backstage_final = ""
    if method == "POST" and _wv_warmup(url):
        # 先用 GET 讓「載入中…」/驗證頁在全域 CookieManager 設好 cookie，
        # 之後 POST 就不會再被 JS 驗證頁吃掉（POST 被 reload 後 body 會遺失）。
        _wv_sync_cookies(url)
        try:
            retry = _WV_SESSION.request(method, url, data=data, **kwargs)
            if charset:
                retry.encoding = charset
            elif not retry.encoding or retry.encoding.lower() == "iso-8859-1":
                retry.encoding = retry.apparent_encoding or "utf-8"
            if retry.status_code < 400 and not _wv_is_challenge(retry.status_code, retry.text):
                return _parse_doc(retry.text), retry.url, retry.text
        except requests.exceptions.RequestException:
            pass
    final, html = _wv_backstage(method, url, post_body)
    if html and not _wv_is_challenge(200, html):
        _wv_sync_cookies(final or url)
        if method != "POST" or _wv_post_echoed(html, body):
            return _parse_doc(html), (final or url), html
        backstage_html, backstage_final = html, (final or url)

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
    if backstage_html:
        return _parse_doc(backstage_html), backstage_final, backstage_html
    if response is not None:
        response.raise_for_status()
        raise RuntimeError("站方驗證頁未能通過：%s" % url)
    raise net_error


_WV_WARMED = set()


def _wv_warmup(url):
    """同一網域每次搜尋只暖機一次：後台 WebView GET 首頁，等載入中/驗證頁跑完。回傳是否真的有取得頁面。"""
    parsed = urlparse(url)
    host = parsed.hostname or ""
    if not host or host in _WV_WARMED:
        return False
    _WV_WARMED.add(host)
    home = "%s://%s/" % (parsed.scheme, parsed.netloc)
    final, html = _wv_backstage("GET", home)
    if html and not _wv_is_challenge(200, html):
        _wv_sync_cookies(home)
        return True
    return False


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
        if key and any(v in text for v in (key, _novels_t2s(key), _novels_s2t(key))):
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
  "name": "繁體小說",
  "group": "小说 书源",
  "bookSourceUrl": "https://www.novels.com.tw/",
  "site": "https://www.novels.com.tw/",
  "headers": {},
  "insecure": false,
  "search": {
    "url": "/search.php?searchkey={{key}}",
    "method": "GET",
    "body": null,
    "charset": null,
    "headers": {}
  },
  "ruleSearch": {
    "author": "",
    "bookList": "a[href*=\"/novels/no\"]",
    "bookUrl": "href",
    "coverUrl": "",
    "name": "text"
  },
  "ruleBookInfo": {
    "author": "[property=\"og:novel:author\"]@content",
    "coverUrl": "[property=\"og:image\"]@content",
    "intro": "[property=\"og:description\"]@content",
    "name": "[property=\"og:novel:book_name\"]@content"
  },
  "ruleToc": {
    "chapterList": "#catalog .chapters a",
    "chapterName": "text",
    "chapterUrl": "href"
  },
  "ruleContent": {
    "content": "#chapter-content@html",
    "nextContentUrl": "a#next_url@data-real-href"
  }
}""")


# ---- 繁體小說 (novels.com.tw) 站點邏輯 ----
# 結構依據公開 adapter（nanachi1212/novelDownloader sites/novels_com_tw.py，
# 2026-12-13 查核）：目錄 #catalog .chapters a、章節 /novels/no{64hex}/\d+.html、
# 正文 window.encryptedContent 以 AES-128-CBC 加密（key 為站方公開 reader JS
# 內的 WZc0cbzgY3lhz3X6、零 IV、雙層 PKCS7 padding），App 已內建 pycryptodome。
# 搜尋端點雲端無法驗證（Cloudflare 403 擋機房 IP），故依序嘗試 shipsay
# 常見搜尋格式，結果頁以 /novels/no... 書籍連結通用解析。手機需再驗證，前綴先標 2.。

import base64 as _base64
from urllib.parse import quote as _quote

_NOVELS_BASE = "https://www.novels.com.tw"
_NOVELS_BOOK_RE = re.compile(r"/novels/(no[0-9a-z]+)/?$", re.I)
_NOVELS_CHAPTER_RE = re.compile(r"^/novels/no[0-9a-z]+/\d+(?:_\d+)?\.html$", re.I)
_NOVELS_ENCRYPTED_RE = re.compile(
    r'window\.encryptedContent\s*=\s*("(?:\\.|[^"\\])*")', re.S)
_NOVELS_KEY = b"WZc0cbzgY3lhz3X6"


def _novels_decrypt(html):
    match = _NOVELS_ENCRYPTED_RE.search(html or "")
    if not match:
        return ""
    try:
        from Crypto.Cipher import AES
        ciphertext = _base64.b64decode(json.loads(match.group(1)), validate=True)
        padded = AES.new(_NOVELS_KEY, AES.MODE_CBC, bytes(16)).decrypt(ciphertext)
        if padded and 1 <= padded[-1] <= 16:
            pad = padded[-1]
            if padded.endswith(bytes([pad]) * pad):
                padded = padded[:-pad]
        if padded and 1 <= padded[-1] <= 16:
            pad = padded[-1]
            if padded.endswith(bytes([pad]) * pad):
                padded = padded[:-pad]
        return padded.decode("utf-8", "replace")
    except Exception:
        return ""


_ZH_S = "皑蔼碍爱翱袄奥坝罢摆败颁办绊帮绑镑谤剥饱宝报鲍辈贝钡狈备惫绷笔毕毙闭边编贬变辩辫鳖瘪濒滨宾摈饼拨钵铂驳卜补参蚕残惭惨灿苍舱仓沧厕侧册测层诧搀掺蝉馋谗缠铲产阐颤场尝长偿肠厂畅钞车彻尘陈衬撑称惩诚骋痴迟驰耻齿炽冲虫宠畴踌筹绸丑橱厨锄雏础储触处传疮闯创锤纯绰辞词赐聪葱囱从丛凑窜错达带贷担单郸掸胆惮诞弹当挡党荡档捣岛祷导盗灯邓敌涤递缔点垫电淀钓调迭谍叠钉顶锭订东动栋冻斗犊独读赌镀锻断缎兑队对吨顿钝夺鹅额讹恶饿儿尔饵贰发罚阀珐矾钒烦范贩饭访纺飞废费纷坟奋愤粪丰枫锋风疯冯缝讽凤肤辐抚辅赋复负讣妇缚该钙盖干赶秆赣冈刚钢纲岗皋镐搁鸽阁铬个给龚宫巩贡钩沟构购够蛊顾剐关观馆惯贯广规硅归龟闺轨诡柜贵刽辊滚锅国过骇韩汉阂鹤贺横轰鸿红后壶护沪户哗华画划话怀坏欢环还缓换唤痪焕涣黄谎挥辉毁贿秽会烩汇讳诲绘荤浑伙获货祸击机积饥讥鸡绩缉极辑级挤几蓟剂济计记际继纪夹荚颊贾钾价驾歼监坚笺间艰缄茧检碱硷拣捡简俭减荐槛鉴践贱见键舰剑饯渐溅涧浆蒋桨奖讲酱胶浇骄娇搅铰矫侥脚饺缴绞轿较秸阶节茎惊经颈静镜径痉竞净纠厩旧驹举据锯惧剧鹃绢杰洁结诫届紧锦仅谨进晋烬尽劲荆觉决诀绝钧军骏开凯颗壳课垦恳抠库裤夸块侩宽矿旷况亏岿窥馈溃扩阔蜡腊莱来赖蓝栏拦篮阑兰澜谰揽览懒缆烂滥捞劳涝乐镭垒类泪篱离里鲤礼丽厉励砾历沥隶俩联莲连镰怜涟帘敛脸链恋炼练粮凉两辆谅疗辽镣猎临邻鳞凛赁龄铃凌灵岭领馏刘龙聋咙笼垄拢陇楼娄搂篓芦卢颅庐炉掳卤虏鲁赂禄录陆驴吕铝侣屡缕虑滤绿峦挛孪滦乱抡轮伦仑沦纶论萝罗逻锣箩骡骆络妈玛码蚂马骂吗买麦卖迈脉瞒馒蛮满谩猫锚铆贸么霉没镁门闷们锰梦谜弥觅绵缅庙灭悯闽鸣铭谬谋亩钠纳难挠脑恼闹馁腻撵捻酿鸟聂啮镊镍柠狞宁拧泞钮纽脓浓农疟诺欧鸥殴呕沤盘庞国爱赔喷鹏骗飘频贫苹凭评泼颇扑铺朴谱脐齐骑岂启气弃讫牵扦钎铅迁签谦钱钳潜浅谴堑枪呛墙蔷强抢锹桥乔侨翘窍窃钦亲轻氢倾顷请庆琼穷趋区躯驱龋颧权劝却鹊让饶扰绕热韧认纫荣绒软锐闰润洒萨鳃赛伞丧骚扫涩杀纱筛晒闪陕赡缮伤赏烧绍赊摄慑设绅审婶肾渗声绳胜圣师狮湿诗尸时蚀实识驶势释饰视试寿兽枢输书赎属术树竖数帅双谁税顺说硕烁丝饲耸怂颂讼诵擞苏诉肃虽绥岁孙损笋缩琐锁獭挞抬摊贪瘫滩坛谭谈叹汤烫涛绦腾誊锑题体屉条贴铁厅听烃铜统头图涂团颓蜕脱鸵驮驼椭洼袜弯湾顽万网韦违围为潍维苇伟伪纬谓卫温闻纹稳问瓮挝蜗涡窝呜钨乌诬无芜吴坞雾务误锡牺袭习铣戏细虾辖峡侠狭厦锨鲜纤咸贤衔闲显险现献县馅羡宪线厢镶乡详响项萧销晓啸蝎协挟携胁谐写泻谢锌衅兴汹锈绣虚嘘须许绪续轩悬选癣绚学勋询寻驯训讯逊压鸦鸭哑亚讶阉烟盐严颜阎艳厌砚彦谚验鸯杨扬疡阳痒养样瑶摇尧遥窑谣药爷页业叶医铱颐遗仪彝蚁艺亿忆义诣议谊译异绎荫阴银饮樱婴鹰应缨莹萤营荧蝇颖哟拥佣痈踊咏涌优忧邮铀犹游诱舆鱼渔娱与屿语吁御狱誉预驭鸳渊辕园员圆缘远愿约跃钥岳粤悦阅云郧匀陨运蕴酝晕韵杂灾载攒暂赞赃脏凿枣灶责择则泽贼赠扎札轧铡闸诈斋债毡盏斩辗崭栈战绽张涨帐账胀赵蛰辙锗这贞针侦诊镇阵挣睁狰帧郑证织职执纸挚掷帜质钟终种肿众诌轴皱昼骤猪诸诛烛瞩嘱贮铸筑驻专砖转赚桩庄装妆壮状锥赘坠缀谆浊兹资渍踪综总纵邹诅组钻致钟么为只凶准启板里雳余链泄"
_ZH_T = "皚藹礙愛翺襖奧壩罷擺敗頒辦絆幫綁鎊謗剝飽寶報鮑輩貝鋇狽備憊繃筆畢斃閉邊編貶變辯辮鼈癟瀕濱賓擯餅撥缽鉑駁蔔補參蠶殘慚慘燦蒼艙倉滄廁側冊測層詫攙摻蟬饞讒纏鏟産闡顫場嘗長償腸廠暢鈔車徹塵陳襯撐稱懲誠騁癡遲馳恥齒熾沖蟲寵疇躊籌綢醜櫥廚鋤雛礎儲觸處傳瘡闖創錘純綽辭詞賜聰蔥囪從叢湊竄錯達帶貸擔單鄲撣膽憚誕彈當擋黨蕩檔搗島禱導盜燈鄧敵滌遞締點墊電澱釣調叠諜疊釘頂錠訂東動棟凍鬥犢獨讀賭鍍鍛斷緞兌隊對噸頓鈍奪鵝額訛惡餓兒爾餌貳發罰閥琺礬釩煩範販飯訪紡飛廢費紛墳奮憤糞豐楓鋒風瘋馮縫諷鳳膚輻撫輔賦複負訃婦縛該鈣蓋幹趕稈贛岡剛鋼綱崗臯鎬擱鴿閣鉻個給龔宮鞏貢鈎溝構購夠蠱顧剮關觀館慣貫廣規矽歸龜閨軌詭櫃貴劊輥滾鍋國過駭韓漢閡鶴賀橫轟鴻紅後壺護滬戶嘩華畫劃話懷壞歡環還緩換喚瘓煥渙黃謊揮輝毀賄穢會燴彙諱誨繪葷渾夥獲貨禍擊機積饑譏雞績緝極輯級擠幾薊劑濟計記際繼紀夾莢頰賈鉀價駕殲監堅箋間艱緘繭檢堿鹼揀撿簡儉減薦檻鑒踐賤見鍵艦劍餞漸濺澗漿蔣槳獎講醬膠澆驕嬌攪鉸矯僥腳餃繳絞轎較稭階節莖驚經頸靜鏡徑痙競淨糾廄舊駒舉據鋸懼劇鵑絹傑潔結誡屆緊錦僅謹進晉燼盡勁荊覺決訣絕鈞軍駿開凱顆殼課墾懇摳庫褲誇塊儈寬礦曠況虧巋窺饋潰擴闊蠟臘萊來賴藍欄攔籃闌蘭瀾讕攬覽懶纜爛濫撈勞澇樂鐳壘類淚籬離裏鯉禮麗厲勵礫曆瀝隸倆聯蓮連鐮憐漣簾斂臉鏈戀煉練糧涼兩輛諒療遼鐐獵臨鄰鱗凜賃齡鈴淩靈嶺領餾劉龍聾嚨籠壟攏隴樓婁摟簍蘆盧顱廬爐擄鹵虜魯賂祿錄陸驢呂鋁侶屢縷慮濾綠巒攣孿灤亂掄輪倫侖淪綸論蘿羅邏鑼籮騾駱絡媽瑪碼螞馬罵嗎買麥賣邁脈瞞饅蠻滿謾貓錨鉚貿麽黴沒鎂門悶們錳夢謎彌覓綿緬廟滅憫閩鳴銘謬謀畝鈉納難撓腦惱鬧餒膩攆撚釀鳥聶齧鑷鎳檸獰甯擰濘鈕紐膿濃農瘧諾歐鷗毆嘔漚盤龐國愛賠噴鵬騙飄頻貧蘋憑評潑頗撲鋪樸譜臍齊騎豈啓氣棄訖牽扡釺鉛遷簽謙錢鉗潛淺譴塹槍嗆牆薔強搶鍬橋喬僑翹竅竊欽親輕氫傾頃請慶瓊窮趨區軀驅齲顴權勸卻鵲讓饒擾繞熱韌認紉榮絨軟銳閏潤灑薩鰓賽傘喪騷掃澀殺紗篩曬閃陝贍繕傷賞燒紹賒攝懾設紳審嬸腎滲聲繩勝聖師獅濕詩屍時蝕實識駛勢釋飾視試壽獸樞輸書贖屬術樹豎數帥雙誰稅順說碩爍絲飼聳慫頌訟誦擻蘇訴肅雖綏歲孫損筍縮瑣鎖獺撻擡攤貪癱灘壇譚談歎湯燙濤縧騰謄銻題體屜條貼鐵廳聽烴銅統頭圖塗團頹蛻脫鴕馱駝橢窪襪彎灣頑萬網韋違圍爲濰維葦偉僞緯謂衛溫聞紋穩問甕撾蝸渦窩嗚鎢烏誣無蕪吳塢霧務誤錫犧襲習銑戲細蝦轄峽俠狹廈鍁鮮纖鹹賢銜閑顯險現獻縣餡羨憲線廂鑲鄉詳響項蕭銷曉嘯蠍協挾攜脅諧寫瀉謝鋅釁興洶鏽繡虛噓須許緒續軒懸選癬絢學勳詢尋馴訓訊遜壓鴉鴨啞亞訝閹煙鹽嚴顔閻豔厭硯彥諺驗鴦楊揚瘍陽癢養樣瑤搖堯遙窯謠藥爺頁業葉醫銥頤遺儀彜蟻藝億憶義詣議誼譯異繹蔭陰銀飲櫻嬰鷹應纓瑩螢營熒蠅穎喲擁傭癰踴詠湧優憂郵鈾猶遊誘輿魚漁娛與嶼語籲禦獄譽預馭鴛淵轅園員圓緣遠願約躍鑰嶽粵悅閱雲鄖勻隕運蘊醞暈韻雜災載攢暫贊贓髒鑿棗竈責擇則澤賊贈紮劄軋鍘閘詐齋債氈盞斬輾嶄棧戰綻張漲帳賬脹趙蟄轍鍺這貞針偵診鎮陣掙睜猙幀鄭證織職執紙摯擲幟質鍾終種腫衆謅軸皺晝驟豬諸誅燭矚囑貯鑄築駐專磚轉賺樁莊裝妝壯狀錐贅墜綴諄濁茲資漬蹤綜總縱鄒詛組鑽緻鐘麼為隻兇準啟闆裡靂餘鍊洩"
_ZH_T2S = {}
_ZH_S2T = {}
for _s_ch, _t_ch in zip(_ZH_S, _ZH_T):
    _ZH_T2S.setdefault(_t_ch, _s_ch)
    _ZH_S2T.setdefault(_s_ch, _t_ch)


def _novels_t2s(text):
    # 站方 shipsay common.js 的 zh_t/zh_s 對照表（站內搜尋框送出前也是繁→簡）
    return "".join(_ZH_T2S.get(ch, ch) for ch in text or "")


def _novels_s2t(text):
    return "".join(_ZH_S2T.get(ch, ch) for ch in text or "")


def _novels_variants(query):
    query = (query or "").strip()
    out = []
    # 站方資料庫是簡體（頁面繁體是即時轉換），站內表單送出前把繁體轉成簡體，所以簡體優先；
    # 空結果再用原字串、繁體各試一次。
    for item in (_novels_t2s(query), query, _novels_s2t(query)):
        if item and item not in out:
            out.append(item)
    return out


def _novels_parse_results(doc, final, query):
    if not hasattr(doc, "select"):
        return []
    # 單一結果時站方可能直接跳轉到書頁
    if _NOVELS_BOOK_RE.search(urlparse(final).path):
        title_node = doc.select_one('[property="og:novel:book_name"]')
        author_node = doc.select_one('[property="og:novel:author"]')
        return [{
            "bookTitle": title_node.get("content", "").strip() if title_node else query,
            "bookUrl": final,
            "bookAuthor": author_node.get("content", "").strip() if author_node else "",
            "bookCover": None,
            "latestChapter": None,
        }]
    results = []
    seen = set()
    for link in doc.select('a[href*="/novels/no"]'):
        href = abs_url(link.get("href", ""), final)
        if not href or href in seen:
            continue
        if not _NOVELS_BOOK_RE.search(urlparse(href).path):
            continue
        title = link.get_text(" ", strip=True)
        if not title:
            img = link.select_one("img")
            title = ((img.get("alt") or img.get("title") or "").strip()) if img else ""
        if not title:
            continue
        seen.add(href)
        results.append({
            "bookTitle": title,
            "bookUrl": href,
            "bookAuthor": "",
            "bookCover": None,
            "latestChapter": None,
        })
    return results


def _novels_search(query):
    import time
    deadline = time.monotonic() + 55  # 搜尋整體時限，避免多個候選端點各等 30 秒拖垮整次搜尋
    variants = _novels_variants(query)
    candidates = []
    for variant in variants:
        # 站方首頁搜尋表單（shipsay common.js）：POST /search/，欄位 searchkey + searchtype=all
        candidates.append(("POST", "/search/", "searchkey=" + _quote(variant) + "&searchtype=all"))
    first = _quote(variants[0]) if variants else ""
    for method, path, body in (
        ("POST", "/search/", "searchkey=" + first),
        ("GET", "/search.php?searchkey=" + first, None),
        ("GET", "/search/?searchkey=" + first, None),
    ):
        candidates.append((method, path, body))
    last_error = None
    for method, path, body in candidates:
        if time.monotonic() > deadline:
            break
        try:
            doc, final, _text = fetch(_NOVELS_BASE + path, _SOURCE, method, body)
        except Exception as exc:
            last_error = exc
            continue
        results = _novels_parse_results(doc, final, query)
        if results:
            return results
    if last_error is not None:
        raise last_error
    return []


def _novels_details(url):
    doc, final, _text = fetch(url, _SOURCE)

    def meta(prop):
        node = doc.select_one('[property="%s"]' % prop) if hasattr(doc, "select_one") else None
        return node.get("content", "").strip() if node else ""

    title = meta("og:novel:book_name")
    if not title and hasattr(doc, "select_one"):
        h1 = doc.select_one("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
    chapters = []
    seen = set()
    if hasattr(doc, "select"):
        catalog = doc.select_one("#catalog .chapters") or doc
        for link in catalog.select("a[href]"):
            href = abs_url(link.get("href", ""), final)
            if not href or href in seen:
                continue
            if not _NOVELS_CHAPTER_RE.match(urlparse(href).path):
                continue
            name = link.get_text(" ", strip=True)
            if not name:
                continue
            seen.add(href)
            chapters.append({"title": name, "url": href})
    return {
        "url": url,
        "title": title,
        "author": meta("og:novel:author"),
        "cover": abs_url(meta("og:image"), final) or None,
        "intro": meta("og:description"),
        "chapterList": chapters,
    }


def _novels_content(url):
    parts = []
    current = url
    seen = set()
    for _ in range(CONTENT_PAGE_LIMIT):
        if not current or current in seen:
            break
        seen.add(current)
        doc, final, text = fetch(current, _SOURCE)
        decrypted = _novels_decrypt(text)
        if decrypted:
            node = BeautifulSoup(decrypted, "html.parser")
        elif hasattr(doc, "select_one"):
            node = doc.select_one("#chapter-content") or doc
        else:
            node = None
        if node is not None:
            for tag in node.select("script, style, ins, iframe, form, nav, a"):
                tag.decompose()
            lines = [ln.strip() for ln in node.get_text("\n").splitlines()]
            lines = [ln for ln in lines if ln and "繁體小說" not in ln
                     and "加入書籤" not in ln and "本章未完" not in ln]
            if lines:
                parts.append("\n".join(lines))
        nxt = ""
        if hasattr(doc, "select_one"):
            link = doc.select_one("a#next_url")
            if link and "下一頁" in link.get_text(" ", strip=True):
                href = link.get("data-real-href") or link.get("href", "")
                candidate = abs_url(href, final)
                cur_stem = re.sub(r"_\d+(?=\.html$)", "", urlparse(final).path)
                nxt_stem = re.sub(r"_\d+(?=\.html$)", "", urlparse(candidate).path)
                if candidate and urlparse(candidate).path != urlparse(final).path \
                        and nxt_stem == cur_stem:
                    nxt = candidate
        current = nxt
    return "\n".join(parts).strip()


def getSiteUrl():
    return _SOURCE["site"]


def search(query):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    _WV_WARMED.clear()
    return _novels_search(query)


def getDetails(url, lastChapterUrl):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    return _novels_details(url)


def getChapterContent(url):
    _WV_VERIFIED_HOSTS.clear()  # 每次呼叫最多彈一次驗證窗
    return _novels_content(url)
