"""Surgical AST Codemods for Deterministic Code Smells.

Automates deterministic refactoring for:
- RSPEC-7503: Replace async def with def when function contains no await expressions.
- RSPEC-1066: Merge collapsible nested if statements.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path


class QualityCodemodApplier:
    """Applies surgical AST transformations to fix deterministic quality smells."""

    @staticmethod
    def fix_s7503_async_def(source_code: str) -> tuple[str, int]:
        """Converts async def to def if function has no await and is not special."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            return source_code, 0

        lines = source_code.splitlines(keepends=True)
        fixes = 0

        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef):
                continue
            if node.name in ("__aenter__", "__aexit__"):
                continue

            # Check if any decorators indicate framework async handlers
            is_framework_handler = False
            for d in node.decorator_list:
                d_repr = ast.unparse(d) if hasattr(ast, "unparse") else ""
                if any(
                    x in d_repr
                    for x in (
                        "route",
                        "get",
                        "post",
                        "put",
                        "delete",
                        "websocket",
                        "abstractmethod",
                    )
                ):
                    is_framework_handler = True
                    break
            if is_framework_handler:
                continue

            # Check for async/generator constructs in own body (excluding nested scopes)
            class _AsyncConstructFinder(ast.NodeVisitor):
                def __init__(self) -> None:
                    self.found = False

                def visit_FunctionDef(self, _n: ast.FunctionDef) -> None:
                    return

                def visit_AsyncFunctionDef(self, _n: ast.AsyncFunctionDef) -> None:
                    return

                def visit_ClassDef(self, _n: ast.ClassDef) -> None:
                    return

                def visit_Await(self, _n: ast.Await) -> None:
                    self.found = True

                def visit_AsyncFor(self, _n: ast.AsyncFor) -> None:
                    self.found = True

                def visit_AsyncWith(self, _n: ast.AsyncWith) -> None:
                    self.found = True

                def visit_Yield(self, _n: ast.Yield) -> None:
                    self.found = True

                def visit_YieldFrom(self, _n: ast.YieldFrom) -> None:
                    self.found = True

            finder = _AsyncConstructFinder()
            for stmt in node.body:
                finder.visit(stmt)
                if finder.found:
                    break
            has_await = finder.found

            if not has_await:
                line_idx = node.lineno - 1
                if 0 <= line_idx < len(lines):
                    line = lines[line_idx]
                    new_line = re.sub(r"\basync\s+def\b", "def", line, count=1)
                    if new_line != line:
                        lines[line_idx] = new_line
                        fixes += 1

        if fixes > 0:
            return "".join(lines), fixes
        return source_code, 0

    @staticmethod
    def fix_s1066_nested_ifs(source_code: str) -> tuple[str, int]:
        """Merges nested if statements with no else branches without stripping comments."""
        current = source_code
        total_fixes = 0

        # Iterate to handle multi-level nested ifs cleanly, bottom-up per pass
        for _ in range(10):
            try:
                tree = ast.parse(current)
            except SyntaxError:
                break

            candidates: list[tuple[int, ast.If, ast.If]] = []
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.If)
                    and len(node.body) == 1
                    and isinstance(node.body[0], ast.If)
                    and not node.orelse
                    and not node.body[0].orelse
                ):
                    inner = node.body[0]
                    # Only surgically merge when both `if` headers are single-line
                    # and have no inline comments on the header lines
                    if (
                        node.test.lineno == node.lineno
                        and node.test.end_lineno == node.lineno
                        and inner.test.lineno == inner.lineno
                        and inner.test.end_lineno == inner.lineno
                        and inner.end_lineno is not None
                    ):
                        candidates.append((node.lineno, node, inner))

            if not candidates:
                break

            # Pick the innermost (deepest / highest lineno) candidate first to avoid overlap
            candidates.sort(key=lambda item: item[0], reverse=True)
            lines = current.splitlines(keepends=True)
            merged_in_pass = 0
            occupied_end = len(lines) + 1

            for _lineno, outer, inner in candidates:
                outer_idx = outer.lineno - 1
                inner_idx = inner.lineno - 1
                inner_end_idx = (inner.end_lineno or inner.lineno) - 1
                if inner_end_idx >= occupied_end:
                    continue
                if not (0 <= outer_idx < inner_idx <= inner_end_idx < len(lines)):
                    continue
                # Preserve any comment lines between outer and inner headers by skipping
                if any(lines[i].strip() for i in range(outer_idx + 1, inner_idx)):
                    continue

                outer_line = lines[outer_idx]
                inner_line = lines[inner_idx]
                outer_indent = outer_line[: len(outer_line) - len(outer_line.lstrip())]
                inner_indent = inner_line[: len(inner_line) - len(inner_line.lstrip())]
                indent_diff = len(inner_indent) - len(outer_indent)
                if indent_diff <= 0:
                    continue

                outer_cond = ast.get_source_segment(current, outer.test) or ast.unparse(outer.test)
                inner_cond = ast.get_source_segment(current, inner.test) or ast.unparse(inner.test)
                if isinstance(outer.test, ast.BoolOp) and isinstance(outer.test.op, ast.Or):
                    outer_cond = f"({outer_cond})"
                if isinstance(inner.test, ast.BoolOp) and isinstance(inner.test.op, ast.Or):
                    inner_cond = f"({inner_cond})"

                nl = "\r\n" if outer_line.endswith("\r\n") else "\n"
                merged_header = f"{outer_indent}if {outer_cond} and {inner_cond}:{nl}"

                dedented_body: list[str] = []
                for i in range(inner_idx + 1, inner_end_idx + 1):
                    body_line = lines[i]
                    if body_line.strip() and body_line.startswith(inner_indent):
                        dedented_body.append(body_line[indent_diff:])
                    else:
                        dedented_body.append(body_line)

                lines[outer_idx : inner_end_idx + 1] = [merged_header, *dedented_body]
                occupied_end = outer_idx
                merged_in_pass += 1

            if merged_in_pass == 0:
                break

            candidate_code = "".join(lines)
            try:
                ast.parse(candidate_code)
            except SyntaxError:
                break
            current = candidate_code
            total_fixes += merged_in_pass

        if total_fixes > 0:
            return current, total_fixes
        return source_code, 0

    @classmethod
    def fix_file(cls, file_path: Path) -> dict[str, int]:
        """Applies all surgical codemods to a given Python file."""
        if file_path.suffix.lower() != ".py":
            return {}
        try:
            source = file_path.read_text(encoding="utf-8")
        except OSError:
            return {}

        results: dict[str, int] = {}

        # 1. S7503: Replace async def with def where safe
        s7503_code, count_7503 = cls.fix_s7503_async_def(source)
        if count_7503 > 0:
            results["python:S7503"] = count_7503
            source = s7503_code

        if results:
            file_path.write_text(source, encoding="utf-8")

        return results
