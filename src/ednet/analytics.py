"""Analytics pillar (objective MT3): a small KPI catalog with definitions, targets and alerts.

Adapted from the KPI catalog of the Internship 1 report to the data this system holds: programme enrolment and
completion per institution and quarter, the commitment ledger, and the governance records (review turnaround and
ethics-checklist compliance, which connect analytics to the governance pillar). Every value is computed by code
from the stored data; the agent only reads it (tool ``kpi_overview``) and never computes a figure itself.
Targets are configuration (a pack may override them), not findings.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime


@dataclass(frozen=True)
class KPIDef:
    id: str
    name_en: str
    name_vi: str
    category: str  # academic | collaboration | operational | governance
    formula: str
    unit: str
    target: float
    alert_when: str  # "below" | "above"


CATALOG = [
    KPIDef("K01", "Programme completion rate", "Tỉ lệ hoàn thành học phần", "academic", "completed / enrolled, over the selected quarter", "%", 75.0, "below"),
    KPIDef("K02", "Member participation rate", "Tỉ lệ thành viên tham gia", "collaboration", "member universities with enrolment > 0 in the quarter / member universities", "%", 80.0, "below"),
    KPIDef("K03", "Practice hours per learner", "Giờ thực hành bình quân mỗi người học", "academic", "lab hours / enrolled, over the selected quarter", "h", 0.5, "below"),
    KPIDef("K04", "Commitments completed on time", "Tỉ lệ cam kết hoàn thành đúng hạn", "operational", "commitments done on or before their current due date / commitments due by the reference date", "%", 80.0, "below"),
    KPIDef("K05", "Overdue commitments", "Số cam kết quá hạn", "operational", "open commitments whose current due date is before the reference date", "count", 3.0, "above"),
    KPIDef("K06", "Review turnaround", "Thời gian duyệt văn bản AI", "governance", "mean hours from draft creation to the reviewer's decision", "h", 48.0, "above"),
    KPIDef("K07", "Ethics compliance rate", "Tỉ lệ bản nháp đạt kiểm tra đạo đức", "governance", "drafts with no blocking checklist failure / drafts checked", "%", 95.0, "below"),
]


def _status(k: KPIDef, v: float | None) -> str:
    if v is None:
        return "no data"
    return "alert" if (v < k.target if k.alert_when == "below" else v > k.target) else "ok"


def _row(k: KPIDef, v: float | None, detail: str = "") -> dict:
    return {**asdict(k), "value": None if v is None else round(v, 2), "status": _status(k, v), "detail": detail}


def latest_quarter(kpi_conn) -> str | None:
    r = kpi_conn.execute("SELECT MAX(quarter) FROM kpi").fetchone()
    return r[0] if r else None


def compute(kpi_conn, facts: dict, as_of: str, quarter: str | None = None, ledger: list[dict] | None = None,
            artifacts: list | None = None, audit_events: list | None = None, checklists: list[bool] | None = None) -> dict:
    """All catalog KPIs for one quarter. ``ledger`` defaults to the commitments in the facts; governance KPIs need runtime records."""
    q = quarter or latest_quarter(kpi_conn)
    rows = []
    enr, comp, lab = kpi_conn.execute("SELECT SUM(enrolled), SUM(completed), SUM(lab_hours) FROM kpi WHERE quarter = ?", (q,)).fetchone()
    rows.append(_row(CATALOG[0], 100.0 * comp / enr if enr else None, f"{comp}/{enr} learners, {q}"))
    active = kpi_conn.execute("SELECT COUNT(DISTINCT institution_id) FROM kpi WHERE quarter = ? AND enrolled > 0", (q,)).fetchone()[0]
    insts = facts.get("institutions", [])
    unis = [i for i in insts if i.get("kind") == "university"]
    members = len(unis or insts) or None  # enterprises do not enrol learners, so they are not counted here
    rows.append(_row(CATALOG[1], 100.0 * active / members if members else None, f"{active}/{members} members, {q}"))
    rows.append(_row(CATALOG[2], lab / enr if enr else None, f"{lab} h for {enr} learners, {q}"))

    items = ledger if ledger is not None else [{"status": c["status"], "due": c["due"], "done_date": c.get("done_date")} for c in facts.get("commitments", [])]
    due = [c for c in items if c.get("due") and c["due"] <= as_of]
    on_time = [c for c in due if c.get("status") == "done" and c.get("done_date") and c["done_date"] <= c["due"]]
    rows.append(_row(CATALOG[3], 100.0 * len(on_time) / len(due) if due else None, f"{len(on_time)}/{len(due)} due by {as_of}"))
    overdue = [c for c in items if c.get("status") == "open" and c.get("due") and c["due"] < as_of]
    rows.append(_row(CATALOG[4], float(len(overdue)), f"as of {as_of}"))

    hours = _review_hours(audit_events or [])
    rows.append(_row(CATALOG[5], sum(hours) / len(hours) if hours else None, f"{len(hours)} reviewed draft(s)"))
    if checklists:
        rows.append(_row(CATALOG[6], 100.0 * sum(checklists) / len(checklists), f"{sum(checklists)}/{len(checklists)} drafts"))
    else:
        rows.append(_row(CATALOG[6], None, "no drafts checked yet"))
    return {"quarter": q, "as_of": as_of, "kpis": rows}


def _review_hours(events: list) -> list[float]:
    created: dict[str, float] = {}
    out = []
    for e in events:
        ts = _ts(e.ts)
        if e.action == "approval.create_draft":
            created[e.subject] = ts
        elif e.action.startswith("approval.review.") and e.subject in created:
            out.append((ts - created.pop(e.subject)) / 3600.0)
    return out


def _ts(v) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


def overview_text(result: dict, lang: str = "en") -> str:
    """What the agent's ``kpi_overview`` tool returns: one line per KPI with value, target and status."""
    lines = [f"KPI overview, quarter {result['quarter']}, reference date {result['as_of']}:"]
    for r in result["kpis"]:
        name = r["name_en"] if lang == "en" else r["name_vi"]
        cmp = ">=" if r["alert_when"] == "below" else "<="
        val = "no data" if r["value"] is None else f"{r['value']} {r['unit']}"
        lines.append(f"{r['id']} {name}: {val} (target {cmp} {r['target']} {r['unit']}; {r['status']}; {r['detail']})")
    return "\n".join(lines)
