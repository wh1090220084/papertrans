"""Bridge to KaTeX for pre-rendering formulas.

CSDN's reading page shows exactly the HTML we store in ``content``; its own
editor writes KaTeX output there and never leaves a bare ``$...$``. Without this
step a translated paper arrives with formulas as plain text, which is the one
thing this project exists to avoid.

KaTeX exists only in JavaScript, so this shells out to Node once per document.
If Node or the frontend dependencies are missing the caller degrades to raw
dollar signs and says so, rather than failing the publish.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path


_EQNO = re.compile(r"\\eqno\s*\(?\s*(\d+)\s*\)?")


def repair_tex(tex: str) -> str:
    r"""Make OCR-shaped TeX acceptable to KaTeX.

    Two patterns show up in every translated paper and neither is valid KaTeX:
    a bare ``&`` used for alignment (KaTeX wants it inside ``aligned``), and
    ``\eqno(n)``, which KaTeX has no command for. The equation number itself is
    worth keeping, so it becomes a ``\tag``.
    """
    match = _EQNO.search(tex)
    repaired = _EQNO.sub("", tex)
    if match and "\\tag" not in repaired:
        number = match.group(1)
        repaired = repaired.rstrip() + f" \\tag{{{number}}}"

    if "&" in repaired and "\\\\" in repaired and "\\begin{" not in repaired:
        repaired = "\\begin{aligned}" + repaired + "\\end{aligned}"
    return repaired


class KatexRenderer:
    def __init__(self, project_root: Path, *, node: str = "node", timeout: float = 180.0) -> None:
        self._script = project_root / "scripts" / "katex_render.mjs"
        self._node = shutil.which(node) or ""
        self._timeout = timeout

    @property
    def available(self) -> bool:
        return bool(self._node) and self._script.exists()

    def render(self, items: list[tuple[str, bool]]) -> list[str | None]:
        """Render ``(tex, display)`` pairs in one process; ``None`` means KaTeX refused."""
        if not items:
            return []
        if not self.available:
            return [None] * len(items)

        results = self._render_once(items)

        # One repair pass for whatever KaTeX refused. Sending the same document
        # twice is cheap; silently leaving 5 formulas as raw text is not.
        retry = [
            (repair_tex(tex), display)
            for (tex, display), result in zip(items, results)
            if result is None
        ]
        if retry:
            repaired = self._render_once(retry)
            for index, result in enumerate(results):
                if result is None and repaired:
                    results[index] = repaired.pop(0)
        return results

    def _render_once(self, items: list[tuple[str, bool]]) -> list[str | None]:
        payload = json.dumps(
            [{"tex": tex, "display": display} for tex, display in items], ensure_ascii=False
        )
        try:
            completed = subprocess.run(
                [self._node, str(self._script)],
                input=payload.encode("utf-8"),
                capture_output=True,
                timeout=self._timeout,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return [None] * len(items)
        if completed.returncode != 0:
            return [None] * len(items)
        try:
            rendered = json.loads(completed.stdout.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return [None] * len(items)
        if not isinstance(rendered, list) or len(rendered) != len(items):
            return [None] * len(items)
        return [item if isinstance(item, str) else None for item in rendered]
