# -*- mode: python ; coding: utf-8 -*-
# Reuse full asset/path/DLL rules, with explicit optional-package exclusions.
from pathlib import Path
AW_LIGHTWEIGHT = True
_source = Path(SPECPATH) / "AssistantWorker.spec"
exec(compile(_source.read_text(encoding="utf-8-sig"), str(_source), "exec"))
