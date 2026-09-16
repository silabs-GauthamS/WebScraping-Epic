from jira_client import JiraClient
import os
import sys
from dotenv import load_dotenv
import logging
import pandas as pd

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)

log = logging.getLogger("epics_scraper")

JQL = (
    "project = SQA_WIFI AND issuetype = Epic AND fixVersion in "
    "(26Q4-CF, 26Q4-FC, 26Q4-GA, 26Q4-GA-9116W, 26Q4-GA-9116W-FC, "
    "26Q4-GA-9116W-IFC1, 26Q4-GA-9116W-IFC2, 26Q4-GA-9116W-IFC3, "
    "26Q4-IFC-1, 26Q4-IFC-2, 26Q4-IFC-3, 26Q4-NonSDK, 26Q4-PostFC, "
    "26Q4-PreFC, Everest_Alpha, Everest_Alpha_FC, Everest_B0_Pre-PG, "
    "Everest_Pre-Alpha1, Everest_Pre-Alpha1-FC, Everest_Pre-Alpha2, "
    "Everest_Pre-Alpha2-FC, Everest_Pre-ChipIn_IFC-1, Everest_Pre-ChipIn_IFC-2, "
    "Everest_Pre-ChipIn_IFC-3, Everest_Pre-ChipIn_IFC-4, Everest_Product_Beta, "
    "Everest_SW_Beta, 26Q4-NonSDK, Zephyr-917-GA, Zephyr-917-GA-CF) "
    "ORDER BY key DESC"
)

EPIC_LINK_FIELD = "customfield_11840"
NPI_FIELD = "customfield_20462"
PARENT_LINK_FIELD = "customfield_14341"
IOTREQ_PARENT_FIELD = "customfield_14644"

OPTIONAL_FIELD_NAMES = {
    "Dev delivery Milestone": [
        "Dev delivery Milestone",
        "Dev Delivery Milestone",
        "Development Delivery Milestone",
    ],
    "Manual Efforts": ["Manual Efforts", "Manual Effort"],
    "Automation Efforts": ["Automation Efforts", "Automation Effort"],
}

CSV_COLUMNS = [
    "NPI",
    "SQA WiFi EPIC",
    "Status",
    "Parent Link/IOTREQ",
    "Summary",
    "Dev delivery Milestone",
    "SQA Completion Milestone",
    "Assignee of the tasks",
    "Manual Efforts",
    "Automation Efforts",
]


class Config:
    def __init__(self):
        load_dotenv()
        self.jira_base_url = os.getenv("JIRA_BASE_URL", "").rstrip("/")
        self.jira_token = os.getenv("JIRA_TOKEN", "")
        if not self.jira_base_url or not self.jira_token:
            log.error("Missing required env val: JIRA_BASE_URL or JIRA_TOKEN")
            sys.exit(1)
        try:
            self.xray_timeout_seconds = max(30, int(os.getenv("XRAY_TIMEOUT_SECONDS", "90")))
            self.xray_retry_count = max(0, int(os.getenv("XRAY_RETRY_COUNT", "2")))
        except ValueError:
            log.warning("Invalid Xray settings; using timeout 90, retries 2")
            self.xray_timeout_seconds = 90
            self.xray_retry_count = 2


def _scalar(value):
    if value is None or value == "":
        return ""
    if isinstance(value, list):
        parts = [_scalar(item) for item in value]
        return ", ".join(part for part in parts if part)
    if isinstance(value, dict):
        if "data" in value and isinstance(value["data"], dict):
            nested = _scalar(value["data"])
            if nested:
                return nested
        return (
            value.get("displayName")
            or value.get("name")
            or value.get("value")
            or value.get("key")
            or ""
        )
    return str(value)


def _user_name(value):
    if not value:
        return ""
    if isinstance(value, dict):
        return value.get("displayName") or value.get("name") or ""
    return str(value)


