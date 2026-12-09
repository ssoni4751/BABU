"""Unit tests for the canonical hierarchical Capability Registry (Phase 2)."""

from pathlib import Path

from babu.auditor import (
    DOMAIN_ACTIONS_REGISTRY as AUDITOR_REGISTRY,
    PreExecutionGatekeeper,
    get_allowed_boundaries as auditor_boundaries,
    get_service_class,
)
from babu.capability_registry import REGISTRY, derive_authorized_actions
from babu.planner import (
    DOMAIN_ACTIONS_REGISTRY as PLANNER_REGISTRY,
    get_allowed_boundaries as planner_boundaries,
)
from babu.tool_discovery import BABU_DIR, generate_inventory


def test_every_enabled_google_action_has_real_handler():
    inv = generate_inventory(BABU_DIR)
    handlers = inv["2_execution_entrypoints_and_workers"]["execute_google_action_handlers"]
    implemented_names = set(handlers.keys())
    for info in handlers.values():
        implemented_names.update(info["aliases"])

    for op in REGISTRY.all_operations(only_enabled=True):
        if op.executor_kind == "google_action":
            assert op.name in implemented_names, f"Enabled op '{op.name}' lacks handler in google_service.execute_google_action"


def test_planned_phantom_actions_are_disabled_for_routing():
    for phantom in ("send_slack", "delete_document", "delete_spreadsheet", "delete_event", "mass_update", "bulk_delete"):
        spec = REGISTRY.get_operation(phantom)
        assert spec is not None
        assert spec.enabled is False

    enabled_names = {op.name for op in REGISTRY.all_operations(only_enabled=True)}
    assert "send_slack" not in enabled_names
    assert "delete_document" not in enabled_names


def test_hierarchical_capability_to_operation_resolution():
    gmail_ops = [op.name for op in REGISTRY.resolve_operations("Communication", "Gmail", domains={"USER"})]
    assert set(gmail_ops) == {"search_gmail", "send_email"}

    # Cross-domain guard: USER domain cannot resolve BUSINESS CRM ops
    crm_as_user = REGISTRY.resolve_operations("Business_Operations", "CRM", domains={"USER"})
    assert crm_as_user == []

    crm_as_biz = [op.name for op in REGISTRY.resolve_operations("Business_Operations", "CRM", domains={"BUSINESS"})]
    assert set(crm_as_biz) == {"crm_query_leads", "crm_book_appointment", "crm_update_lead"}


def test_single_source_of_truth_between_planner_and_auditor():
    assert PLANNER_REGISTRY == AUDITOR_REGISTRY
    gk = PreExecutionGatekeeper()
    assert "delete_document" in gk.supported_actions
    assert "send_email" in gk.supported_actions

    packet = {
        "demand_domains": ["USER"],
        "allowed_departments": ["execution", "pa"],
        "allowed_actions": ["send_email", "post_to_facebook"],
    }
    assert planner_boundaries(packet) == auditor_boundaries(packet)
    _, actions = planner_boundaries(packet)
    assert "send_email" in actions
    assert "post_to_facebook" not in actions
    assert get_service_class("crm_book_appointment") == "B"
    assert get_service_class("delete_document") == "C"
    assert derive_authorized_actions({"BUSINESS"}, ["post_to_facebook", "send_email"]) == ["post_to_facebook"]


def test_greeting_traps_removed_and_short_queries_not_chitchat():
    from babu.planner import classify_intent

    p_hello = classify_intent("hello")
    assert p_hello.topology_mode == "CHITCHAT"

    p_prefixed = classify_intent("hi check my recent emails")
    assert p_prefixed.topology_mode != "CHITCHAT"
    assert "search_gmail" in p_prefixed.allowed_actions

    p_short_who = classify_intent("who am i")
    assert p_short_who.topology_mode != "CHITCHAT"
    assert p_short_who.query_category == "PERSONAL_INFORMATION"

    p_short_health = classify_intent("system health")
    assert p_short_health.topology_mode != "CHITCHAT"
    assert p_short_health.query_category == "SYSTEM_INFORMATION"


def test_capability_resolution_and_packet_override_preservation():
    from babu.planner import IntentPacket, _clone_packet_with, _resolve_capabilities_to_actions

    resolved_ro = _resolve_capabilities_to_actions(
        [{"capability": "Communication", "service": "Gmail"}],
        [],
        {"USER"},
        "READ_ONLY",
    )
    assert resolved_ro == ["search_gmail"]

    resolved_act = _resolve_capabilities_to_actions(
        [{"capability": "Communication", "service": "Gmail"}],
        [],
        {"USER"},
        "APPROVAL_REQUIRED",
    )
    assert set(resolved_act) == {"search_gmail", "send_email"}

    orig = IntentPacket(
        allowed_departments=["execution", "pa"],
        allowed_actions=["post_to_facebook"],
        execution_mode="APPROVAL_REQUIRED",
        demand_domains={"BUSINESS"},
        query_category="BUSINESS_INFORMATION",
        topology_mode="ACTION",
        requested_capabilities=[{"capability": "Publishing", "service": "Facebook_Page"}],
    )
    cloned = _clone_packet_with(orig, allowed_departments=["information", "execution", "pa"])
    assert cloned.demand_domains == {"BUSINESS"}
    assert cloned.query_category == "BUSINESS_INFORMATION"
    assert cloned.topology_mode == "ACTION"
    assert cloned.requested_capabilities == [{"capability": "Publishing", "service": "Facebook_Page"}]


