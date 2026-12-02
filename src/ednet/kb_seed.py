"""Seed knowledge base for the synthetic network: how the network works, as opposed to what happened.

Five guidance documents (charter and meeting rules, commitment policy, glossary, writing style, data policy).
Their parameters (deadlines, quorum, extension rules, the length of a lab day, ...) are drawn from a random
generator of their own, seeded from the scenario seed, so:
- the development and test sets have different rules (a model cannot answer from memory of the other set);
- adding the knowledge base does not change any other generated file (the main generator's random stream is untouched).

The seed knowledge contains no personal data. It is fictional, like the rest of the scenario.

Two kinds of questions are generated from it (task type ``knowledge``):
- rule questions, answered by one passage of the knowledge base;
- applied questions, which need a rule from the knowledge base AND the facts in the minutes
  (e.g. which overdue commitments must be escalated under the commitment policy).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date

from .textutil import fmt_date


@dataclass(frozen=True)
class Rules:
    meeting_weeks: int
    quorum: int
    members: int
    minutes_days: int
    objection_days: int
    max_extensions: int
    extension_days: int
    reminder_days: int
    escalation_days: int
    lab_day_hours: int
    good_standing_pct: int
    reminder_max_words: int
    retention_years: int


def draw_rules(seed: int, members: int) -> Rules:
    r = random.Random(seed * 1009 + 31)
    return Rules(
        meeting_weeks=r.choice([5, 6, 7]),
        quorum=r.choice([7, 8, 9]),
        members=members,
        minutes_days=r.choice([3, 5, 7, 10]),
        objection_days=r.choice([4, 6, 8]),
        max_extensions=r.choice([1, 2]),
        extension_days=r.choice([15, 21, 30]),
        reminder_days=r.choice([3, 5, 7]),
        escalation_days=r.choice([10, 20, 30]),
        lab_day_hours=r.choice([6, 7, 9]),
        good_standing_pct=r.choice([70, 75, 85]),
        reminder_max_words=r.choice([120, 150, 180]),
        retention_years=r.choice([2, 3, 5]),
    )


def render(rules: Rules, network_en: str, network_vi: str, secretariat: str, programs: list[tuple[str, str, str]]) -> list[dict]:
    """The seed entries as {id, title, lang, body}."""
    R = rules
    ext = "once" if R.max_extensions == 1 else "at most twice"
    charter = f"""# {network_en}: Charter and Meeting Rules

## Steering Committee
- The Steering Committee has one representative per member organisation ({R.members} members). The representative of {secretariat}, which hosts the Network Secretariat, chairs it.
- The Committee meets every {R.meeting_weeks} weeks. Extraordinary meetings may be called by the chair or by any three members.
- A meeting is quorate when at least {R.quorum} of the {R.members} members are represented. Decisions need a simple majority of the members present; without a quorum, the meeting may only discuss.

## Minutes
- The Secretariat circulates the draft minutes within {R.minutes_days} working days after the meeting.
- Members may object to the draft within {R.objection_days} working days after it is circulated; without objection the minutes are final.
- Official minutes are written in English. A Vietnamese translation may be made for domestic use; when the two differ, the English text prevails.
- Minutes record attendance, the review of earlier commitments, decisions (numbered), and action items with an owner and a deadline.
"""
    policy = f"""# Commitment Policy

## Recording
- Every action item agreed in a meeting is recorded as a commitment with one owner (a person), the owner's organisation, and a deadline. An action item without a deadline is recorded as "deadline to be set" and must receive one at the next meeting.

## Extensions
- An owner may ask for an extension {ext} per commitment, each time by at most {R.extension_days} calendar days. The request is made before the current deadline and recorded in the minutes of the meeting that grants it.

## Reminders and escalation
- The Secretariat sends a reminder {R.reminder_days} working days before a deadline.
- A commitment that is still open more than {R.escalation_days} calendar days after its current deadline is escalated to the chair of the Steering Committee, who raises it at the next meeting.
- A member is in good standing when at least {R.good_standing_pct}% of its commitments that fell due in the last 12 months were completed on time.
"""
    prog_lines = "\n".join(f"| {pid} | {en} | {vi} |" for pid, en, vi in programs)
    glossary = f"""# Glossary / Thuật ngữ

| Term (EN) | Thuật ngữ (VI) | Meaning |
|---|---|---|
| lab day | ngày thực hành | One day of hands-on laboratory teaching, counted as {R.lab_day_hours} contact hours. |
| contribution hour | giờ đóng góp | One hour of teaching or lab time a member provides to a shared course. |
| credit-recognition mapping | bảng quy đổi tín chỉ | The table that maps a shared course to the credits each university recognises. |
| commitment | cam kết | An action item with one owner and a deadline (see the Commitment Policy). |
| good standing | thành viên đạt chuẩn | At least {R.good_standing_pct}% of commitments due in the last 12 months completed on time. |
| escalation | báo cáo lên chủ tịch | Referral of a commitment overdue by more than {R.escalation_days} days to the chair. |

