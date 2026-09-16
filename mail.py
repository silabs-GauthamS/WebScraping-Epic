import csv
import html
import os
import sys

import win32com.client
from dotenv import load_dotenv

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

MAIL_COLUMNS = [
    ("NPI", "70px"),
    ("SQA WiFi EPIC", "110px"),
    ("Status", "90px"),
    ("Parent Link/IOTREQ", "110px"),
    ("Summary", "220px"),
    ("Dev delivery Milestone", "120px"),
    ("SQA Completion Milestone", "140px"),
    ("Assignee of the tasks", "160px"),
    ("Manual Efforts", "90px"),
    ("Automation Efforts", "90px"),
]

FIX_VERSION_COLUMN = "SQA Completion Milestone"
UNGROUPED_LABEL = "No Fix version"

OL_MAIL_ITEM = 0

TABLE_STYLE = (
    "border-collapse:collapse;font-family:Calibri,Arial,sans-serif;"
    "font-size:11pt;table-layout:fixed"
)
TH_STYLE = (
    "border:1px solid #000000;background:#4472C4;color:#ffffff;"
    "padding:2px 4px;font-weight:bold;text-align:left;white-space:nowrap"
)
GROUP_STYLE = (
    "border:1px solid #000000;background:#CCC0DA;padding:2px 4px;"
    "font-weight:bold;text-align:left"
)
CELL_STYLE = "border:1px solid #000000;padding:2px 4px;text-align:left;vertical-align:top"


def csv_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "epics_output", "epics.csv")


def load_rows(path):
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Missing CSV: {path}")
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV has no header row")
        missing = [col for col in CSV_COLUMNS if col not in reader.fieldnames]
        if missing:
            raise ValueError("CSV missing columns: " + ", ".join(missing))
        return [{col: (row.get(col) or "").strip() for col in CSV_COLUMNS} for row in reader]


def fix_versions(row):
    raw = row.get(FIX_VERSION_COLUMN, "")
    versions = [part.strip() for part in raw.split(",") if part.strip()]
    return versions or [UNGROUPED_LABEL]


def group_by_fix_version(rows):
    """Group rows by fix version, keeping first-seen version order."""
    groups = {}
    for row in rows:
        for version in fix_versions(row):
            groups.setdefault(version, []).append(row)
    return groups


def issue_url(base_url, key):
    key = (key or "").strip()
    if not key or not base_url:
        return ""
    return f"{base_url.rstrip('/')}/browse/{key}"


def cell_html(value, url=""):
    text = html.escape(value)
    if not text:
        return "&nbsp;"
    if url:
        href = html.escape(url, quote=True)
        return f'<a href="{href}">{text}</a>'
    return text


def data_row_html(row, jira_base_url):
    parts = ["<tr>"]
    for column, _ in MAIL_COLUMNS:
        value = row[column]
        url = ""
        if column in ("SQA WiFi EPIC", "Parent Link/IOTREQ"):
            url = issue_url(jira_base_url, value)
        parts.append(f'<td style="{CELL_STYLE}">{cell_html(value, url)}</td>')
    parts.append("</tr>")
    return "".join(parts)


def table_html(rows, jira_base_url):
    groups = group_by_fix_version(rows)
    parts = [f'<table style="{TABLE_STYLE}"><colgroup>']
    for _, width in MAIL_COLUMNS:
        parts.append(f'<col style="width:{width}" />')
    parts.append("</colgroup><thead><tr>")
    for column, _ in MAIL_COLUMNS:
        parts.append(f'<th style="{TH_STYLE}">{html.escape(column)}</th>')
    parts.append("</tr></thead><tbody>")
    for version, group_rows in groups.items():
        parts.append(
            f'<tr><td colspan="{len(MAIL_COLUMNS)}" style="{GROUP_STYLE}">'
            f"Fix version: {html.escape(version)}</td></tr>"
        )
        for row in group_rows:
            parts.append(data_row_html(row, jira_base_url))
    parts.append("</tbody></table>")
    return "".join(parts)


def mail_html(rows, jira_base_url):
    table = table_html(rows, jira_base_url)
    return (
        "<html><body style=\"font-family:Calibri,Arial,sans-serif;font-size:11pt\">"
        "<p>SQA WiFi epic status from the latest extract, grouped by fix version.</p>"
        f"{table}"
        "</body></html>"
    )


def create_outlook_mail(html_body, subject, to_addr, cc_addr):
    outlook = win32com.client.Dispatch("Outlook.Application")
    namespace = outlook.GetNamespace("MAPI")
    mail = outlook.CreateItem(OL_MAIL_ITEM)
    mail.Subject = subject
    if to_addr:
        mail.To = to_addr
    if cc_addr:
        mail.CC = cc_addr
    mail.HTMLBody = html_body
    mail.Display()
    namespace.SendAndReceive(False)
    return mail


def main():
    load_dotenv()
    path = csv_path()
    rows = load_rows(path)
    jira_base_url = os.getenv("JIRA_BASE_URL", "").rstrip("/")
    subject = os.getenv("MAIL_SUBJECT", "SQA WiFi Epic Status")
    to_addr = "; ".join(os.getenv("MAIL_TO", "").split(","))
    cc_addr = "; ".join(os.getenv("MAIL_CC", "").split(","))
    if not rows:
        print(f"No epic rows in {path}")
        sys.exit(1)
    html_body = mail_html(rows, jira_base_url)
    create_outlook_mail(html_body, subject, to_addr, cc_addr)
    groups = group_by_fix_version(rows)
    print(f"Opened Outlook draft: {len(rows)} epics, {len(groups)} fix version groups from {path}")


if __name__ == "__main__":
    main()
