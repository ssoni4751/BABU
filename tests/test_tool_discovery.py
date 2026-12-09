"""Unit tests for automated code-derived tool discovery (Phase 1)."""

import json
from pathlib import Path

from babu.tool_discovery import BABU_DIR, generate_inventory, render_markdown


def test_generate_inventory_extracts_all_six_sections():
    inv = generate_inventory(BABU_DIR)
    for key in (
        "1_registered_tools",
        "2_execution_entrypoints_and_workers",
        "3_implemented_unregistered_tools",
        "4_legacy_and_phantom_tools",
        "5_external_dependencies",
        "6_authorization_and_approval_mappings",
    ):
        assert key in inv


def test_inventory_detects_real_and_phantom_tools():
    inv = generate_inventory(BABU_DIR)
    handlers = inv["2_execution_entrypoints_and_workers"]["execute_google_action_handlers"]
    for expected in ("send_email", "search_gmail", "create_event", "post_to_facebook", "crm_query_leads", "system_status"):
        assert expected in handlers

    phantom = set(inv["4_legacy_and_phantom_tools"]["phantom_registered_actions"])
    assert {"send_slack", "delete_document", "bulk_delete"}.issubset(phantom)

    railway = {item["name"] for item in inv["3_implemented_unregistered_tools"]["railway_service"]}
    assert {"search_trains", "check_seat_availability", "get_pnr_status"}.issubset(railway)


def test_inventory_json_and_markdown_render_cleanly(tmp_path: Path):
    inv = generate_inventory(BABU_DIR)
    md = render_markdown(inv)
    assert "# BABU Code-Derived Tool & Capability Inventory" in md
    assert "| `send_email`" in md
    json.dumps(inv)