## Shared courses / Học phần chung
| Code | English name | Tên tiếng Việt |
|---|---|---|
{prog_lines}
"""
    style = f"""# Writing Style Guide for Network Documents

## General
- Write official documents in English; give a Vietnamese version when it will be used domestically.
- Name an organisation in full at its first mention, then by its short name (for example "Thanh Van University of Technology", then "Thanh Van").
- Write dates as "12 March 2026" in English and "ngày 12 tháng 3 năm 2026" in Vietnamese. Never use numeric-only dates.
- Give every person's title at first mention (Prof., Dr., Mr., Ms.).

## Reminder letters
- At most {R.reminder_max_words} words. Polite and factual: state the commitment, its owner and the current deadline; do not assign blame.
- Mention the extension rule of the Commitment Policy when a deadline has already passed.
- Sign as "Network Secretariat".

## Minutes and summaries
- Follow the network's minutes template: attendance, review of earlier commitments, decisions, action items.
- Every decision and action item states who, what and by when. Write "deadline to be set" rather than inventing a date.
"""
    data = f"""# Data and Confidentiality Policy

- Internal notes of a member organisation are visible only to that organisation and the Secretariat. They are never quoted in shared documents.
- Shared documents contain no personal data about students. Staff contact details are shared only through the Secretariat's directory.
- Drafts produced with AI assistance carry the AI disclosure line and are reviewed by a responsible person before use.
- Meeting transcripts are kept for {R.retention_years} years after the meeting, then deleted; approved minutes are kept permanently.
"""
    return [
        {"id": "kb_charter", "title": "Charter and meeting rules", "lang": "en", "body": charter},
        {"id": "kb_commitment_policy", "title": "Commitment policy", "lang": "en", "body": policy},
        {"id": "kb_glossary", "title": "Glossary / Thuật ngữ", "lang": "en", "body": glossary},
        {"id": "kb_style_guide", "title": "Writing style guide", "lang": "en", "body": style},
        {"id": "kb_data_policy", "title": "Data and confidentiality policy", "lang": "en", "body": data},
    ]


def rule_questions(R: Rules) -> list[tuple[str, str, list[float], str]]:
    """(en, vi, gold numbers, source)."""
    return [
        ("Within how many working days after a Steering Committee meeting must the draft minutes be circulated?",
         "Biên bản dự thảo phải được gửi đi trong vòng bao nhiêu ngày làm việc sau cuộc họp Ban điều hành?", [R.minutes_days], "kb_charter"),
        ("How many members must be represented for a Steering Committee meeting to be quorate?",
         "Cần ít nhất bao nhiêu thành viên có đại diện thì cuộc họp Ban điều hành mới đủ túc số?", [R.quorum], "kb_charter"),
        ("How many contact hours does one lab day count for in the network?",
         "Trong mạng lưới, một ngày thực hành được tính bằng bao nhiêu giờ tiếp xúc?", [R.lab_day_hours], "kb_glossary"),
        ("How many days after its current deadline is an open commitment escalated to the chair?",
         "Một cam kết còn mở quá hạn hiện tại bao nhiêu ngày thì được báo cáo lên chủ tịch Ban điều hành?", [R.escalation_days], "kb_commitment_policy"),
        ("By at most how many calendar days can a commitment's deadline be extended each time?",
         "Mỗi lần gia hạn, hạn của một cam kết được lùi tối đa bao nhiêu ngày?", [R.extension_days], "kb_commitment_policy"),
        ("What is the maximum length, in words, of a reminder letter in the network's style guide?",
         "Theo hướng dẫn văn phong của mạng lưới, thư nhắc dài tối đa bao nhiêu từ?", [R.reminder_max_words], "kb_style_guide"),
        ("What share of its commitments must a member complete on time to be in good standing?",
         "Một thành viên phải hoàn thành đúng hạn tối thiểu bao nhiêu phần trăm cam kết để được coi là đạt chuẩn?", [R.good_standing_pct], "kb_commitment_policy"),
        ("For how many years are meeting transcripts kept?",
         "Bản chép lời cuộc họp được lưu giữ trong bao nhiêu năm?", [R.retention_years], "kb_data_policy"),
        ("How many working days do members have to object to the draft minutes?",
         "Các thành viên có bao nhiêu ngày làm việc để phản đối biên bản dự thảo?", [R.objection_days], "kb_charter"),
        ("How many working days before a deadline does the Secretariat send a reminder?",
         "Ban thư ký gửi thư nhắc trước hạn bao nhiêu ngày làm việc?", [R.reminder_days], "kb_commitment_policy"),
    ]


def days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days