def test_route_after_router_and_approval_helpers():
    from babu.bot import _is_reject_message, classify_review_intent
    from babu.graph import route_after_router

    assert _is_reject_message("2") is False
    assert _is_reject_message("0") is True
    assert classify_review_intent("yesterday") is None
    assert classify_review_intent("approve post") == "approve"

    state = {
        "detected_action": {"action": "send_email", "params": {}},
        "pending_action_notice": "",
        "user_query": "approve",
        "routing_metadata": {"intent_packet": {"topology_mode": "CHITCHAT"}},
    }
    assert route_after_router(state) == "plan"


def test_capability_inquiry_uses_registry_instead_of_constraint_conflict():
    from babu.planner import classify_intent, plan_goal

    packet = classify_intent("Can you send a mail?")
    assert "send_email" in packet.allowed_actions
    graph = plan_goal("Can you send a mail?", intent_packet=packet)
    assert graph.planner_status == "NEEDS_CLARIFICATION"
    assert "to, subject, body" in graph.tasks[0].objective


def test_capabilities_inquiry_short_circuit_and_cache_bypass(monkeypatch):
    from langchain_core.messages import HumanMessage
    import babu.graph as graph_mod
    from babu.gateway import (
        get_live_capabilities_summary,
        is_capability_inquiry,
        is_deterministic_faq_query,
        is_system_aware_query,
    )

    assert is_capability_inquiry("What are your capabilities") is True
    assert is_capability_inquiry("What can you do?") is True
    assert is_capability_inquiry("Can you send a mail?") is False
    assert is_deterministic_faq_query("What are your capabilities") is True
    assert is_system_aware_query("What are your capabilities") is True

    summary = get_live_capabilities_summary()
    assert "Communication" in summary
    assert "search_gmail" in summary
    assert "send_email" in summary
    assert "search_trains" in summary
    assert "send_slack" not in summary

    route_state = {
        "detected_action": None,
        "pending_action_notice": "",
        "user_query": "What are your capabilities",
        "routing_metadata": {
            "intent_packet": {
                "topology_mode": "WALK",
                "query_category": "SYSTEM_INFORMATION",
                "allowed_departments": ["pa"],
                "allowed_actions": [],
            }
        },
    }
    assert graph_mod.route_after_router(route_state) == "pa"

    pa_out = graph_mod.pa_node(
        {
            "messages": [HumanMessage(content="What are your capabilities")],
            "user_query": "What are your capabilities",
            "routing_metadata": route_state["routing_metadata"],
            "session_id": "test_session",
        }
    )
    assert pa_out["is_deterministic_response"] is True
    assert pa_out["tokens"] == {"prompt": 0, "completion": 0, "total": 0}
    assert "BABU LIVE CAPABILITIES & TOOLS" in pa_out["messages"][-1].content

    # Verify planner_node bypasses planned_graphs_cache lookup/save for SYSTEM_INFORMATION capability queries
    executed_sql = []

    class _DummyCursor:
        def execute(self, sql, params=None):
            executed_sql.append(sql)

        def fetchone(self):
            if executed_sql and "planned_graphs_cache" in executed_sql[-1]:
                raise AssertionError("planned_graphs_cache must be bypassed for capability/system queries")
            return (0,)

        def close(self):
            pass

    class _DummyConn:
        def cursor(self):
            return _DummyCursor()

        def commit(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(graph_mod, "get_db_connection", lambda: (_DummyConn(), False))
    monkeypatch.setattr(graph_mod, "log_temporal_event", lambda *a, **kw: None)
    monkeypatch.setattr(graph_mod, "log_execution_ledger_event", lambda *a, **kw: None)

    import babu.planner as planner_mod
    from babu.planner import build_walk_graph

    monkeypatch.setattr(
        planner_mod,
        "plan_goal",
        lambda query, **kw: build_walk_graph(query, goal_id=kw.get("goal_id")),
    )
    plan_res = graph_mod.planner_node(
        {
            "user_query": "What are your capabilities",
            "session_id": "tg_8832681666",
            "active_goal": {"goal_id": "G-TEST-CAPS"},
            "routing_metadata": {
                "intent_packet": {
                    "allowed_departments": ["pa"],
                    "allowed_actions": [],
                    "execution_mode": "READ_ONLY",
                    "demand_domains": ["SYSTEM"],
                    "query_category": "SYSTEM_INFORMATION",
                    "topology_mode": "WALK",
                    "confidence": 0.95,
                    "is_system_query": True,
                }
            },
        }
    )
    # Mock build_walk_graph path? Verify no planned_graphs_cache SQL was executed!
    assert not any("planned_graphs_cache" in sql for sql in executed_sql)
    assert plan_res["goal_graph"]["planner_status"] != "CACHE_MATCH"


def test_deterministic_faq_fast_track_skips_llm_and_planner():
    import babu.graph as graph_mod
    from babu.planner import classify_intent

    for query in ("System health", "Who are you?", "What are your capabilities"):
        packet = classify_intent(query)
        assert packet.model == "rules_engine"
        assert packet.tokens["total"] == 0
        assert packet.query_category == "SYSTEM_INFORMATION"
        assert packet.allowed_departments == ["pa"]

        route = graph_mod.route_after_router(
            {
                "detected_action": None,
                "pending_action_notice": "",
                "user_query": query,
                "routing_metadata": {"intent_packet": packet.to_dict()},
            }
        )
        assert route == "pa"

    multi_route = graph_mod.route_after_router(
        {
            "detected_action": None,
            "pending_action_notice": "",
            "user_query": "Check system health and send an email to alice@example.com",
            "routing_metadata": {"intent_packet": {"topology_mode": "ACTION", "allowed_actions": ["send_email"]}},
        }
    )
    assert multi_route == "plan"



