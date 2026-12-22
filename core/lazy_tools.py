"""Read literal tool metadata without executing optional module imports.

Dynamic declarations retain the legacy import path. This is a startup
optimization, not a sandbox: user-installed plugins remain trusted Python code.
"""
import ast
import importlib.util
import sys
import threading
from types import SimpleNamespace

_IMPORT_LOCK = threading.RLock()


def load_module(name, path):
    with _IMPORT_LOCK:
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load {path.name}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
        return module


def literal_module(path, declaration, invoke):
    """None means dynamic metadata; a namespace with no TOOL means a helper."""
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    assignments = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
                   for target in node.targets if isinstance(target, ast.Name)}
    value = assignments.get(declaration)
    if value is None:
        return SimpleNamespace() if declaration == "TOOL" else None
    try:
        if declaration == "TOOL":
            if not isinstance(value, ast.Dict):
                return None
            fields = {ast.literal_eval(k): v for k, v in zip(value.keys, value.values)}
            handler = fields.pop("handler")
            if not isinstance(handler, ast.Name):
                return None
            metadata = {key: ast.literal_eval(node) for key, node in fields.items()}
            metadata["handler"] = invoke
            return SimpleNamespace(TOOL=metadata)
        metadata = ast.literal_eval(value)
        settings = ast.literal_eval(assignments["PLUGIN_SETTINGS"]) if "PLUGIN_SETTINGS" in assignments else None
        if not any(isinstance(node, ast.FunctionDef) and node.name == "run" for node in tree.body):
            return None
        return SimpleNamespace(PLUGIN=metadata, PLUGIN_SETTINGS=settings, run=invoke)
    except (ValueError, TypeError, KeyError):
        return None
