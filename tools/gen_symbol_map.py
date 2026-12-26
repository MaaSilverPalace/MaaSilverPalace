"""快速列出指定文件或匹配关键词的模块中所有类/函数及精确起止行号，供局部切片读取使用。

用法示例：
  python tools/gen_symbol_map.py msa/combat.py
  python tools/gen_symbol_map.py coffee --files
  python tools/gen_symbol_map.py msa/flow.py --symbol observe
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = ("msa", "desktop", "integrations", "tools", "tests")
SKIP_PARTS = {
    "__pycache__", "bin", "obj", "build", "dist", "node_modules", ".pytest_cache",
    ".agents", ".claude", ".local", ".venv", "out", "outputs", "debug", "user",
}
CS_DECL_RE = re.compile(
    r"^\s*(?:public|private|protected|internal|static|sealed|partial|async|virtual|override|\s)+"
    r"(?:class|record|struct|interface|enum|[\w<>\[\],\?]+\s+\w+\s*(?:\(|\{|=>|$))",
)


def iter_targets(queries: list[str]) -> list[Path]:
    matched = {}
    keywords = []
    for q in queries:
        direct = (ROOT / q).resolve()
        if direct.is_file():
            matched[direct] = None
        else:
            keywords.append(q.lower())
    if keywords:
        for folder in SCAN_DIRS:
            for base, dirs, files in os.walk(ROOT / folder):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_PARTS)
                for name in sorted(files):
                    if not name.endswith((".py", ".cs")):
                        continue
                    path = Path(base) / name
                    rel = path.relative_to(ROOT).as_posix().lower()
                    if any(term in rel for term in keywords):
                        matched[path] = None
    return list(matched)


def summarize_py(path: Path, text: str, symbol: str = "") -> list[str]:
    out: list[str] = []
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return [f"  [SyntaxError: {exc}]"]
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if symbol not in node.name.lower():
                continue
            end = getattr(node, "end_lineno", node.lineno)
            out.append(f"  L{node.lineno}-{end}: def {node.name}()")
        elif isinstance(node, ast.ClassDef):
            end = getattr(node, "end_lineno", node.lineno)
            methods = [
                f"{m.name}(L{m.lineno}-{getattr(m, 'end_lineno', m.lineno)})"
                for m in node.body
                if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))
                and symbol in m.name.lower()
            ]
            if not methods and symbol not in node.name.lower():
                continue
            suffix = f" -> {', '.join(methods)}" if methods else ""
            out.append(f"  L{node.lineno}-{end}: class {node.name}{suffix}")
    return out


def summarize_cs(text: str, symbol: str = "") -> list[str]:
    out: list[str] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        if symbol in line.lower() and CS_DECL_RE.match(line):
            clean = " ".join(line.strip().split())
            if len(clean) > 100:
                clean = clean[:97] + "..."
            out.append(f"  L{idx}: {clean}")
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queries", nargs="*", help="文件路径或文件名关键词")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--files", action="store_true", help="仅列出文件，不读取源码")
    mode.add_argument("--symbol", default="", help="仅列出名称匹配的声明")
    args = parser.parse_args(argv[1:])
    if not args.queries:
        parser.print_help()
        return 0
    symbol = args.symbol.lower()
    targets = iter_targets(args.queries)
    if not targets:
        print("No matching .py or .cs files found.")
        return 1
    for path in targets:
        rel = path.relative_to(ROOT).as_posix()
        if args.files:
            print(rel)
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        lines = summarize_py(path, text, symbol) if path.suffix == ".py" else summarize_cs(text, symbol)
        if symbol and not lines:
            continue
        total_lines = text.count("\n") + 1
        print(f"=== {rel} ({total_lines} lines) ===")
        for item in lines:
            print(item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
