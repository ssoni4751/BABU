"""
capability_registry.py — Canonical Hierarchical Capability Registry for BABU

Organizes BABU's actual implemented tools into a 3-level hierarchy:
    Capability -> Service -> OperationSpec

Separates:
  - Code-derived facts (signatures, params, executor_kind, dependencies)
  - Validated semantic metadata (capability/service descriptions, limits)
  - Authoritative human governance (domain, service_class A/B/C, approval_policy, enabled)

Serves as the single source of truth for planner.py, auditor.py, and governance.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Set, Tuple

VALID_DOMAINS: Set[str] = {"USER", "SYSTEM", "BUSINESS"}


@dataclass(frozen=True)
class OperationSpec:
    """Canonical specification for a single executable or helper operation."""

    name: str
    capability: str
    service: str
    description: str
    department: str
    domain: str                         # "USER" | "SYSTEM" | "BUSINESS"
    service_class: str                  # "A" (read) | "B" (mutate) | "C" (destructive)
    approval_policy: str                # "AUTO" | "APPROVAL_REQUIRED" | "DOUBLE_CONFIRMATION"
    required_params: Tuple[str, ...] = ()
    optional_params: Tuple[str, ...] = ()
    dependencies: Tuple[str, ...] = ()
    operational_limits: Tuple[str, ...] = ()
    aliases: Tuple[str, ...] = ()
    enabled: bool = True
    universal_lookup: bool = False
    executor_kind: str = "google_action"  # "google_action" | "department_helper" | "railway" | "planned"


# Canonical operation definitions grounded in BABU's Phase 1 code-derived inventory.
_OPERATIONS: Tuple[OperationSpec, ...] = (
    # ── Communication ────────────────────────────────────────────────────────
    OperationSpec(
        name="search_gmail",
        capability="Communication",
        service="Gmail",
        description="Search and read matching Gmail messages (sender, subject, date, snippet).",
        department="execution",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        optional_params=("query", "max_results"),
        dependencies=("google_oauth",),
        operational_limits=("Max 5 results by default; read-only metadata + snippet.",),
        universal_lookup=True,
    ),
    OperationSpec(
        name="send_email",
        capability="Communication",
        service="Gmail",
        description="Send an email (optionally with file/image attachment) via Gmail.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("to", "subject", "body"),
        optional_params=("image_path", "file_path"),
        dependencies=("google_oauth",),
        operational_limits=("Rejects placeholder recipient/body text.",),
    ),
    OperationSpec(
        name="send_slack",
        capability="Communication",
        service="Messaging",
        description="Send a Slack channel or direct message (planned, not yet implemented).",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("channel", "message"),
        dependencies=("slack_webhook",),
        enabled=False,
        executor_kind="planned",
    ),

    # ── Google Workspace ─────────────────────────────────────────────────────
    OperationSpec(
        name="create_event",
        aliases=("create_calendar_event",),
        capability="Google_Workspace",
        service="Calendar",
        description="Schedule a Google Calendar event in IST timezone.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("title", "date", "time"),
        optional_params=("duration", "description"),
        dependencies=("google_oauth",),
        operational_limits=("Defaults to Asia/Kolkata timezone and 1 hour duration.",),
    ),
    OperationSpec(
        name="delete_event",
        capability="Google_Workspace",
        service="Calendar",
        description="Delete a Google Calendar event (planned Class C operation).",
        department="execution",
        domain="USER",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        required_params=("event_id",),
        dependencies=("google_oauth",),
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="create_doc",
        capability="Google_Workspace",
        service="Docs",
        description="Create a new Google Doc with title and body content.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("title", "content"),
        dependencies=("google_oauth",),
    ),
    OperationSpec(
        name="delete_document",
        capability="Google_Workspace",
        service="Docs",
        description="Delete a Google Doc (planned Class C operation).",
        department="execution",
        domain="USER",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        required_params=("document_id",),
        dependencies=("google_oauth",),
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="search_sheet",
        capability="Google_Workspace",
        service="Sheets",
        description="Search rows inside a named Google Sheet (e.g., Contacts).",
        department="execution",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("query",),
        optional_params=("sheet_name",),
        dependencies=("google_oauth",),
        operational_limits=("Reads Sheet1!A1:Z range; fuzzy Drive fallback if exact sheet name missing.",),
        universal_lookup=True,
    ),
    OperationSpec(
        name="log_to_sheet",
        capability="Google_Workspace",
        service="Sheets",
        description="Append structured row data to a Google Sheet.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("sheet_name", "data"),
        dependencies=("google_oauth",),
    ),
    OperationSpec(
        name="delete_spreadsheet",
        capability="Google_Workspace",
        service="Sheets",
        description="Delete a Google Spreadsheet (planned Class C operation).",
        department="execution",
        domain="USER",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        required_params=("spreadsheet_id",),
        dependencies=("google_oauth",),
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="create_task",
        capability="Google_Workspace",
        service="Tasks",
        description="Create a task in Google Tasks with optional due date and notes.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("title",),
        optional_params=("due_date", "notes"),
        dependencies=("google_oauth",),
    ),
    OperationSpec(
        name="upload_to_drive",
        capability="Google_Workspace",
        service="Drive",
        description="Upload a local file or generated text report to a Google Drive folder.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        optional_params=("file_path", "filename", "filecontent", "folder_name"),
        dependencies=("google_oauth",),
    ),
    OperationSpec(
        name="copy_photos_to_drive",
        capability="Google_Workspace",
        service="Drive",
        description="Copy categorized media from Google Photos into a Google Drive folder.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        optional_params=("category", "folder_name"),
        dependencies=("google_oauth",),
        operational_limits=("Requires Google Photos + Drive OAuth scopes.",),
    ),
    OperationSpec(
        name="copy_contacts_to_drive",
        capability="Google_Workspace",
        service="Drive",
        description="Export Google Contacts into a Google Sheet in Google Drive.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        optional_params=("sheet_name",),
        dependencies=("google_oauth",),
    ),

    # ── Research & Information ───────────────────────────────────────────────
    OperationSpec(
        name="web_search",
        capability="Research_Information",
        service="Web",
        description="Search public web sources via Tavily with DuckDuckGo and Wikipedia fallback.",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("query",),
        optional_params=("max_results",),
        dependencies=("tavily_or_ddgs",),
        operational_limits=("Blocked for private personal/business data queries; 12h cache.",),
        universal_lookup=True,
        executor_kind="department_helper",
    ),
    OperationSpec(
        name="wikipedia_search",
        capability="Research_Information",
        service="Web",
        description="Retrieve factual summaries from Wikipedia.",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("query",),
        optional_params=("max_results",),
        universal_lookup=True,
        executor_kind="department_helper",
    ),
    OperationSpec(
        name="search_image",
        capability="Research_Information",
        service="Web",
        description="Search DuckDuckGo for public images matching a topic query.",
        department="execution",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("query",),
        dependencies=("ddgs",),
        universal_lookup=True,
    ),
    OperationSpec(
        name="search_profile",
        capability="Research_Information",
        service="Profile_Memory",
        description="Search the owner's local user profile (family, address, contact details).",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("query",),
        dependencies=("user_profile_json",),
        executor_kind="department_helper",
    ),

    # ── Business Operations (CRM & Facebook Engagement) ──────────────────────
    OperationSpec(
        name="crm_query_leads",
        aliases=("get_crm_leads",),
        capability="Business_Operations",
        service="CRM",
        description="Query active client leads from the Anshu Consultancy CRM pipeline.",
        department="execution",
        domain="BUSINESS",
        service_class="A",
        approval_policy="AUTO",
        optional_params=("limit",),
        dependencies=("database",),
    ),
    OperationSpec(
        name="crm_book_appointment",
        aliases=("commit_crm_appointment",),
        capability="Business_Operations",
        service="CRM",
        description="Book a client consultation slot (Mon-Sat 11 AM-6 PM IST) and alert owner.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("lead_id", "date", "time"),
        optional_params=("purpose", "notes"),
        dependencies=("database",),
        operational_limits=("Enforces IST Mon-Sat 11:00-18:00 hours and anti-collision check.",),
    ),
    OperationSpec(
        name="crm_update_lead",
        aliases=("update_lead_funnel",),
        capability="Business_Operations",
        service="CRM",
        description="Update a CRM lead's funnel stage and optional notes.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("lead_id", "stage"),
        optional_params=("notes",),
        dependencies=("database",),
    ),
    OperationSpec(
        name="crm_schedule_followup",
        capability="Business_Operations",
        service="CRM",
        description="Schedule an automated CRM follow-up reminder (planned, not yet implemented).",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("lead_id", "date"),
        dependencies=("database",),
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="crm_cancel_appointment",
        capability="Business_Operations",
        service="CRM",
        description="Cancel a scheduled CRM appointment (planned Class C operation).",
        department="execution",
        domain="BUSINESS",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        required_params=("followup_id",),
        dependencies=("database",),
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="read_facebook_comments",
        aliases=("get_facebook_comments", "search_facebook_comments"),
        capability="Business_Operations",
        service="Facebook_Engagement",
        description="Fetch recent comments on the Facebook Business Page posts.",
        department="execution",
        domain="BUSINESS",
        service_class="A",
        approval_policy="AUTO",
        dependencies=("facebook_graph_api",),
    ),
    OperationSpec(
        name="read_facebook_posts",
        aliases=("get_facebook_posts", "search_facebook_posts"),
        capability="Business_Operations",
        service="Facebook_Engagement",
        description="Fetch recent published posts from the Facebook Business Page.",
        department="execution",
        domain="BUSINESS",
        service_class="A",
        approval_policy="AUTO",
        dependencies=("facebook_graph_api",),
    ),
    OperationSpec(
        name="reply_facebook_comment",
        aliases=("send_facebook_comment_reply",),
        capability="Business_Operations",
        service="Facebook_Engagement",
        description="Post a public reply to a Facebook Page comment.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("comment_id", "message"),
        dependencies=("facebook_graph_api",),
    ),

    # ── Publishing ───────────────────────────────────────────────────────────
    OperationSpec(
        name="generate_image",
        capability="Publishing",
        service="Creative_Media",
        description="Generate a custom AI graphic/backdrop image for posts or emails.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("prompt",),
        dependencies=("image_generation_api",),
    ),
    OperationSpec(
        name="post_to_facebook",
        capability="Publishing",
        service="Facebook_Page",
        description="Publish an image and caption to the Anshu Consultancy Facebook Page.",
        department="execution",
        domain="BUSINESS",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        optional_params=("caption", "topic", "image_path", "file_path"),
        dependencies=("facebook_graph_api",),
    ),

    # ── Travel (Indian Railways) ─────────────────────────────────────────────
    OperationSpec(
        name="search_trains",
        capability="Travel",
        service="Indian_Railways",
        description="Search Indian Railways trains between origin and destination stations.",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("src_query", "dest_query"),
        optional_params=("date_query",),
        dependencies=("rapidapi_irctc_or_catalog",),
        executor_kind="railway",
    ),
    OperationSpec(
        name="check_seat_availability",
        capability="Travel",
        service="Indian_Railways",
        description="Check train seat availability and fare by train number, route, date, and class.",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("train_no", "src", "dest"),
        optional_params=("date_str", "travel_class", "quota"),
        dependencies=("rapidapi_irctc_or_catalog",),
        executor_kind="railway",
    ),
    OperationSpec(
        name="get_pnr_status",
        capability="Travel",
        service="Indian_Railways",
        description="Look up 10-digit Indian Railways PNR booking and chart preparation status.",
        department="information",
        domain="USER",
        service_class="A",
        approval_policy="AUTO",
        required_params=("pnr_number",),
        dependencies=("rapidapi_irctc_or_catalog",),
        executor_kind="railway",
    ),
    OperationSpec(
        name="register_tracked_pnr",
        capability="Travel",
        service="Indian_Railways",
        description="Register a 10-digit PNR for background Telegram status-change alerts.",
        department="execution",
        domain="USER",
        service_class="B",
        approval_policy="APPROVAL_REQUIRED",
        required_params=("chat_id", "pnr_number"),
        dependencies=("database",),
        executor_kind="railway",
    ),

    # ── System & Diagnostics ─────────────────────────────────────────────────
    OperationSpec(
        name="system_status",
        aliases=("system_diagnostics", "memory_stats"),
        capability="System",
        service="Diagnostics",
        description="Inspect BABU runtime health, routing stats, workflow stats, and latency.",
        department="execution",
        domain="SYSTEM",
        service_class="A",
        approval_policy="AUTO",
        dependencies=("memory_ledger",),
    ),
    OperationSpec(
        name="model_info",
        capability="System",
        service="Diagnostics",
        description="Inspect active model weights (planned executor action).",
        department="execution",
        domain="SYSTEM",
        service_class="A",
        approval_policy="AUTO",
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="clear_memory",
        capability="System",
        service="Maintenance",
        description="Clear session history and failure memory (planned executor action; available via /clear).",
        department="execution",
        domain="SYSTEM",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="mass_update",
        capability="System",
        service="Maintenance",
        description="Bulk data mutation across records (planned Class C safeguard).",
        department="execution",
        domain="SYSTEM",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        enabled=False,
        executor_kind="planned",
    ),
    OperationSpec(
        name="bulk_delete",
        capability="System",
        service="Maintenance",
        description="Bulk record deletion (planned Class C safeguard).",
        department="execution",
        domain="SYSTEM",
        service_class="C",
        approval_policy="DOUBLE_CONFIRMATION",
        enabled=False,
        executor_kind="planned",
    ),
)


class CapabilityRegistry:
    """Hierarchical lookup, authorization derivation, and semantic router taxonomy provider."""

    def __init__(self, operations: Iterable[OperationSpec] = _OPERATIONS) -> None:
        self._ops: Tuple[OperationSpec, ...] = tuple(operations)
        self._by_name: Dict[str, OperationSpec] = {}
        self._alias_map: Dict[str, str] = {}
        for op in self._ops:
            self._by_name[op.name] = op
            self._alias_map[op.name] = op.name
            for alias in op.aliases:
                self._alias_map[alias] = op.name

    def all_operations(self, *, only_enabled: bool = False) -> Tuple[OperationSpec, ...]:
        if not only_enabled:
            return self._ops
        return tuple(op for op in self._ops if op.enabled)

    def canonicalize_action(self, name_or_alias: str) -> str:
        clean = (name_or_alias or "").strip()
        return self._alias_map.get(clean, clean)

    def get_operation(self, name_or_alias: str) -> Optional[OperationSpec]:
        canonical = self.canonicalize_action(name_or_alias)
        return self._by_name.get(canonical)

    def get_capabilities(self, *, only_enabled: bool = True) -> List[str]:
        seen: List[str] = []
        for op in self.all_operations(only_enabled=only_enabled):
            if op.capability not in seen:
                seen.append(op.capability)
        return seen

    def get_services(self, capability: str, *, only_enabled: bool = True) -> List[str]:
        seen: List[str] = []
        cap_low = capability.strip().lower()
        for op in self.all_operations(only_enabled=only_enabled):
            if op.capability.lower() == cap_low and op.service not in seen:
                seen.append(op.service)
        return seen

    def resolve_operations(
        self,
        capability: Optional[str] = None,
        service: Optional[str] = None,
        *,
        domains: Optional[Set[str]] = None,
        only_enabled: bool = True,
        executor_kinds: Optional[Set[str]] = None,
    ) -> List[OperationSpec]:
        """Resolve matching OperationSpecs from (capability, service) bounded by authorized domains."""
        cap_low = capability.strip().lower() if capability else None
        svc_low = service.strip().lower() if service else None
        out: List[OperationSpec] = []
        for op in self.all_operations(only_enabled=only_enabled):
            if cap_low and op.capability.lower() != cap_low:
                continue
            if svc_low and op.service.lower() != svc_low:
                continue
            if domains is not None and op.domain not in domains and not op.universal_lookup:
                continue
            if executor_kinds is not None and op.executor_kind not in executor_kinds:
                continue
            out.append(op)
        return out

    def get_domain_actions_registry(self, *, include_planned: bool = True) -> Dict[str, Set[str]]:
        """Build DOMAIN_ACTIONS_REGISTRY (with aliases included for gatekeeper compatibility)."""
        reg: Dict[str, Set[str]] = {d: set() for d in VALID_DOMAINS}
        for op in self._ops:
            if not include_planned and not op.enabled:
                continue
            if op.domain in reg:
                reg[op.domain].add(op.name)
                reg[op.domain].update(op.aliases)
        return reg

    def get_supported_actions(self, *, include_planned: bool = True) -> Set[str]:
        """Return action names accepted by PreExecutionGatekeeper for execution tasks."""
        supported: Set[str] = set()
        for op in self._ops:
            if not include_planned and not op.enabled:
                continue
            if op.department == "execution" or op.executor_kind == "google_action" or op.executor_kind == "planned":
                supported.add(op.name)
                supported.update(op.aliases)
        return supported

    def get_universal_lookups(self) -> Set[str]:
        out: Set[str] = set()
        for op in self._ops:
            if op.universal_lookup and op.enabled:
                out.add(op.name)
                out.update(op.aliases)
        return out

    def get_mutating_actions(self, *, include_planned: bool = True) -> Set[str]:
        """Return all Class B and Class C mutating/destructive action names."""
        out: Set[str] = set()
        for op in self._ops:
            if not include_planned and not op.enabled:
                continue
            if op.service_class in ("B", "C"):
                out.add(op.name)
                out.update(op.aliases)
        return out

    def get_service_class(self, action: str) -> str:
        """Return authoritative Service Class ('A', 'B', or 'C') for an action."""
        if not action:
            return "A"
        spec = self.get_operation(action)
        if spec:
            return spec.service_class
        if any(action.startswith(p) for p in ("delete_", "bulk_delete", "purge_", "drop_")):
            return "C"
        if any(action.startswith(p) for p in ("search_", "read_", "get_", "list_", "fetch_")):
            return "A"
        return "B"

    def get_approval_policy(self, action: str) -> str:
        spec = self.get_operation(action)
        if spec:
            return spec.approval_policy
        s_class = self.get_service_class(action)
        if s_class == "C":
            return "DOUBLE_CONFIRMATION"
        if s_class == "B":
            return "APPROVAL_REQUIRED"
        return "AUTO"

    def router_taxonomy_prompt(self, *, executor_kinds: Optional[Set[str]] = None) -> str:
        """Render a compact Capability -> Service -> Operations summary for the semantic router."""
        grouped: Dict[str, Dict[str, List[OperationSpec]]] = {}
        for op in self.all_operations(only_enabled=True):
            if executor_kinds and op.executor_kind not in executor_kinds:
                continue
            grouped.setdefault(op.capability, {}).setdefault(op.service, []).append(op)

        lines: List[str] = []
        for cap, services in grouped.items():
            lines.append(f"- {cap}:")
            for svc, ops in services.items():
                op_list = ", ".join(f"{o.name}[{o.domain}/{o.service_class}]" for o in ops)
                lines.append(f"    * {svc}: {op_list}")
        return "\n".join(lines)


REGISTRY = CapabilityRegistry()
DOMAIN_ACTIONS_REGISTRY: Dict[str, Set[str]] = REGISTRY.get_domain_actions_registry(include_planned=True)


def derive_authorized_actions(domains: Set[str], candidate_actions: List[str]) -> List[str]:
    """Filter candidate actions strictly against the authorized domain registries + universal lookups."""
    authorized_registry: Set[str] = set()
    for d in (domains or set()):
        if d in DOMAIN_ACTIONS_REGISTRY:
            authorized_registry.update(DOMAIN_ACTIONS_REGISTRY[d])
    authorized_registry.update(REGISTRY.get_universal_lookups())
    return [act for act in candidate_actions if act in authorized_registry]


def get_allowed_boundaries(intent_packet_dict: dict) -> Tuple[Set[str], Set[str]]:
    """Single canonical resolver for allowed departments and domain-authorized actions (ADR-101)."""
    allowed_depts = intent_packet_dict.get("allowed_departments")
    raw_actions = intent_packet_dict.get("candidate_actions") or intent_packet_dict.get("allowed_actions")

    if allowed_depts is None:
        allowed_depts = ["pa"]
        if intent_packet_dict.get("lookup") or intent_packet_dict.get("websearch"):
            allowed_depts.extend(["information", "execution"])
        if intent_packet_dict.get("research"):
            allowed_depts.extend(["research", "information", "execution"])
        if intent_packet_dict.get("generate") or intent_packet_dict.get("writer"):
            allowed_depts.extend(["analysis", "writing"])
        if intent_packet_dict.get("execute"):
            allowed_depts.extend(["execution"])
        allowed_depts = list(dict.fromkeys(allowed_depts))

    if raw_actions is None:
        if intent_packet_dict.get("execute"):
            raw_actions = [
                op.name
                for op in REGISTRY.all_operations(only_enabled=True)
                if op.executor_kind == "google_action"
            ]
        else:
            raw_actions = ["search_sheet", "search_gmail", "read_facebook_comments", "read_facebook_posts"]

    domains = intent_packet_dict.get("demand_domains") or intent_packet_dict.get("domains")
    if isinstance(domains, str):
        domains = [domains]
    domain_set = (set(domains) if domains else {"USER"}) & VALID_DOMAINS
    if not domain_set:
        domain_set = {"USER"}

    allowed_actions = derive_authorized_actions(domain_set, list(raw_actions))

    allowed_depts_set = set(allowed_depts)
    allowed_depts_set.update({"information", "research", "analysis", "writing", "pa"})
    return allowed_depts_set, set(allowed_actions)


def get_service_class(action: str) -> str:
    """Delegate Service Class (A/B/C) classification to the canonical CapabilityRegistry."""
    return REGISTRY.get_service_class(action)
