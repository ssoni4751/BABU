"""
tool_discovery.py — Automated Code-Derived Tool & Capability Inventory for BABU

Statically inspects BABU's Python source modules and E0 JSON configurations
using Python's ``ast`` module (zero network calls, zero import side-effects)
to produce a factual inventory covering:
  1. All registered tools and their definitions across governance/router modules.
  2. All execution entry points, dispatch targets, signatures, and worker mappings.
  3. Implemented/imported tools not registered in action registries.
  4. Legacy, unused, or phantom (registered-but-unimplemented) tools.
  5. External API dependencies and current configuration presence (booleans only).
  6. Existing authorization domains, Service Class (A/B/C), and approval mappings.

Usage:
    python -m babu.tool_discovery
    python -m babu.tool_discovery --check
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

BABU_DIR = Path(__file__).resolve().parent
DEFAULT_JSON_OUT = BABU_DIR / "registry_inventory.json"
DEFAULT_MD_OUT = BABU_DIR / "TOOL_INVENTORY.md"


def _parse_ast(path: Path) -> ast.Module:
    """Parse a Python source file into an AST."""
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _literal_strings(node: ast.AST) -> List[str]:
    """Collect string literals from an AST list/set/tuple/dict keys node."""
    if isinstance(node, (ast.List, ast.Set, ast.Tuple)):
        return [
            elt.value
            for elt in node.elts
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
        ]
    if isinstance(node, ast.Dict):
        return [
            k.value
            for k in node.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        ]
    return []


def _extract_dict_of_sets(tree: ast.Module, var_name: str) -> Dict[str, List[str]]:
    """Extract a top-level Dict[str, Set[str]] assignment such as DOMAIN_ACTIONS_REGISTRY."""
    for node in tree.body:
        target_name = None
        value_node = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_name = node.targets[0].id
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value_node = node.value
        if target_name == var_name and isinstance(value_node, ast.Dict):
            out: Dict[str, List[str]] = {}
            for k, v in zip(value_node.keys, value_node.values):
                if isinstance(k, ast.Constant) and isinstance(k.value, str):
                    out[k.value] = sorted(_literal_strings(v))
            return out
    return {}


def _extract_func_defs(path: Path) -> Dict[str, Dict[str, Any]]:
    """Extract top-level function definitions, signatures, docstrings, and param calls."""
    tree = _parse_ast(path)
    funcs: Dict[str, Dict[str, Any]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = node.args
        pos_names = [a.arg for a in args.posonlyargs + args.args if a.arg != "self"]
        num_defaults = len(args.defaults)
        split_idx = len(pos_names) - num_defaults
        required = pos_names[:split_idx]
        optional = pos_names[split_idx:]
        for kw, kw_def in zip(args.kwonlyargs, args.kw_defaults):
            if kw_def is None:
                required.append(kw.arg)
            else:
                optional.append(kw.arg)
        doc = ast.get_docstring(node) or ""
        first_doc = doc.strip().splitlines()[0] if doc.strip() else ""
        funcs[node.name] = {
            "module": path.name,
            "line": node.lineno,
            "is_async": isinstance(node, ast.AsyncFunctionDef),
            "required_args": required,
            "optional_args": optional,
            "docstring": first_doc,
        }
    return funcs


def _extract_execute_google_action_branches(google_path: Path) -> Dict[str, Dict[str, Any]]:
    """Inspect `execute_google_action` AST to map each handled action to target functions and params."""
    tree = _parse_ast(google_path)
    all_google_funcs = _extract_func_defs(google_path)
    exec_fn = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "execute_google_action"),
        None,
    )
    if exec_fn is None:
        return {}

    branches: Dict[str, Dict[str, Any]] = {}

    def _actions_from_test(test: ast.AST) -> List[str]:
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
            op = test.ops[0]
            comp = test.comparators[0]
            if isinstance(op, ast.Eq) and isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                return [comp.value]
            if isinstance(op, ast.In):
                return _literal_strings(comp)
        return []

    def _collect_branch_details(stmts: List[ast.stmt]) -> Tuple[List[str], List[str], List[str]]:
        called_funcs: List[str] = []
        param_keys: List[str] = []
        imported_modules: List[str] = []
        for stmt in stmts:
            for sub in ast.walk(stmt):
                if isinstance(sub, ast.ImportFrom) and sub.module:
                    imported_modules.append(sub.module.lstrip("."))
                elif isinstance(sub, ast.Call):
                    if isinstance(sub.func, ast.Name):
                        called_funcs.append(sub.func.id)
                    elif (
                        isinstance(sub.func, ast.Attribute)
                        and isinstance(sub.func.value, ast.Name)
                        and sub.func.value.id == "params"
                        and sub.func.attr == "get"
                        and sub.args
                        and isinstance(sub.args[0], ast.Constant)
                        and isinstance(sub.args[0].value, str)
                    ):
                        param_keys.append(sub.args[0].value)
        return (
            list(dict.fromkeys(called_funcs)),
            list(dict.fromkeys(param_keys)),
            list(dict.fromkeys(imported_modules)),
        )

    def _walk_if_chain(if_node: ast.If) -> None:
        action_names = _actions_from_test(if_node.test)
        called_funcs, param_keys, imported_mods = _collect_branch_details(if_node.body)
        if action_names:
            canonical = action_names[0]
            aliases = action_names[1:]
            # Identify the domain target helper (excluding stdlib helpers like int/str)
            helper_candidates = [
                f for f in called_funcs if f not in {"print", "int", "str", "bool", "len", "any", "all"}
            ]
            helper_sig = None
            for h in helper_candidates:
                if h in all_google_funcs:
                    helper_sig = all_google_funcs[h]
                    break
            branches[canonical] = {
                "canonical_action": canonical,
                "aliases": aliases,
                "line": if_node.lineno,
                "param_keys_read": param_keys,
                "called_functions": helper_candidates,
                "imported_modules": imported_mods,
                "target_signature": helper_sig,
            }
        if len(if_node.orelse) == 1 and isinstance(if_node.orelse[0], ast.If):
            _walk_if_chain(if_node.orelse[0])

    for stmt in exec_fn.body:
        if isinstance(stmt, ast.If):
            _walk_if_chain(stmt)

    return branches


def _extract_auditor_metadata(auditor_path: Path) -> Dict[str, Any]:
    """Extract DOMAIN_ACTIONS_REGISTRY, supported_actions, and Class A/B/C sets from auditor.py."""
    tree = _parse_ast(auditor_path)
    registry = _extract_dict_of_sets(tree, "DOMAIN_ACTIONS_REGISTRY")

    supported_actions: List[str] = []
    class_a: List[str] = []
    class_c: List[str] = []
    universal_lookups: List[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and target.attr == "supported_actions"
                ):
                    supported_actions = sorted(_literal_strings(node.value))
                elif isinstance(target, ast.Name) and target.id == "class_a":
                    class_a = sorted(_literal_strings(node.value))
                elif isinstance(target, ast.Name) and target.id == "class_c":
                    class_c = sorted(_literal_strings(node.value))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "update"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "authorized_registry"
            and node.args
        ):
            universal_lookups = sorted(_literal_strings(node.args[0]))

    return {
        "domain_actions_registry": registry,
        "supported_actions": supported_actions,
        "universal_lookups": universal_lookups,
        "class_a_explicit": class_a,
        "class_c_explicit": class_c,
    }


def _extract_planner_metadata(planner_path: Path) -> Dict[str, Any]:
    """Extract DOMAIN_ACTIONS_REGISTRY and universal_lookups from planner.py."""
    tree = _parse_ast(planner_path)
    registry = _extract_dict_of_sets(tree, "DOMAIN_ACTIONS_REGISTRY")
    universal_lookups: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            t = node.targets[0]
            if isinstance(t, ast.Name) and t.id == "universal_lookups":
                universal_lookups = sorted(_literal_strings(node.value))
                break
    return {
        "domain_actions_registry": registry,
        "universal_lookups": universal_lookups,
    }


def _extract_departments_and_workers(dept_path: Path, workers_path: Path) -> Dict[str, Any]:
    """Extract DepartmentHead subclasses and their dispatch modes."""
    tree = _parse_ast(dept_path)
    heads: List[Dict[str, Any]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            dept_name = None
            methods: List[str] = []
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    methods.append(item.name)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name) and item.target.id == "name":
                    if isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
                        dept_name = item.value.value
                elif isinstance(item, ast.Assign) and len(item.targets) == 1 and isinstance(item.targets[0], ast.Name) and item.targets[0].id == "name":
                    if isinstance(item.value, ast.Constant) and isinstance(item.value.value, str):
                        dept_name = item.value.value
            if node.name.endswith("Head"):
                heads.append({
                    "class": node.name,
                    "department": dept_name or node.name.lower(),
                    "line": node.lineno,
                    "docstring": (ast.get_docstring(node) or "").strip().splitlines()[0] if ast.get_docstring(node) else "",
                    "methods": methods,
                    "execution_mode": "programmatic_google_action" if node.name == "ExecutionHead" else ("passthrough_pa" if node.name == "PAHead" else "llm_worker"),
                })
    worker_funcs = _extract_func_defs(workers_path)
    return {"department_heads": heads, "worker_entrypoints": worker_funcs}


def _extract_bot_entry_points(bot_path: Path, public_bot_path: Path) -> Dict[str, Any]:
    """Extract Telegram commands, HTTP routes, and legacy MAKE_ACTIONS from bot.py & public_bot.py."""
    bot_text = bot_path.read_text(encoding="utf-8")
    pub_text = public_bot_path.read_text(encoding="utf-8")

    # Telegram commands in bootstrap.py or bot.py
    bootstrap_text = (BABU_DIR / "bootstrap.py").read_text(encoding="utf-8")
    private_tg_commands = sorted(set(re.findall(r'\("([a-z_]+)",\s*bot_module\.cmd_[a-z_]+\)', bootstrap_text)))
    public_tg_commands = sorted(set(re.findall(r'CommandHandler\("([a-z_]+)"', pub_text)))

    # HTTP routes in HealthHandler
    http_paths = sorted(set(re.findall(r'(?:path|self\.path)\s*(?:==|in\s*\()\s*["\'](/[^"\']*)["\']', bot_text)))
    # Also pick up tuple matches like ("/crm", "/crm/")
    for tup_match in re.findall(r'(?:path|self\.path)\s+in\s+\(([^)]+)\)', bot_text):
        for p in re.findall(r'["\'](/[^"\']*)["\']', tup_match):
            if p not in http_paths:
                http_paths.append(p)
    http_paths = sorted(set(http_paths))

    bot_tree = _parse_ast(bot_path)
    make_actions = {}
    for node in bot_tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "MAKE_ACTIONS" and isinstance(node.value, ast.Dict):
                for k, v in zip(node.value.keys, node.value.values):
                    if isinstance(k, ast.Constant) and isinstance(v, ast.Constant):
                        make_actions[str(k.value)] = str(v.value)

    return {
        "private_telegram_commands": private_tg_commands,
        "public_telegram_commands": public_tg_commands,
        "http_endpoints": http_paths,
        "legacy_make_actions": make_actions,
    }


def _extract_env_dependencies(babu_dir: Path) -> Dict[str, Any]:
    """Scan babu/*.py for os.environ accesses and compare with current env presence (booleans only)."""
    env_refs: Dict[str, Set[str]] = {}
    pattern = re.compile(r'os\.environ(?:\.get\(\s*|\[\s*)["\']([A-Z0-9_]+)["\']')
    for py_file in sorted(babu_dir.glob("*.py")):
        if py_file.name.startswith("test_"):
            continue
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        for match in pattern.findall(text):
            env_refs.setdefault(match, set()).add(py_file.name)

    # Also inspect google_service SCOPES & awareness SERVICE_REGISTRY
    awareness_tree = _parse_ast(babu_dir / "awareness.py")
    awareness_services: List[str] = []
    for node in awareness_tree.body:
        target_id = None
        val = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target_id, val = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_id, val = node.target.id, node.value
        if target_id == "SERVICE_REGISTRY" and isinstance(val, ast.Dict):
            awareness_services = _literal_strings(val)

    # Load .env if python-dotenv is present so status reflects workspace config accurately
    try:
        from dotenv import load_dotenv
        load_dotenv(babu_dir.parent / ".env")
    except Exception:
        pass

    env_status = {
        var: {
            "configured": bool(os.environ.get(var)),
            "referenced_in": sorted(files),
        }
        for var, files in sorted(env_refs.items())
    }
    creds_present = (babu_dir / "credentials.json").exists() or (babu_dir.parent / "credentials.json").exists()
    token_present = (babu_dir / "token.json").exists() or (babu_dir.parent / "token.json").exists()

    return {
        "environment_variables": env_status,
        "google_oauth_files": {
            "credentials_json_present": creds_present,
            "token_json_present": token_present,
        },
        "awareness_service_registry": awareness_services,
    }


def _classify_service_class_static(action: str, class_a: Set[str], class_c: Set[str]) -> str:
    """Mirror auditor.get_service_class deterministically."""
    if action in class_c or any(action.startswith(p) for p in ("delete_", "bulk_delete", "purge_", "drop_")):
        return "C"
    if action in class_a or any(action.startswith(p) for p in ("search_", "read_", "get_", "list_", "fetch_")):
        return "A"
    return "B"


def generate_inventory(babu_dir: Path = BABU_DIR) -> Dict[str, Any]:
    """Generate the complete 6-part code-derived tool and capability inventory."""
    planner_meta = _extract_planner_metadata(babu_dir / "planner.py")
    auditor_meta = _extract_auditor_metadata(babu_dir / "auditor.py")
    gov_tree = _parse_ast(babu_dir / "governance.py")
    e0_const = json.loads((babu_dir / "e0" / "constitution.json").read_text(encoding="utf-8"))
    exec_branches = _extract_execute_google_action_branches(babu_dir / "google_service.py")
    dept_workers = _extract_departments_and_workers(babu_dir / "departments.py", babu_dir / "workers.py")
    bot_entries = _extract_bot_entry_points(babu_dir / "bot.py", babu_dir / "public_bot.py")
    deps = _extract_env_dependencies(babu_dir)

    # Gather all implemented candidate functions from domain service modules
    service_modules = {
        "google_service.py": _extract_func_defs(babu_dir / "google_service.py"),
        "railway_service.py": _extract_func_defs(babu_dir / "railway_service.py"),
        "crm_service.py": _extract_func_defs(babu_dir / "crm_service.py"),
        "social_media.py": _extract_func_defs(babu_dir / "social_media.py"),
        "services.py": _extract_func_defs(babu_dir / "services.py"),
    }

    # Aggregate registered action names across every source
    planner_reg_flat = {a for acts in planner_meta["domain_actions_registry"].values() for a in acts}
    auditor_reg_flat = {a for acts in auditor_meta["domain_actions_registry"].values() for a in acts}
    supported_set = set(auditor_meta["supported_actions"])
    e0_boundaries = set(e0_const.get("execution_boundaries", []))
    e0_mandatory_approval = set(e0_const.get("mandatory_human_approval", []))
    make_set = set(bot_entries["legacy_make_actions"].keys())

    all_registered = sorted(planner_reg_flat | auditor_reg_flat | supported_set | e0_boundaries | make_set)

    # Map every action alias in execute_google_action to its canonical action
    alias_to_canonical: Dict[str, str] = {}
    for canonical, info in exec_branches.items():
        alias_to_canonical[canonical] = canonical
        for alias in info["aliases"]:
            alias_to_canonical[alias] = canonical

    # Categorize registered actions: implemented vs phantom
    implemented_registered: List[str] = []
    phantom_registered: List[str] = []
    department_only_registered: List[str] = []

    department_helper_names = {"search_profile", "web_search", "wikipedia_search"}
    for act in all_registered:
        if act in alias_to_canonical:
            implemented_registered.append(act)
        elif act in department_helper_names:
            department_only_registered.append(act)
        else:
            phantom_registered.append(act)

    # Identify real domain functions in railway/crm/social/services not registered as actions
    unregistered_live_tools: Dict[str, List[Dict[str, Any]]] = {
        "railway_service": [
            info | {"name": fn}
            for fn, info in service_modules["railway_service.py"].items()
            if fn in {"search_trains", "check_seat_availability", "get_pnr_status", "register_tracked_pnr", "poll_tracked_pnrs", "try_handle_railway_natural_query"}
        ],
        "services_retrieval": [
            info | {"name": fn}
            for fn, info in service_modules["services.py"].items()
            if fn in {"web_search", "wikipedia_search", "search_knowledge", "search_profile", "get_profile_fact_answer", "retrieve_system_memory_via_sql", "retrieve_k0_memory", "get_daily_activity_summary"}
        ],
        "social_media_ops": [
            info | {"name": fn}
            for fn, info in service_modules["social_media.py"].items()
            if fn in {"generate_daily_post", "generate_pillow_graphic", "generate_catalog_poster", "generate_flux_graphic", "send_facebook_messenger_reply", "generate_conversational_dm_response", "generate_comment_reply"}
        ],
        "crm_ops": [
            info | {"name": fn}
            for fn, info in service_modules["crm_service.py"].items()
            if fn in {"get_selective_knowledge_slice", "check_slot_availability", "ingest_lead", "get_crm_pipeline_data", "format_telegram_crm_digest"}
        ],
    }

    # Build Authorization & Approval table for every registered tool
    class_a_set = set(auditor_meta["class_a_explicit"])
    class_c_set = set(auditor_meta["class_c_explicit"])
    auth_mappings: List[Dict[str, Any]] = []
    for act in all_registered:
        domains = sorted(
            d for d, acts in auditor_meta["domain_actions_registry"].items() if act in acts
        )
        if not domains and act in auditor_meta["universal_lookups"]:
            domains = ["UNIVERSAL_LOOKUP"]
        s_class = _classify_service_class_static(act, class_a_set, class_c_set)
        auth_mappings.append({
            "action": act,
            "domains": domains,
            "service_class": s_class,
            "in_e0_boundaries": act in e0_boundaries,
            "in_e0_mandatory_approval": act in e0_mandatory_approval,
            "in_auditor_supported": act in supported_set,
            "in_planner_registry": act in planner_reg_flat,
            "implemented_in_executor": act in alias_to_canonical,
            "department_helper_only": act in department_only_registered,
        })

    # Legacy / clutter artifacts observed directly in babu/
    legacy_or_unused = {
        "phantom_registered_actions": phantom_registered,
        "legacy_bot_constructs": ["MAKE_ACTIONS (babu/bot.py)", "detect_action (babu/bot.py)"],
        "unwired_entrypoints": ["babu/web_api.py (FastAPI superseded by HealthHandler /api/public_chat)", "babu/main.py (stub)"],
        "standalone_pdf_scripts": ["babu/generate_pdf.py", "babu/generate_daily_summary_pdf.py", "babu/generate_telemetry_pdf.py"],
        "registry_drift": {
            "planner_only_actions": sorted(planner_reg_flat - auditor_reg_flat),
            "auditor_only_actions": sorted(auditor_reg_flat - planner_reg_flat),
            "e0_typo_aliases": [a for a in e0_boundaries if a not in alias_to_canonical and a in {"create_calendar_event"}],
        },
    }

    return {
        "1_registered_tools": {
            "planner_domain_registry": planner_meta["domain_actions_registry"],
            "auditor_domain_registry": auditor_meta["domain_actions_registry"],
            "auditor_supported_actions": auditor_meta["supported_actions"],
            "universal_lookups": auditor_meta["universal_lookups"],
            "e0_execution_boundaries": sorted(e0_boundaries),
            "total_unique_registered_names": len(all_registered),
            "implemented_registered_names": implemented_registered,
            "department_only_registered_names": department_only_registered,
        },
        "2_execution_entrypoints_and_workers": {
            "execute_google_action_handlers": exec_branches,
            "departments": dept_workers["department_heads"],
            "worker_functions": dept_workers["worker_entrypoints"],
            "channel_entrypoints": bot_entries,
        },
        "3_implemented_unregistered_tools": unregistered_live_tools,
        "4_legacy_and_phantom_tools": legacy_or_unused,
        "5_external_dependencies": deps,
        "6_authorization_and_approval_mappings": auth_mappings,
    }


def render_markdown(inv: Dict[str, Any]) -> str:
    """Render the code-derived inventory dictionary into a clean Markdown report."""
    lines: List[str] = [
        "# BABU Code-Derived Tool & Capability Inventory",
        "",
        "> Auto-generated by `python -m babu.tool_discovery` via static AST inspection of `babu/`.",
        "",
        "## 1. Registered Tools Summary",
        "",
        f"- **Total unique registered names across planner/auditor/E0/Make:** `{inv['1_registered_tools']['total_unique_registered_names']}`",
        f"- **Implemented in `execute_google_action`:** `{len(inv['1_registered_tools']['implemented_registered_names'])}`",
        f"- **Department-helper only (`search_profile`, `web_search`, `wikipedia_search`):** `{len(inv['1_registered_tools']['department_only_registered_names'])}`",
        f"- **Phantom / Unimplemented registered names:** `{len(inv['4_legacy_and_phantom_tools']['phantom_registered_actions'])}` -> `{inv['4_legacy_and_phantom_tools']['phantom_registered_actions']}`",
        "",
        "## 2. Execution Entry Points (`execute_google_action` Handlers)",
        "",
        "| Canonical Action | Aliases | Params Read | Target Function | Module |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for act, info in inv["2_execution_entrypoints_and_workers"]["execute_google_action_handlers"].items():
        aliases = ", ".join(info["aliases"]) or "-"
        params = ", ".join(info["param_keys_read"]) or "-"
        target = ", ".join(info["called_functions"][:2]) or "-"
        mods = ", ".join(info["imported_modules"]) or "google_service"
        lines.append(f"| `{act}` | `{aliases}` | `{params}` | `{target}` | `{mods}` |")

    lines.extend([
        "",
        "### Department Heads",
        "",
        "| Department | Class | Execution Mode |",
        "| :--- | :--- | :--- |",
    ])
    for d in inv["2_execution_entrypoints_and_workers"]["departments"]:
        lines.append(f"| `{d['department']}` | `{d['class']}` | `{d['execution_mode']}` |")

    lines.extend([
        "",
        "## 3. Implemented Tools Not Registered in Action Registries",
        "",
    ])
    for group, items in inv["3_implemented_unregistered_tools"].items():
        names = ", ".join(f"`{i['name']}`" for i in items)
        lines.append(f"- **{group}:** {names}")

    lines.extend([
        "",
        "## 4. Legacy, Unused & Phantom Tools",
        "",
        f"- **Phantom registered names (no runtime handler):** {', '.join(f'`{x}`' for x in inv['4_legacy_and_phantom_tools']['phantom_registered_actions'])}",
        f"- **Legacy constructs:** {', '.join(inv['4_legacy_and_phantom_tools']['legacy_bot_constructs'])}",
        f"- **Unwired entrypoints:** {', '.join(inv['4_legacy_and_phantom_tools']['unwired_entrypoints'])}",
        f"- **E0 typo aliases:** `{inv['4_legacy_and_phantom_tools']['registry_drift']['e0_typo_aliases']}`",
        "",
        "## 5. External API Dependencies & Env Presence",
        "",
        "| Env Variable | Configured | Referenced In |",
        "| :--- | :--- | :--- |",
    ])
    for var, meta in inv["5_external_dependencies"]["environment_variables"].items():
        status = "YES" if meta["configured"] else "NO"
        refs = ", ".join(meta["referenced_in"])
        lines.append(f"| `{var}` | `{status}` | {refs} |")

    lines.extend([
        "",
        "## 6. Authorization & Approval Mappings",
        "",
        "| Action | Domains | Class | E0 Mandatory | Auditor Supported | Implemented |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ])
    for row in inv["6_authorization_and_approval_mappings"]:
        doms = ", ".join(row["domains"]) or "-"
        impl = "YES" if row["implemented_in_executor"] else ("DEPT_ONLY" if row["department_helper_only"] else "NO")
        lines.append(
            f"| `{row['action']}` | `{doms}` | `{row['service_class']}` | `{row['in_e0_mandatory_approval']}` | `{row['in_auditor_supported']}` | `{impl}` |"
        )
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Generate code-derived BABU tool inventory.")
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify inventory drift (reports phantom actions and exits non-zero only on extraction failure).",
    )
    args = parser.parse_args(argv)

    inv = generate_inventory(BABU_DIR)
    args.json_out.write_text(json.dumps(inv, indent=2, ensure_ascii=False), encoding="utf-8")
    args.md_out.write_text(render_markdown(inv), encoding="utf-8")

    phantom = inv["4_legacy_and_phantom_tools"]["phantom_registered_actions"]
    print(
        f"[TOOL DISCOVERY] Wrote {args.json_out.name} and {args.md_out.name} | "
        f"handlers={len(inv['2_execution_entrypoints_and_workers']['execute_google_action_handlers'])} | "
        f"phantom={len(phantom)}",
        flush=True,
    )
    if args.check and phantom:
        print(f"[TOOL DISCOVERY CHECK] Phantom registered actions without executor handler: {phantom}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
