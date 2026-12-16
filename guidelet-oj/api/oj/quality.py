"""Ước lượng Barem v1.5, không dùng kết quả chấm để tính chất lượng."""

import ast
import io
import json
import re
import tokenize
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import db, hint
from .config import MODEL, OLLAMA_URL, env_flag

NOTICE = "Đây là ước lượng tự động, có thể sai; không dùng làm điểm chính thức."
PROMPT = Path(__file__).parent / "prompts" / "quality_b1_b2.txt"
CONDITIONS = {
    "B1": {
        "repeat_mergeable": {1, 2},
        "mixed_io": {1},
        "repeat_not_mergeable": {2},
        "inconsistent_functions": {2},
        "functions": {4},
        "short": {"N/A"},
    },
    "B2": {
        "uninformative_names": {1, 2},
        "misleading_names": {1, 2},
        "readable_names": {4},
        "hard_expressions": {2},
        "nested_ternary": {2},
        "comprehension": {2},
        "complex_lambda": {2},
        "logical_instead_of_if": {2},
        "embedded_assignment": {2},
    },
}
BRACE_TOKENS = re.compile(r'//[^\r\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'')
C_DECL = re.compile(
    r"^\s*(?:(?:const|final|static)\s+)*(?:int|long(?: long)?|double|float|bool|boolean|char|String|auto)\s+([A-Za-z_]\w*)\s*(?=[=;\[])"
)
NUMBER = r"(?:0[xX][\da-fA-F]+|0[bB][01]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
NUMBERS = re.compile(rf"(?<![\w.])(-?{NUMBER})(?:[lLfFuU]+)?(?:\s*\+\s*({NUMBER})(?:[lLfFuU]+)?)?(?![\w.])")


def env_enabled():
    return env_flag("OJ_QUALITY")


def enabled():
    return env_enabled() and db.get_setting("quality", "1") == "1"


def item(level=None, evidence=(), reason=""):
    return {"level": level, "evidence": list(evidence), "reason": reason}


def mask(source, ranges):
    chars = list(source)
    for start, end in ranges:
        chars[start:end] = [c if c in "\r\n" else " " for c in chars[start:end]]
    return "".join(chars)


def lexical(source, python):
    """Return code without comments/string literals and original comment lines."""
    comments, spans = defaultdict(list), []
    if python:
        offsets = [0]
        for line in source.splitlines(keepends=True):
            offsets.append(offsets[-1] + len(line))
        try:
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type not in (tokenize.STRING, tokenize.COMMENT):
                    continue
                row, col = token.start
                end_row, end_col = token.end
                spans.append((offsets[row - 1] + col, offsets[end_row - 1] + end_col))
                if token.type == tokenize.COMMENT and not token.line[:col].strip():
                    comments[row].append(token.string[1:])
        except (tokenize.TokenError, IndentationError):
            pass
    else:
        for match in BRACE_TOKENS.finditer(source):
            spans.append(match.span())
            value = match.group()
            if not value.startswith(("//", "/*")):
                continue
            prefix = source[source.rfind("\n", 0, match.start()) + 1 : match.start()]
            start = source.count("\n", 0, match.start()) + 1
            if not prefix.strip():
                for line, part in enumerate(value.splitlines(), start):
                    comments[line].append(
                        part.removeprefix("//").removeprefix("/*").removesuffix("*/").lstrip(" *")
                    )
    return mask(source, spans).splitlines(), comments


def templates(lines, python):
    excluded = set()
    for index, line in enumerate(lines):
        if re.match(
            r"\s*(?:#define\b|typedef\b|using\s+(?:namespace\b|\w+\s*=)|input\s*=\s*sys\.stdin\.readline\b)",
            line,
        ):
            excluded.add(index + 1)
            continue
        if not re.match(
            r"^\s*(?:(?:(?:public|private|static|final)\s+)*class\s+FastReader\b|def\s+(?:gcd|power|chmin)\s*\(|"
            r"(?:[\w:<>,*&]+\s+)+(?:gcd|power|chmin)\s*\([^;]*\)\s*\{)",
            line,
        ):
            continue
        if python:
            indent = len(line) - len(line.lstrip())
            end = index + 1
            while end < len(lines) and (
                not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent
            ):
                end += 1
        else:
            end, depth = index, 0
            while end < len(lines):
                depth += lines[end].count("{") - lines[end].count("}")
                end += 1
                if depth <= 0:
                    break
        excluded.update(range(index + 1, end + 1))
    return excluded


def commented_code(text, python):
    text = text.strip()
    if not text or re.match(r"(?i)(todo|fixme|note)\b", text):
        return False
    if python:
        if not re.match(r"(?:def |class |return\b|if |for |while |import |from |[\w.]+\s*[=(])", text):
            return False
        try:
            ast.parse(text)
            return True
        except SyntaxError:
            return bool(re.fullmatch(r"(def|class|if|for|while)\b.+:", text))
    return bool(re.search(r"^(?:return\b.*;|(?:[\w:<>]+\s+)*[\w:.]+\s*(?:\([^;]*\)\s*[;{]|[=+\-].*;))", text))


def dead_places(lines, comments, dead, excluded, python):
    places = []
    for i, line in enumerate(lines, 1):
        if i in excluded:
            if places and places[-1] is not None:
                places.append(None)
        elif i in dead or any(commented_code(c, python) for c in comments.get(i, ())):
            if not places or places[-1] is None:
                places.append([i])
            else:
                places[-1].append(i)
        elif line.strip() and places and places[-1] is not None:
            places.append(None)
    return [place for place in places if place]


def python_facts(source, lines):
    names, dead, unindented, misleading = [], set(), [], []
    block_count = 0
    uncertain = False
    try:
        tree = ast.parse(source)
    except SyntaxError:
        tree = None
        uncertain = True
    if tree is not None:
        constants = set()
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Constant, ast.Tuple)):
                constants.update(
                    (target.id, target.lineno)
                    for target in node.targets
                    if isinstance(target, ast.Name) and target.id.isupper()
                )
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(
                    (node.name, node.lineno, "class" if isinstance(node, ast.ClassDef) else "variable")
                )
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                names.append(
                    (node.id, node.lineno, "constant" if (node.id, node.lineno) in constants else "variable")
                )
            for _, children in ast.iter_fields(node):
                if (
                    isinstance(children, list)
                    and children
                    and all(isinstance(child, ast.stmt) for child in children)
                ):
                    terminated = False
                    for child in children:
                        if terminated:
                            dead.add(child.lineno)
                        if isinstance(child, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                            terminated = True
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                loads = {
                    child.id
                    for child in ast.walk(node)
                    if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
                }
                for child in node.body:
                    if isinstance(child, (ast.Assign, ast.AnnAssign)):
                        targets = child.targets if isinstance(child, ast.Assign) else [child.target]
                        for target in targets:
                            if isinstance(target, ast.Name) and target.id not in loads and target.id != "_":
                                dead.add(target.lineno)
        loads = {
            node.id
            for node in ast.walk(tree)
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
        }
        exports = any(
            isinstance(node, (ast.Import, ast.ImportFrom)) and any(alias.name == "*" for alias in node.names)
            for node in ast.walk(tree)
        )
        if not exports:
            for node in tree.body:
                if (
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and not node.decorator_list
                    and node.name not in loads
                ):
                    dead.add(node.lineno)
    code_lines = [(index, line) for index, line in enumerate(lines, 1) if line.strip()]
    for (i, line), (next_i, following) in zip(code_lines, code_lines[1:]):
        if re.match(
            r"\s*(?:async\s+)?(?:for|while|if|elif|else|with|def|class|try|except|finally)\b.*:\s*$", line
        ):
            block_count += 1
            if indent(line) == indent(following):
                unindented.append(next_i)
            elif indent(line) > indent(following) and tree is None:
                misleading.append(next_i)
    return names, dead, unindented, misleading, block_count, uncertain


def indent(line):
    return len(line.expandtabs(8)) - len(line.lstrip().expandtabs(8))


def brace_facts(lines):
    names, dead, unindented, misleading = [], set(), [], []
    depth = 0
    extra_indent = defaultdict(list)
    block_count = 0
    active = [(i, line) for i, line in enumerate(lines, 1) if line.strip()]
    whole = "\n".join(lines)
    terminated = set()
    for pos, (i, line) in enumerate(active):
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        declaration = C_DECL.match(line)
        if declaration:
            name = declaration[1]
            kind = (
                "constant"
                if re.match(r"\s*(?:(?:public|private|static)\s+)*(?:const|final)\b", line)
                else "variable"
            )
            names.append((name, i, kind))
            if depth > 0 and len(re.findall(rf"\b{re.escape(name)}\b", whole)) == 1:
                dead.add(i)
        if match := re.match(r"\s*(?:public\s+)?(?:static\s+)?(?:final\s+)?class\s+(\w+)", line):
            names.append((match[1], i, "class"))
        if match := re.match(r"\s*(?:[\w:<>,*&\[\]]+\s+)+(\w+)\s*\([^;]*\)\s*\{", line):
            name = match[1]
            if name not in {"if", "for", "while", "switch", "catch"}:
                names.append((name, i, "variable"))
                if (
                    name != "main"
                    and re.match(r"\s*(private|static)\b", line)
                    and len(re.findall(rf"\b{re.escape(name)}\b", whole)) == 1
                ):
                    dead.add(i)
        opening = line.count("{")
        closing = line.count("}")
        if stripped.startswith("}"):
            terminated.discard(depth)
            if stripped == "}" and pos > 0 and pos + 1 < len(active):
                inner = active[pos - 1][1]
                after_i, after = active[pos + 1]
                if (
                    inner.rstrip().endswith(";")
                    and after.rstrip().endswith(";")
                    and indent(after) == indent(inner) > indent(line)
                ):
                    misleading.append(after_i)
        if depth in terminated and not stripped.startswith(("}", "case ", "default:", "else")):
            dead.add(i)
        if re.match(r"^(return|throw|break|continue)\b[^;]*;\s*$", stripped):
            terminated.add(depth)
        if opening > closing and re.search(r"\)\s*\{\s*$", line):
            if pos + 1 < len(active) and not active[pos + 1][1].lstrip().startswith("}"):
                block_count += 1
                if indent(line) == indent(active[pos + 1][1]):
                    unindented.append(active[pos + 1][0])
        if re.match(r"^(if|for|while)\s*\(.*\)\s*$", stripped) and pos + 2 < len(active):
            _, body = active[pos + 1]
            after_i, after = active[pos + 2]
            if (
                body.rstrip().endswith(";")
                and indent(body) > indent(line)
                and indent(after) >= indent(body)
                and not after.lstrip().startswith(("}", "else"))
            ):
                misleading.append(after_i)
        if depth > 0 and opening == closing == 0 and not stripped.startswith(("case ", "default:", "else")):
            extra_indent[depth].append((indent(line), i))
        depth += opening - closing
        terminated = {value for value in terminated if value <= depth}
    odd_indent = set()
    for rows in extra_indent.values():
        common = Counter(column for column, _ in rows).most_common(2)
        if len(common) > 1 and common[0][1] > common[1][1]:
            odd_indent.update(row for column, row in rows if column != common[0][0])
    return names, dead, unindented, misleading, block_count, depth != 0, odd_indent


def spelling(names, language, problem):
    symbols = set(re.findall(r"(?<!\w)[A-Z](?!\w)", problem))
    seen = {}
    for name, line, kind in names:
        if name.startswith("_") or name in symbols:
            continue
        upper = bool(re.fullmatch(r"[A-Z][A-Z0-9_]*", name))
        snake = bool(re.fullmatch(r"[a-z][a-z0-9_]*", name))
        camel = bool(re.fullmatch(r"[a-z][a-zA-Z0-9]*", name))
        pascal = bool(re.fullmatch(r"[A-Z][a-zA-Z0-9]*", name))
        if language == "python3":
            if not (pascal if kind == "class" else upper if kind == "constant" else snake):
                seen.setdefault(name, line)
        elif language == "java":
            if not (pascal if kind == "class" else upper if kind == "constant" else camel):
                seen.setdefault(name, line)
        elif not upper and not (snake and "_" not in name):
            style = "snake" if snake else "camel" if camel else "pascal" if pascal else "other"
            seen.setdefault(name, (style, line))
    if language in {"c", "cpp17", "cpp20"}:
        counts = Counter(kind for kind, _ in seen.values()).most_common(2)
        if not counts or (len(counts) > 1 and counts[0][1] == counts[1][1]):
            return []
        return [line for kind, line in seen.values() if kind != counts[0][0]]
    return list(seen.values())


def decimal(value):
    return Decimal(int(value, 0)) if value.lower().startswith(("0x", "0b", "-0x", "-0b")) else Decimal(value)


def classify_presentation(source, language, problem=""):
    python = language == "python3"
    raw = source.splitlines()
    code, comments = lexical(source, python)
    # String-only lines can still be live code and separate commented-out blocks.
    code.extend([""] * (len(raw) - len(code)))
    excluded = templates(raw if python else code, python)
    lines = ["" if i in excluded else line for i, line in enumerate(code, 1)]
    odd_indent = set()
    if python:
        filtered = "\n".join("" if i in excluded else line for i, line in enumerate(raw, 1))
        names, dead, flat, misleading, blocks, uncertain = python_facts(filtered, lines)
    else:
        names, dead, flat, misleading, blocks, uncertain, odd_indent = brace_facts(lines)
    places = dead_places(lines, comments, dead, excluded, python)
    wrong = spelling(names, language, problem)
    numbers, minor = defaultdict(list), defaultdict(set)
    minor["thụt lệch nhưng vẫn đọc đúng khối"].update(odd_indent)
    for line, entries in comments.items():
        if line in excluded or line - 1 in excluded:
            continue
        previous = {entry.strip() for entry in comments.get(line - 1, ())}
        if any(
            entry.strip() in previous and len(entry.split()) >= 3 and not commented_code(entry, python)
            for entry in entries
        ):
            minor["chú thích lặp nguyên văn liền kề"].add(line)
    space = re.compile(r"(?<=\w)(\s*)([=+*/%]|==)(\s*)(?=[\w(])")
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        for match in NUMBERS.finditer(line):
            # A declaration of a named constant is not an unnamed occurrence.
            if re.match(r"\s*(?:const\b|(?:public\s+)?static\s+final\b|[A-Z][A-Z_0-9]*\s*=)", line):
                continue
            try:
                value = decimal(match[1]) + (decimal(match[2]) if match[2] else 0)
            except (InvalidOperation, ValueError):
                continue
            if value not in {-1, 0, 1, 2, 10, 26, 128, 256}:
                numbers[value].append(i)
        if any(bool(m[1]) != bool(m[3]) for m in space.finditer(line)):
            minor["khoảng trắng quanh toán tử không đều"].add(i)
        if not re.match(r"\s*for\b", line) and re.search(r";\s*\w", line):
            minor["nhiều lệnh trên một dòng"].add(i)
        if not python and re.search(r"\b(if|for|while|switch)\(", line):
            minor["ngoặc đặt sát"].add(i)
        if i > 1:
            previous = lines[i - 2].strip()
            python_block = python and previous and re.match(r"^(?:async\s+)?(?:def|class)\s+", line)
            brace_block = (
                not python
                and previous == "}"
                and re.match(r"^\s*(?:[\w:<>,*&\[\]]+\s+)+\w+\s*\([^;]*\)\s*\{", line)
            )
            if python_block or brace_block:
                minor["thiếu dòng trống giữa các khối"].add(i)
    magic = [(str(number), rows) for number, rows in numbers.items() if len(rows) >= 2]
    findings = [
        (1, flat if blocks and len(flat) > blocks / 2 else [], "thân khối không thụt lề"),
        (1, [place[0] for place in places] if len(places) >= 2 else [], "code chết hoặc bị comment lại"),
        (2, misleading, "thụt lề làm hiểu sai khối"),
        (2, places[0] if len(places) == 1 else [], "code chết hoặc bị comment lại"),
        (2, wrong if len(wrong) >= 2 else [], "tên sai hoặc không nhất quán kiểu chữ"),
    ]
    evidence = []
    level = 3 if uncertain or not any(line.strip() for line in lines) else 4
    for severity, rows, reason in findings:
        if rows:
            level = severity
            evidence = [{"line": line, "note": reason} for line in sorted(set(rows))]
            break
    else:
        for number, rows in magic:
            evidence.extend(
                {"line": line, "note": f"hằng số không tên lặp lại ({number})"} for line in sorted(set(rows))
            )
        for reason, rows in minor.items():
            if len(rows) >= 3:
                evidence.extend({"line": line, "note": reason} for line in sorted(rows))
        if evidence:
            level = 3
    value = item(level, evidence, "Có điều kiện chưa xác định từ cú pháp." if uncertain else "")
    value["template_lines"] = sorted(excluded)
    return value


HARD_EXPRESSIONS = {
    "nested_ternary": re.compile(r"\?.*\?|\bif\b.+\belse\b.+\bif\b.+\belse\b", re.DOTALL),
    "comprehension": re.compile(r"[\[\{(](?=.*\bfor\b).*(?:\bfor\b.*\bfor\b|\bif\b.*\bif\b)", re.DOTALL),
    "complex_lambda": re.compile(r"\blambda\b.*(?:\bif\b.+\belse\b|\bfor\b|\blambda\b)", re.DOTALL),
    "logical_instead_of_if": re.compile(r"(?:\band\b|&&|\bor\b)\s*\w+\s*\(|=.+\band\b.+\bor\b", re.DOTALL),
    "embedded_assignment": re.compile(r"[\[(][^\]()]*(?:\+\+|--|(?<![<>=!])=(?!=))", re.DOTALL),
}


def validate(obj, criterion, line_count, source_lines=None):
    result = obj.get(criterion)
    if not isinstance(result, dict):
        return item()
    level, evidence = result.get("level"), result.get("evidence")
    if isinstance(level, bool) or level not in (1, 2, 3, 4, "N/A") or (criterion == "B2" and level == "N/A"):
        return item()
    condition = result.get("condition")
    if not isinstance(condition, str):
        if level != 3:
            return item()
        condition = ""
    if level != 3 and level not in CONDITIONS[criterion].get(condition, set()):
        return item()
    if not isinstance(evidence, list):
        return item()
    normalized = []
    for entry in evidence:
        if not isinstance(entry, dict):
            return item()
        line = entry.get("line")
        end = entry.get("end", line)
        if type(line) is not int or type(end) is not int or not 1 <= line <= end <= line_count:
            return item()
        note = entry.get("note")
        if not isinstance(note, str) or not note.strip():
            return item()
        if criterion == "B2" and condition in {*HARD_EXPRESSIONS, "hard_expressions"}:
            kind = entry.get("kind", condition)
            if not isinstance(kind, str) or kind not in HARD_EXPRESSIONS:
                continue
            snippet = "\n".join(source_lines[line - 1 : end]) if source_lines is not None else None
            if snippet is not None:
                if not HARD_EXPRESSIONS[kind].search(snippet):
                    continue
                if kind == "logical_instead_of_if" and re.match(r"\s*(if|elif|while)\b", snippet):
                    continue
                if kind == "embedded_assignment" and re.search(r"\b(?:cin\s*>>|getchar\s*\()", snippet):
                    continue
        normalized.append({"line": line, "end": end, "note": note[:240]})
    if level in (1, 2) and not normalized:
        return item()
    if condition in {"repeat_mergeable", "repeat_not_mergeable"}:
        spans = sorted({(entry["line"], entry["end"]) for entry in normalized})
        required = 3 if level == 1 else 2
        if (
            len(spans) < required
            or (condition == "repeat_mergeable" and level == 2 and len(spans) != 2)
            or any(left[1] >= right[0] for left, right in zip(spans, spans[1:]))
        ):
            return item()
    if criterion == "B2" and condition in set(CONDITIONS["B2"]) - {
        "uninformative_names",
        "misleading_names",
        "readable_names",
    }:
        if len({entry["line"] for entry in normalized}) < 2:
            return item()
    reason = result.get("reason")
    return item(level, normalized, reason[:400] if isinstance(reason, str) else "")


def evaluate(source, language, problem):
    value = {"rubric": "v1.5", "B1": item(), "B2": item(), "B3": item()}
    lines = source.splitlines()
    if not source.strip() or "\x00" in source:
        return value
    statement = problem.statement.get("vi") or problem.statement.get("en") or {}
    context = "\n".join(
        [
            problem.title_vi or problem.title_en,
            statement.get("legend") or "",
            statement.get("input") or "",
            statement.get("output") or "",
            statement.get("note") or "",
        ]
    )
    value["B3"] = classify_presentation(source, language, context)
    if len(lines) > 300 or "\ufffd" in source:
        return value
    instructions = (
        "Đọc barem nguyên văn. Chỉ chấm B1 và B2. Trả đúng một đối tượng JSON status=ok, "
        "B1 và B2 mỗi mục gồm level, condition, evidence [{line,end,note,kind}], reason. Với biểu thức khó đọc, kind là mã của một trong 5 dạng. "
        "Ghi từng bản lặp thành một mục bằng chứng riêng. Nếu chưa xác định trả level=null. "
        "Mã condition theo tiêu chí và mức: "
        + str(
            {
                key: {condition: sorted(levels) for condition, levels in rules.items()}
                for key, rules in CONDITIONS.items()
            }
        )
    )
    supplied = {
        "language": language,
        "problem": context,
        "source": "\n".join(f"{i} | {line}" for i, line in enumerate(lines, 1)),
    }
    try:
        response = hint.chat(
            OLLAMA_URL,
            MODEL,
            [
                {"role": "system", "content": PROMPT.read_text(encoding="utf-8") + "\n" + instructions},
                {"role": "user", "content": json.dumps(supplied, ensure_ascii=False)},
            ],
            max_tokens=2200,
            timeout=60,
        )
    except (OSError, ValueError, KeyError):
        return value
    obj = hint.last_json(response) or {}
    if obj.get("status") == "ok":
        for key in ("B1", "B2"):
            value[key] = validate(obj, key, len(lines), lines)
    return value
