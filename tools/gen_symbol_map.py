"""快速列出指定文件或匹配关键词的模块中所有类/函数及精确起止行号，供局部切片读取使用。

用法示例：
  python tools/gen_symbol_map.py msa/combat.py
  python tools/gen_symbol_map.py coffee
  python tools/gen_symbol_map.py MainWindow
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("msa", "desktop", "integrations", "tools", "tests")
SKIP_PARTS = {"__pycache__", "bin", "obj", "build", "dist", "node_modules", ".pytest_cache"}
CS_DECL_RE = re.compile(
    r"^\s*(?:public|private|protected|internal|static|sealed|partial|async|virtual|override|\s)+"
    r"(?:class|record|struct|interface|enum|[\w<>\[\],\?]+\s+\w+\s*\()",
)


def iter_targets(queries: list[str]) -> list[Path]:
    if not queries:
        queries = ["msa", "desktop"]
    matched: list[Path] = []
    seen: set[Path] = set()
    for q in queries:
        direct = (ROOT / q).resolve()
        if direct.is_file():
            if direct not in seen:
                seen.add(direct)
                matched.append(direct)
            continue
        q_low = q.lower()
        for folder in SCAN_DIRS:
            base = ROOT / folder
            if not base.exists():
                continue
            for p in sorted(base.rglob("*")):
                if not p.is_file() or any(part in SKIP_PARTS for part in p.parts):
                    continue
                if p.suffix not in {".py", ".cs"}:
                    continue
                rel = p.relative_to(ROOT).as_posix().lower()
                if q_low in rel and p not in seen:
                    seen.add(p)
                    matched.append(p)
    return matched


def summarize_py(path: Path, text: str) -> list[str]:
    out: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [f"  [SyntaxError: {exc}]"]
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            out.append(f"  L{node.lineno}-{end}: def {node.name}()")
        elif isinstance(node, ast.ClassDef):
            end = getattr(node, "end_lineno", node.lineno)
            methods = [
                f"{m.name}(L{m.lineno}-{getattr(m, 'end_lineno', m.lineno)})"
                for m in node.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            suffix = f" -> {', '.join(methods)}" if methods else ""
            out.append(f"  L{node.lineno}-{end}: class {node.name}{suffix}")
    return out


def summarize_cs(text: str) -> list[str]:
    out: list[str] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        if CS_DECL_RE.match(line):
            clean = " ".join(line.strip().split())
            if len(clean) > 100:
                clean = clean[:97] + "..."
            out.append(f"  L{idx}: {clean}")
    return out


def main(argv: list[str]) -> int:
    targets = iter_targets(argv[1:])
    if not targets:
        print("No matching .py or .cs files found.")
        return 1
    for path in targets:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        total_lines = text.count("\n") + 1
        print(f"=== {rel} ({total_lines} lines) ===")
        lines = summarize_py(path, text) if path.suffix == ".py" else summarize_cs(text)
        for item in lines:
            print(item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