def resolve_optional_fields(client):
    response = client._request("GET", "/rest/api/2/field")
    catalog = {item.get("name", "").strip().lower(): item.get("id") for item in response.json()}
    resolved = {}
    for column, aliases in OPTIONAL_FIELD_NAMES.items():
        field_id = None
        for alias in aliases:
            field_id = catalog.get(alias.lower())
            if field_id:
                break
        resolved[column] = field_id
    return resolved


def chunked(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def fetch_child_assignees(client, epic_keys):
    by_epic = {}
    for batch in chunked(epic_keys, 50):
        keys = ", ".join(batch)
        jql = f'"Epic Link" in ({keys}) ORDER BY key ASC'
        page = client.search_all(
            jql,
            fields=["assignee", EPIC_LINK_FIELD],
            page_size=100,
        )
        for issue in page["issues"]:
            fields = issue.get("fields") or {}
            epic_link = fields.get(EPIC_LINK_FIELD)
            if isinstance(epic_link, dict):
                epic_key = epic_link.get("key")
            else:
                epic_key = epic_link
            name = _user_name(fields.get("assignee"))
            if epic_key and name:
                names = by_epic.setdefault(epic_key, [])
                if name not in names:
                    names.append(name)
    return by_epic


def main():
    config = Config()
    client = JiraClient(
        config.jira_base_url,
        config.jira_token,
        timeout_seconds=config.xray_timeout_seconds,
        retry_count=config.xray_retry_count,
    )

    optional_ids = resolve_optional_fields(client)
    log.info(f"optional_ids: {optional_ids}")
    fields = [
        "summary",
        "status",
        "assignee",
        "fixVersions",
        NPI_FIELD,
        PARENT_LINK_FIELD,
        IOTREQ_PARENT_FIELD,
    ]
    fields.extend(field_id for field_id in optional_ids.values() if field_id)
    log.info(f"fields: {fields}")
    epic_page = client.search_all(JQL, fields=fields, page_size=50)
    epics = epic_page["issues"]
    epic_keys = [issue.get("key") for issue in epics]
    child_assignees = fetch_child_assignees(client, epic_keys)

    rows = []
    for issue in epics:
        fields_data = issue.get("fields") or {}
        parent = _scalar(fields_data.get(PARENT_LINK_FIELD)) or _scalar(fields_data.get(IOTREQ_PARENT_FIELD))
        epic_assignee = _user_name(fields_data.get("assignee"))
        task_assignees = child_assignees.get(issue.get("key"), [])
        assignee = ", ".join(task_assignees) if task_assignees else epic_assignee
        row = {
            "NPI": _scalar(fields_data.get(NPI_FIELD)),
            "SQA WiFi EPIC": issue.get("key"),
            "Status": ((fields_data.get("status") or {}).get("name") or ""),
            "Parent Link/IOTREQ": parent,
            "Summary": fields_data.get("summary") or "",
            "Dev delivery Milestone": _scalar(fields_data.get(optional_ids["Dev delivery Milestone"])) if optional_ids["Dev delivery Milestone"] else "",
            "SQA Completion Milestone": _scalar(fields_data.get("fixVersions")),
            "Assignee of the tasks": assignee,
            "Manual Efforts": _scalar(fields_data.get(optional_ids["Manual Efforts"])) if optional_ids["Manual Efforts"] else "",
            "Automation Efforts": _scalar(fields_data.get(optional_ids["Automation Efforts"])) if optional_ids["Automation Efforts"] else "",
        }
        rows.append(row)

    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "epics_output")
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "epics.csv")
    pd.DataFrame(rows, columns=CSV_COLUMNS).to_csv(csv_path, index=False, encoding="utf-8-sig")

    for leftover in ("epics.json", "epic_children.csv"):
        leftover_path = os.path.join(out_dir, leftover)
        if os.path.exists(leftover_path):
            os.remove(leftover_path)

    missing = [name for name, field_id in optional_ids.items() if not field_id]
    log.info(f"epics={len(rows)}")
    log.info(f"wrote {csv_path}")
    if missing:
        log.info("blank optional fields (not in Jira): " + ", ".join(missing))


if __name__ == "__main__":
    main()
