"""Antigravity `run_workflow` top-level entrypoint for Skill Engineering P4-P7.

Invoke via:
  run_workflow(
      ScriptPath="~/.gemini/config/plugins/eng-flow/workflows/entrypoints/skill_eval.workflow",
      Args={
          "skill_name": "my-skill",
          "skill_dir": "/abs/path/to/my-skill",
          "eval_workspace": "/abs/path/to/eval-ws",
          "eval_prompts": ["..."],
      },
      Description="Skill Engineering P4-P7 evaluation and release gate",
  )
"""

import importlib.util
import json
import os
from pathlib import Path

_wf_args = globals().get("args") or {}
_explicit_root = _wf_args.get("plugin_root") if isinstance(_wf_args, dict) else None
if _explicit_root:
    _plugin_root = Path(str(_explicit_root)).resolve()
elif os.environ.get("ENG_FLOW_PLUGIN_ROOT", "").strip():
    _plugin_root = Path(os.environ["ENG_FLOW_PLUGIN_ROOT"].strip()).resolve()
elif isinstance(globals().get("__file__"), str) and globals()["__file__"]:
    _plugin_root = Path(globals()["__file__"]).resolve().parents[2]
else:
    _plugin_root = (Path.home() / ".gemini" / "config" / "plugins" / "eng-flow").resolve()

_module_path = _plugin_root / "workflows" / "skill_eval_workflow.py"
_spec = importlib.util.spec_from_file_location("_eng_flow_skill_eval_wf", str(_module_path))
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"Failed to load workflow module: {_module_path}")
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_runtime_ctx = dict(globals())
if isinstance(_wf_args, dict) and "plugin_root" not in _wf_args:
    _runtime_ctx["args"] = {**_wf_args, "plugin_root": str(_plugin_root)}

_report = await _mod.execute_in_runtime(_runtime_ctx)
print(json.dumps(_report, indent=2, ensure_ascii=False))
