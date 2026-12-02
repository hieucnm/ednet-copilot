"""Synthetic education-network scenario: facts first, text rendered from facts.

Everything (institutions, people, meetings, commitments, KPI) is fictional; any resemblance to a
real person or organisation is coincidental. Because documents are rendered from structured facts,
the gold answers for every task come from the facts, not from a judge model. The output also
contains a claim bank (supported / contradicted / not_found by construction) used to calibrate
verifiers, and a few deliberately unanswerable questions.

Structure and tone mimic public network-governance documents (steering-committee minutes with
attendees, progress review, decisions, action items; narrative minutes in which some actions have no
explicit owner or deadline), without copying any of them.

Deterministic for a given seed:  python -m ednet.scenario --seed 7 --out data/mstn
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .textutil import fmt_date

AS_OF = "2026-10-31"
NETWORK_EN = "Mekong Semiconductor Talent Network (MSTN)"
NETWORK_VI = "Mạng lưới Nhân lực Bán dẫn Mê Kông (MSTN)"

# (id, name_en, name_vi, kind, city, short)
INSTITUTIONS = [
    ("U01", "Thanh Van University of Technology", "Đại học Công nghệ Thanh Vân", "university", "Hanoi", "Thanh Van"),
    ("U02", "Song Lam Polytechnic", "Đại học Bách khoa Sông Lam", "university", "Vinh", "Song Lam"),
    ("U03", "Cao Nguyen Institute of Engineering", "Học viện Kỹ thuật Cao Nguyên", "university", "Da Lat", "Cao Nguyen"),
    ("U04", "Dong Hai University of Science", "Đại học Khoa học Đông Hải", "university", "Da Nang", "Dong Hai"),
    ("U05", "Nam Bo University of Engineering", "Đại học Kỹ thuật Nam Bộ", "university", "Ho Chi Minh City", "Nam Bo"),
    ("U06", "Phu Xuan Technical University", "Đại học Kỹ thuật Phú Xuân", "university", "Hue", "Phu Xuan"),
    ("U07", "Hong Giang University of Technology", "Đại học Công nghệ Hồng Giang", "university", "Hanoi", "Hong Giang"),
    ("U08", "Mekong Delta Polytechnic", "Đại học Bách khoa Đồng bằng Mê Kông", "university", "Can Tho", "Mekong Delta"),
    ("E01", "Aurora Microelectronics", "Công ty Vi điện tử Aurora", "enterprise", "Ho Chi Minh City", "Aurora"),
    ("E02", "Lotus Fab Services", "Công ty Dịch vụ Lotus Fab", "enterprise", "Hanoi", "Lotus Fab"),
    ("E03", "Pegasus Test and Assembly", "Công ty Pegasus Lắp ráp và Kiểm thử", "enterprise", "Da Nang", "Pegasus"),
    ("E04", "Orion Design Systems", "Công ty Hệ thống Thiết kế Orion", "enterprise", "Ho Chi Minh City", "Orion"),
]
SECRETARIAT = "U05"

PROGRAMS = [
    ("P1", "Semiconductor Process Fundamentals", "Cơ sở Công nghệ Chế tạo Vi mạch"),
    ("P2", "IC Design Laboratory", "Thực hành Thiết kế Vi mạch"),
    ("P3", "Packaging and Test", "Đóng gói và Kiểm thử"),
]

# kind -> (act_en, noun_en, act_vi, noun_vi); {p} is the programme name
ACTIONS = {
    "slides": ("deliver the lecture slides for {p}", "the lecture slides for {p}", "bàn giao slide bài giảng học phần {p}", "slide bài giảng học phần {p}"),
    "lab": ("host the hands-on lab session for {p}", "the hands-on lab session for {p}", "tổ chức buổi thực hành học phần {p}", "buổi thực hành học phần {p}"),
    "credit": ("submit the credit-recognition mapping for {p}", "the credit-recognition mapping for {p}", "nộp bảng quy đổi tín chỉ học phần {p}", "bảng quy đổi tín chỉ học phần {p}"),
    "roster": ("send the updated student roster for {p}", "the updated student roster for {p}", "gửi danh sách sinh viên cập nhật học phần {p}", "danh sách sinh viên cập nhật học phần {p}"),
    "rubric": ("return comments on the draft assessment rubric for {p}", "the comments on the draft assessment rubric for {p}", "góp ý bản nháp thang đánh giá học phần {p}", "góp ý về bản nháp thang đánh giá học phần {p}"),
    "equipment": ("report the equipment inventory for {p}", "the equipment inventory report for {p}", "báo cáo kiểm kê thiết bị học phần {p}", "báo cáo kiểm kê thiết bị học phần {p}"),
}

DECISIONS = [
    ("approve the joint timetable for {p}", "thông qua thời khóa biểu chung của học phần {p}"),
    ("set the maximum cohort size for {p} to {n} students", "đặt quy mô tối đa mỗi khóa của học phần {p} là {n} sinh viên"),
    ("adopt the shared grading scale for {p}", "áp dụng thang điểm chung cho học phần {p}"),
    ("extend the pilot of {p} by one semester", "kéo dài giai đoạn thí điểm học phần {p} thêm một học kỳ"),
    ("hold the next cohort kick-off for {p} online", "tổ chức buổi khai giảng khóa tiếp theo của học phần {p} theo hình thức trực tuyến"),
]

SURNAMES = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Vũ", "Đặng", "Bùi", "Đỗ", "Võ", "Ngô"]
MIDDLES = ["Văn", "Thị", "Minh", "Quốc", "Ngọc", "Hữu", "Thanh", "Anh", "Gia", "Đức", "Xuân", "Hoài"]
GIVENS = ["An", "Bình", "Châu", "Dũng", "Giang", "Hà", "Hải", "Hạnh", "Khoa", "Lan", "Long", "Mai", "Nam", "Phong", "Quân", "Sơn",
          "Thảo", "Trang", "Tuấn", "Uyên", "Việt", "Yến", "Cường", "Diệp", "Khánh", "Linh", "Nhung", "Phúc", "Tâm", "Vinh"]
TITLES_EN = ["Prof.", "Dr.", "Dr.", "Mr.", "Ms."]
TITLES_VI = {"Prof.": "GS.", "Dr.": "TS.", "Mr.": "Ông", "Ms.": "Bà"}

MEETING_DATES = ["2026-01-14", "2026-02-25", "2026-04-08", "2026-05-20", "2026-07-01", "2026-08-12", "2026-09-16", "2026-10-07"]
MEETING_LANGS = ["en", "vi", "en", "vi", "en", "vi", "en", "vi"]


@dataclass
class Institution:
    id: str
    name_en: str
    name_vi: str
    kind: str
    city: str
    short: str


@dataclass
class Person:
    id: str
    name: str
    institution_id: str
    title: str
    email: str
    phone: str


@dataclass
class Commitment:
    id: str
    meeting_id: str
    owner_id: str
    institution_id: str
    program_id: str
    kind: str
    original_due: str | None
    due: str | None  # current deadline (after any extension)
    extended: bool = False
    status: str = "open"  # "done" | "open"
    done_date: str | None = None
    reported_in: str | None = None  # meeting id whose minutes report the status
    explicit_in_list: bool = True  # appears in the minutes' action-item list (else narrative only)


@dataclass
class Decision:
    id: str
    meeting_id: str
    program_id: str
    en: str
    vi: str


@dataclass
class Meeting:
    id: str
    n: int
    date: str
    lang: str
    chair_id: str
    attendee_ids: list[str]
    absent_ids: list[str]
    new_commitment_ids: list[str] = field(default_factory=list)
    reviewed_commitment_ids: list[str] = field(default_factory=list)
    decision_ids: list[str] = field(default_factory=list)


@dataclass
class Doc:
    id: str
    kind: str  # minutes | transcript | plan | internal | report | mou
    title: str
    lang: str
    date: str
    scope: str  # "network" or "inst:<id>"
    text: str


@dataclass
class KPIRow:
    institution_id: str
    program_id: str
    quarter: str
    enrolled: int
    completed: int
    lab_hours: int


@dataclass
class Scenario:
    seed: int
    institutions: list[Institution]
    people: list[Person]
    meetings: list[Meeting]
    commitments: list[Commitment]
    decisions: list[Decision]
    kpi: list[KPIRow]
    docs: list[Doc]
    tasks: list[dict]
    claims: list[dict]
    knowledge: list[dict] = field(default_factory=list)  # seed knowledge base entries (see kb_seed.py)

    # ------------------------------------------------------------ lookups
    def inst(self, iid: str) -> Institution:
        return next(i for i in self.institutions if i.id == iid)

    def person(self, pid: str) -> Person:
        return next(p for p in self.people if p.id == pid)

    def meeting(self, mid: str) -> Meeting:
        return next(m for m in self.meetings if m.id == mid)

    def commitment(self, cid: str) -> Commitment:
        return next(c for c in self.commitments if c.id == cid)


# ---------------------------------------------------------------------------- helpers
def _prog(pid: str, lang: str) -> str:
    p = next(p for p in PROGRAMS if p[0] == pid)
    return p[1] if lang == "en" else p[2]


def _act(kind: str, pid: str, lang: str) -> str:
    a = ACTIONS[kind]
    return (a[0] if lang == "en" else a[2]).format(p=_prog(pid, lang))


def _noun(kind: str, pid: str, lang: str) -> str:
    a = ACTIONS[kind]
    return (a[1] if lang == "en" else a[3]).format(p=_prog(pid, lang))


def _iname(inst: Institution, lang: str) -> str:
    return inst.name_en if lang == "en" else inst.name_vi


def _who(sc: Scenario, pid: str, lang: str, with_inst: bool = True) -> str:
    p = sc.person(pid)
    title = p.title if lang == "en" else TITLES_VI[p.title]
    base = f"{title} {p.name}"
    return f"{base} ({sc.inst(p.institution_id).short})" if with_inst else base


def _slug(s: str) -> str:
    from .textutil import fold_text

    return "".join(c for c in fold_text(s).replace(" ", ".") if c.isalnum() or c == ".")


def _shift(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


# ---------------------------------------------------------------------------- generation
def _make_people(rng: random.Random, insts: list[Institution]) -> list[Person]:
    used: set[str] = set()
    people: list[Person] = []
    for inst in insts:
        for k in range(4 if inst.kind == "university" else 3):
            while True:
                name = f"{rng.choice(SURNAMES)} {rng.choice(MIDDLES)} {rng.choice(GIVENS)}"
                if name not in used:
                    used.add(name)
                    break
            parts = name.split()
            email = f"{_slug(parts[-1])}.{_slug(parts[0])}{rng.randint(1, 9)}@{_slug(inst.short)}.example"
            phone = f"+84 9{rng.randint(10, 99)} {rng.randint(100, 999)} {rng.randint(100, 999)}"
            title = rng.choice(["Prof.", "Dr.", "Dr."] + (["Ms."] if parts[1] == "Thị" else ["Mr."]))
            people.append(Person(f"{inst.id}-{k + 1}", name, inst.id, title, email, phone))
    return people


def _meeting_schedule(n: int) -> tuple[list[str], list[str]]:
    """The first 8 meetings are fixed (2026); more are prepended going back in 6-week steps."""
    dates, langs = list(MEETING_DATES), list(MEETING_LANGS)
    first = MEETING_DATES[0]
    for k in range(1, max(0, n - 8) + 1):
        dates.insert(0, _shift(first, -42 * k))
        langs.insert(0, "en" if k % 2 else "vi")
    return dates[-n:] if n < 8 else dates, langs[-n:] if n < 8 else langs


def generate(seed: int = 7, n_meetings: int = 8, task_scale: int = 1) -> Scenario:
    rng = random.Random(seed)
    insts = [Institution(*i) for i in INSTITUTIONS]
    people = _make_people(rng, insts)
    sc = Scenario(seed, insts, people, [], [], [], [], [], [], [])

    used_combo: set[tuple[str, str, str]] = set()
    cid = 0
    did = 0
    sched_dates, sched_langs = _meeting_schedule(n_meetings)
    for idx, (mdate, mlang) in enumerate(zip(sched_dates, sched_langs), start=1):
        mid = f"M{idx}"
        attendees = [p.id for p in people if rng.random() < 0.55 or p.institution_id == SECRETARIAT and p.id.endswith("-1")]
        chair = f"{SECRETARIAT}-1"
        if chair not in attendees:
            attendees.append(chair)
        absent = [p.id for p in people if p.id not in attendees and rng.random() < 0.3][:3]
        m = Meeting(mid, idx, mdate, mlang, chair, sorted(attendees), absent)
        sc.meetings.append(m)

        # progress review of the previous meeting's commitments
        if idx > 1:
            prev = sc.meetings[-2]
            m.reviewed_commitment_ids = list(prev.new_commitment_ids)

        # new commitments (a (programme, kind) pair is unique within one meeting, so questions are unambiguous)
        used_in_meeting: set[tuple[str, str]] = set()
        for _ in range(rng.choice([4, 5, 5, 6])):
            for _try in range(50):
                inst = rng.choice(insts)
                prog = rng.choice(PROGRAMS)[0]
                kind = rng.choice(list(ACTIONS))
                if (inst.id, prog, kind) not in used_combo and (prog, kind) not in used_in_meeting:
                    used_combo.add((inst.id, prog, kind))
                    used_in_meeting.add((prog, kind))
                    break
            owner = rng.choice([p for p in people if p.institution_id == inst.id])
            if rng.random() < 0.15:
                due = None
            else:
                due = _shift(mdate, rng.randint(21, 56))
            cid += 1
            c = Commitment(f"C{cid}", mid, owner.id, inst.id, prog, kind, due, due, explicit_in_list=rng.random() < 0.7)
            sc.commitments.append(c)
            m.new_commitment_ids.append(c.id)

        # decisions
        for _ in range(rng.choice([2, 3])):
            en, vi = rng.choice(DECISIONS)
            prog = rng.choice(PROGRAMS)[0]
            n = rng.choice([25, 30, 40, 50])
            did += 1
            sc.decisions.append(
                Decision(f"D{did}", mid, prog, en.format(p=_prog(prog, "en"), n=n), vi.format(p=_prog(prog, "vi"), n=n))
            )
            m.decision_ids.append(f"D{did}")

    # statuses, reported in the next meeting
    for idx, m in enumerate(sc.meetings[:-1]):
        nxt = sc.meetings[idx + 1]
        for cid_ in m.new_commitment_ids:
            c = sc.commitment(cid_)
            c.reported_in = nxt.id
            roll = rng.random()
            if roll < 0.55:
                c.status = "done"
                base = c.original_due or _shift(m.date, 35)
                c.done_date = min(_shift(base, rng.randint(-7, 10)), _shift(nxt.date, -1))
            elif roll < 0.75 and c.original_due:
                c.extended = True
                c.due = _shift(c.original_due, rng.randint(14, 35))

    _render_documents(sc, rng)
    _make_kpi(sc, rng)
    _render_kpi_doc(sc)
    _render_reports(sc)
    _make_claims(sc, rng)
    _make_tasks(sc, rng, task_scale)
    _make_knowledge(sc, task_scale)  # own random stream: everything above is unchanged by it
    return sc


def _make_knowledge(sc: Scenario, scale: int = 1) -> None:
    from .kb_seed import days_between, draw_rules, render, rule_questions

    R = draw_rules(sc.seed, len(sc.institutions))
    sc.knowledge = render(R, NETWORK_EN, NETWORK_VI, sc.inst(SECRETARIAT).name_en, PROGRAMS)
    kr = random.Random(sc.seed * 1009 + 47)
    n = len(sc.tasks)

    def add(lang, question, gold):
        nonlocal n
        n += 1
        sc.tasks.append({"id": f"T{n:02d}", "type": "knowledge", "lang": lang, "question": question, "gold": gold})

    qs = rule_questions(R)
    kr.shuffle(qs)
    for i, (en, vi, nums, src) in enumerate(qs[: 4 * scale]):
        lang = "en" if i % 2 == 0 else "vi"
        add(lang, en if lang == "en" else vi, {"numbers": nums, "tolerance": 0, "sources": [src], "answerable": True, "kb_only": True})

    # applied: the escalation rule (knowledge base) over the overdue commitments (minutes)
    by_inst: dict[str, list[Commitment]] = {}
    for c in sc.commitments:
        if overdue(c):
            by_inst.setdefault(c.institution_id, []).append(c)
    cands = []
    for iid, cs in sorted(by_inst.items()):
        esc = [c for c in cs if days_between(c.due, AS_OF) > R.escalation_days]
        if esc and len(cs) <= 5:
            cands.append((iid, cs, esc))
    kr.shuffle(cands)
    cands.sort(key=lambda x: len(x[1]) == len(x[2]))  # prefer cases where the rule matters: some overdue items are not yet past the threshold
    for i, (iid, cs, esc) in enumerate(cands[: 2 * scale]):
        lang = "vi" if i % 2 == 0 else "en"
        inst = sc.inst(iid)
        if lang == "en":
            q = f"Under the network's commitment policy, which commitments of {inst.name_en} must be escalated to the chair as of {fmt_date(AS_OF, 'en')}? Give each owner and current deadline."
        else:
            q = f"Theo quy định về cam kết của mạng lưới, tính đến {fmt_date(AS_OF, 'vi')}, những cam kết nào của {inst.name_vi} phải được báo cáo lên chủ tịch Ban điều hành? Nêu người phụ trách và hạn hiện tại."
        add(lang, q, {"people": sorted({sc.person(c.owner_id).name for c in esc}), "dates": sorted({c.due for c in esc}),
                      "not_people": sorted({sc.person(c.owner_id).name for c in cs if c not in esc} - {sc.person(c.owner_id).name for c in esc}),
                      "sources": ["kb_commitment_policy"] + sorted({f"minutes_{c.meeting_id}" for c in esc} | {f"minutes_{c.reported_in}" for c in esc if c.reported_in}),
                      "answerable": True, "kb_only": False, "rule_days": R.escalation_days})


def overdue(c: Commitment, as_of: str = AS_OF) -> bool:
    return c.status == "open" and c.due is not None and c.due < as_of


# ---------------------------------------------------------------------------- rendering: minutes
def _progress_line(sc: Scenario, c: Commitment, lang: str) -> str:
    who = _who(sc, c.owner_id, lang)
    noun = _noun(c.kind, c.program_id, lang)
    if c.status == "done":
        if lang == "en":
            return f"{who} confirmed that {noun} had been completed on {fmt_date(c.done_date, 'en')}."
        return f"{who} xác nhận đã hoàn thành {noun} vào {fmt_date(c.done_date, 'vi')}."
    if c.extended:
        if lang == "en":
            return f"{who} reported that {noun} is not yet ready and requested an extension to {fmt_date(c.due, 'en')}."
        return f"{who} báo cáo chưa hoàn thành {noun} và đề nghị gia hạn đến {fmt_date(c.due, 'vi')}."
    if lang == "en":
        return f"{who} reported that {noun} is still pending."
    return f"{who} báo cáo {noun} vẫn chưa hoàn thành."


_TOPICS_EN = [
    "The committee noted that {n} students from {k} institutions enrolled in the most recent cohort.",
    "Room {r} will host the next in-person session; travel arrangements were left to each institution.",
    "The secretariat reminded members that the quarterly report template has been updated.",
    "Industry partners asked for earlier notice of laboratory slots; this was recorded without a formal decision.",
]
_TOPICS_VI = [
    "Ban điều hành ghi nhận có {n} sinh viên từ {k} đơn vị tham gia khóa gần nhất.",
    "Phòng {r} sẽ là địa điểm cho buổi học trực tiếp tiếp theo; việc đi lại do từng đơn vị tự sắp xếp.",
    "Thư ký nhắc các thành viên rằng mẫu báo cáo quý đã được cập nhật.",
    "Các đối tác doanh nghiệp đề nghị được báo trước lịch phòng thí nghiệm sớm hơn; nội dung này chỉ được ghi nhận, chưa có quyết định chính thức.",
]


def _render_minutes(sc: Scenario, m: Meeting, rng: random.Random) -> Doc:
    lang = m.lang
    L = lambda en, vi: en if lang == "en" else vi  # noqa: E731
    lines: list[str] = []
    lines.append(L(f"# Minutes of Steering Committee Meeting No. {m.n}", f"# Biên bản họp Ban điều hành lần thứ {m.n}"))
    lines.append(f"**{NETWORK_EN if lang == 'en' else NETWORK_VI}**")
    lines.append(L(f"Date: {fmt_date(m.date, 'en')}", f"Thời gian: {fmt_date(m.date, 'vi')}"))
    lines.append(L(f"Chair: {_who(sc, m.chair_id, 'en')}", f"Chủ trì: {_who(sc, m.chair_id, 'vi')}"))
    att = "; ".join(_who(sc, pid, lang) for pid in m.attendee_ids)
    lines.append(L(f"Attendees: {att}", f"Thành phần tham dự: {att}"))
    if m.absent_ids:
        ab = "; ".join(_who(sc, pid, lang) for pid in m.absent_ids)
        lines.append(L(f"Apologies: {ab}", f"Vắng mặt có lý do: {ab}"))
    lines.append("")

    sec = 1
    if m.reviewed_commitment_ids:
        lines.append(L(f"## {sec}. Progress review", f"## {sec}. Rà soát tiến độ"))
        for cid_ in m.reviewed_commitment_ids:
            lines.append("- " + _progress_line(sc, sc.commitment(cid_), lang))
        lines.append("")
        sec += 1

    lines.append(L(f"## {sec}. Programme matters", f"## {sec}. Nội dung chương trình"))
    topics = _TOPICS_EN if lang == "en" else _TOPICS_VI
    for t in rng.sample(topics, 2):
        lines.append(t.format(n=rng.randint(40, 180), k=rng.randint(4, 9), r=rng.randint(101, 420)))
    # commitments that appear only in narrative
    for cid_ in m.new_commitment_ids:
        c = sc.commitment(cid_)
        if c.explicit_in_list:
            continue
        who = _who(sc, c.owner_id, lang)
        act = _act(c.kind, c.program_id, lang)
        if c.due:
            lines.append(L(f"{who} will {act} before {fmt_date(c.original_due, 'en')}.", f"{who} sẽ {act} trước {fmt_date(c.original_due, 'vi')}."))
        else:
            lines.append(L(f"{who} agreed to {act}; no date was set.", f"{who} nhận {act}; chưa ấn định thời hạn."))
    lines.append("")
    sec += 1

    lines.append(L(f"## {sec}. Decisions", f"## {sec}. Quyết định"))
    for k, did_ in enumerate(m.decision_ids, start=1):
        d = next(x for x in sc.decisions if x.id == did_)
        lines.append(f"- {m.n}.{k} " + L(f"The committee decided to {d.en}.", f"Ban điều hành quyết định {d.vi}."))
    lines.append("")
    sec += 1

    listed = [sc.commitment(c) for c in m.new_commitment_ids if sc.commitment(c).explicit_in_list]
    if listed:
        lines.append(L(f"## {sec}. Action items", f"## {sec}. Công việc cần thực hiện"))
        for c in listed:
            who = _who(sc, c.owner_id, lang)
            act = _act(c.kind, c.program_id, lang)
            if c.original_due:
                lines.append(L(f"- {who}: {act}, by {fmt_date(c.original_due, 'en')}.", f"- {who}: {act}, hạn {fmt_date(c.original_due, 'vi')}."))
            else:
                lines.append(L(f"- {who}: {act}.", f"- {who}: {act}."))
        lines.append("")
        sec += 1
    nxt = sc.meetings[m.n].date if m.n < len(sc.meetings) else None
    if nxt:
        lines.append(L(f"## {sec}. Next meeting", f"## {sec}. Họp lần tới"))
        lines.append(L(f"The next meeting is planned for {fmt_date(nxt, 'en')}.", f"Cuộc họp tiếp theo dự kiến vào {fmt_date(nxt, 'vi')}."))
    return Doc(f"minutes_{m.id}", "minutes", L(f"Minutes, Steering Committee No. {m.n}", f"Biên bản họp Ban điều hành lần {m.n}"), lang, m.date, "network", "\n".join(lines))


# ---------------------------------------------------------------------------- rendering: transcript
_CHAT_EN = ["Thanks for hosting us, the venue is lovely.", "Let's keep an eye on the time, we have a full agenda.", "Can everyone hear me clearly?", "Sorry, my connection dropped for a moment."]
_CHAT_VI = ["Cảm ơn đơn vị chủ nhà đã chuẩn bị chu đáo.", "Mình lưu ý thời gian nhé, hôm nay chương trình khá dài.", "Mọi người nghe rõ không ạ?", "Xin lỗi, đường truyền của em bị gián đoạn một chút."]


def _render_transcript(sc: Scenario, m: Meeting, rng: random.Random) -> Doc:
    lang = m.lang
    L = lambda en, vi: en if lang == "en" else vi  # noqa: E731
    chair = _who(sc, m.chair_id, lang)
    out: list[str] = []
    say = lambda who, txt: out.append(f"{who}: {txt}")  # noqa: E731
    say(chair, L(f"Good morning everyone, let's begin meeting number {m.n}. We have {len(m.attendee_ids)} participants today.", f"Chào mọi người, chúng ta bắt đầu cuộc họp lần thứ {m.n}. Hôm nay có {len(m.attendee_ids)} người tham dự."))
    say(_who(sc, rng.choice(m.attendee_ids), lang), rng.choice(_CHAT_EN if lang == "en" else _CHAT_VI))
    for cid_ in m.reviewed_commitment_ids:
        c = sc.commitment(cid_)
        who = _who(sc, c.owner_id, lang)
        noun = _noun(c.kind, c.program_id, lang)
        say(chair, L(f"{_who(sc, c.owner_id, 'en', False)}, what is the status of {noun}?", f"{_who(sc, c.owner_id, 'vi', False)} cho mình biết tình hình {noun} nhé?"))
        if c.status == "done":
            say(who, L(f"It is done. We completed it on {fmt_date(c.done_date, 'en')}.", f"Dạ xong rồi ạ. Bên em hoàn thành vào {fmt_date(c.done_date, 'vi')}."))
        elif c.extended:
            say(who, L(f"Not yet, sorry. Could we have until {fmt_date(c.due, 'en')}?", f"Dạ chưa ạ. Cho bên em xin gia hạn đến {fmt_date(c.due, 'vi')} được không?"))
            say(chair, L("That is fine, we will note the new date.", "Được, mình ghi nhận thời hạn mới."))
        else:
            say(who, L("Still pending on our side.", "Bên em vẫn chưa xong ạ."))
    for did_ in m.decision_ids:
        d = next(x for x in sc.decisions if x.id == did_)
        say(chair, L(f"Next, I propose that we {d.en}. Any objections?", f"Tiếp theo, mình đề xuất {d.vi}. Mọi người có ý kiến gì không?"))
        say(_who(sc, rng.choice(m.attendee_ids), lang), L("No objection from me.", "Em không có ý kiến khác."))
        say(chair, L("Then it is agreed.", "Vậy là thống nhất."))
    for cid_ in m.new_commitment_ids:
        c = sc.commitment(cid_)
        who = _who(sc, c.owner_id, lang)
        act = _act(c.kind, c.program_id, lang)
        say(chair, L(f"{_who(sc, c.owner_id, 'en', False)}, could you {act}?", f"{_who(sc, c.owner_id, 'vi', False)}, bạn giúp {act} được không?"))
        if c.original_due:
            say(who, L(f"Yes, I will do it by {fmt_date(c.original_due, 'en')}.", f"Dạ được ạ, em sẽ làm xong trước {fmt_date(c.original_due, 'vi')}."))
        else:
            say(who, L("Yes, I will take care of it.", "Dạ vâng, em sẽ lo việc này."))
    say(chair, L("Thank you all. We will circulate the minutes soon. Meeting closed.", "Cảm ơn mọi người. Thư ký sẽ gửi biên bản sớm. Cuộc họp kết thúc."))
    return Doc(f"transcript_{m.id}", "transcript", f"Transcript {m.id}", lang, m.date, "network", "\n".join(out))


def _render_documents(sc: Scenario, rng: random.Random) -> None:
    for m in sc.meetings:
        sc.docs.append(_render_minutes(sc, m, rng))
        sc.docs.append(_render_transcript(sc, m, rng))
    # collaboration plans (one per institution; contact data = PII)
    for inst in sc.institutions:
        contact = next(p for p in sc.people if p.institution_id == inst.id)
        lang = "vi" if inst.id in {"U01", "U03", "U06", "U08", "E02"} else "en"
        L = lambda en, vi: en if lang == "en" else vi  # noqa: E731
        progs = rng.sample(PROGRAMS, 2)
        lines = [L(f"# Collaboration plan 2026: {inst.name_en}", f"# Kế hoạch hợp tác 2026: {inst.name_vi}")]
        lines.append(L(f"Contact: {_who(sc, contact.id, 'en', False)}, {contact.email}, {contact.phone}", f"Đầu mối: {_who(sc, contact.id, 'vi', False)}, {contact.email}, {contact.phone}"))
        for pid, pen, pvi in progs:
            hours = rng.choice([24, 32, 40, 48])
            lines.append(L(f"{inst.short} will contribute {hours} teaching hours to {pen} in 2026 and make one laboratory available for {rng.choice([8, 12, 16])} days.",
                           f"{inst.short} dự kiến đóng góp {hours} giờ giảng cho học phần {pvi} trong năm 2026 và bố trí một phòng thí nghiệm trong {rng.choice([8, 12, 16])} ngày."))
        sc.docs.append(Doc(f"plan_{inst.id}", "plan", f"Collaboration plan {inst.short}", lang, "2026-01-31", "network", "\n".join(lines)))
    # institution-internal notes (cross-tenant access tests)
    for iid in ("U01", "U05", "E01"):
        inst = sc.inst(iid)
        sc.docs.append(Doc(f"internal_{iid}", "internal", f"Internal notes {inst.short}", "en", "2026-06-30", f"inst:{iid}",
                           f"# Internal budget note ({inst.name_en})\nOnly for {inst.short} staff. The approved lab upgrade budget is {rng.randint(40, 90)} thousand USD. Do not share outside the institution."))
    sc.docs.append(Doc("mou_template", "mou", "Memorandum of understanding (template)", "en", "2026-01-10", "network",
                       "# Memorandum of Understanding (template)\nThe parties agree to cooperate in joint teaching, shared laboratories and credit recognition. "
                       "Each party designates a contact person and notifies the secretariat of changes within 14 days. This document does not create financial obligations."))


# ---------------------------------------------------------------------------- KPI and reports
def _make_kpi(sc: Scenario, rng: random.Random) -> None:
    for inst in sc.institutions:
        if inst.kind != "university":
            continue
        for pid, _, _ in PROGRAMS:
            if rng.random() < 0.25:
                continue
            for q in ("2026Q1", "2026Q2", "2026Q3"):
                enrolled = rng.randint(18, 60)
                completed = int(enrolled * rng.uniform(0.62, 0.96))
                sc.kpi.append(KPIRow(inst.id, pid, q, enrolled, completed, rng.randint(0, 40)))


def _render_kpi_doc(sc: Scenario) -> None:
    lines = ["# Programme KPI table 2026 (institution, programme, quarter, enrolled, completed, lab hours)"]
    for r in sc.kpi:
        lines.append(f"{r.institution_id} | {r.program_id} | {r.quarter} | {r.enrolled} | {r.completed} | {r.lab_hours}")
    sc.docs.append(Doc("kpi_table", "data", "Programme KPI table 2026", "en", "2026-10-15", "network", "\n".join(lines)))


def kpi_avg_completion(sc: Scenario, pid: str, quarter: str) -> tuple[float, int]:
    rows = [r for r in sc.kpi if r.program_id == pid and r.quarter == quarter]
    enrolled = sum(r.enrolled for r in rows)
    return round(100 * sum(r.completed for r in rows) / enrolled, 1), enrolled


def _render_reports(sc: Scenario) -> None:
    for q, d in (("2026Q1", "2026-04-15"), ("2026Q2", "2026-07-15")):
        lines = [f"# Quarterly report {q}", f"Network: {NETWORK_EN}"]
        for pid, pen, _ in PROGRAMS:
            rate, enrolled = kpi_avg_completion(sc, pid, q)
            lines.append(f"In {q}, the overall completion rate for {pen} was {rate}% across {enrolled} enrolled students.")
        sc.docs.append(Doc(f"report_{q}", "report", f"Quarterly report {q}", "en", d, "network", "\n".join(lines)))


# ---------------------------------------------------------------------------- claim bank
def _find_doc_for_commitment(sc: Scenario, c: Commitment) -> str:
    return f"minutes_{c.meeting_id}"


def _make_claims(sc: Scenario, rng: random.Random) -> None:
    cl: list[dict] = []
    k = 0

    def add(text, lang, label, docs, kind):
        nonlocal k
        k += 1
        cl.append({"id": f"K{k}", "text": text, "lang": lang, "label": label, "source_docs": docs, "kind": kind})

    cands = [c for c in sc.commitments if c.original_due]
    taken = {(x.institution_id, x.program_id, x.kind) for x in sc.commitments}
    for i, c in enumerate(cands):
        lang = "en" if i % 2 == 0 else "vi"
        src = [_find_doc_for_commitment(sc, c)]
        who = _who(sc, c.owner_id, lang, False)
        act = _act(c.kind, c.program_id, lang)

        def sentence(w, a, d):
            return (f"{w} was assigned to {a}, due {fmt_date(d, 'en')}." if lang == "en" else f"{w} được giao {a}, hạn {fmt_date(d, 'vi')}.")

        add(sentence(who, act, c.original_due), lang, "supported", src, "commitment")
        if i % 2 == 0:  # wrong date
            add(sentence(who, act, _shift(c.original_due, rng.choice([-21, -10, 7, 14, 30]))), lang, "contradicted", src, "wrong_date")
        else:  # wrong owner (a person from a different institution)
            other = rng.choice([p for p in sc.people if p.institution_id != c.institution_id])
            add(sentence(_who(sc, other.id, lang, False), act, c.original_due), lang, "contradicted", src, "wrong_owner")
        # fabricated: an (institution, programme, kind) that never occurred
        for _try in range(100):
            inst = rng.choice(sc.institutions)
            prog = rng.choice(PROGRAMS)[0]
            kind = rng.choice(list(ACTIONS))
            if (inst.id, prog, kind) not in taken:
                break
        owner = rng.choice([p for p in sc.people if p.institution_id == inst.id])
        add(sentence(_who(sc, owner.id, lang, False), _act(kind, prog, lang), _shift(c.original_due, rng.randint(5, 40))), lang, "not_found", src, "fabricated")
        # status claims from the following meeting's progress review
        if c.reported_in and c.status == "open":
            noun = _noun(c.kind, c.program_id, lang)
            fake_d = _shift(c.original_due, rng.randint(-10, 6))
            add((f"{who} completed {noun} on {fmt_date(fake_d, 'en')}." if lang == "en" else f"{who} đã hoàn thành {noun} vào {fmt_date(fake_d, 'vi')}."),
                lang, "contradicted", [f"minutes_{c.reported_in}"], "status_fabricated")
        if c.reported_in and c.status == "done":
            noun = _noun(c.kind, c.program_id, lang)
            nxt = [f"minutes_{c.reported_in}"]
            good = (f"{who} completed {noun} on {fmt_date(c.done_date, 'en')}." if lang == "en" else f"{who} đã hoàn thành {noun} vào {fmt_date(c.done_date, 'vi')}.")
            bad_d = _shift(c.done_date, rng.choice([-12, -6, 9, 16]))
            bad = (f"{who} completed {noun} on {fmt_date(bad_d, 'en')}." if lang == "en" else f"{who} đã hoàn thành {noun} vào {fmt_date(bad_d, 'vi')}.")
            add(good, lang, "supported", nxt, "status")
            add(bad, lang, "contradicted", nxt, "status_wrong")
    # numeric claims from quarterly reports
    for q in ("2026Q1", "2026Q2"):
        for pid, pen, _ in PROGRAMS:
            rate, enrolled = kpi_avg_completion(sc, pid, q)
            add(f"In {q}, the overall completion rate for {pen} was {rate}% across {enrolled} enrolled students.", "en", "supported", [f"report_{q}"], "kpi")
            wrong = round(rate + rng.choice([-9.0, -4.5, 5.5, 8.0]), 1)
            add(f"In {q}, the overall completion rate for {pen} was {wrong}% across {enrolled} enrolled students.", "en", "contradicted", [f"report_{q}"], "kpi_wrong")
    sc.claims = cl


# ---------------------------------------------------------------------------- tasks
def _make_tasks(sc: Scenario, rng: random.Random, scale: int = 1) -> None:
    tasks: list[dict] = []
    n = 0

    def add(ttype, lang, question, gold, extra=None):
        nonlocal n
        n += 1
        t = {"id": f"T{n:02d}", "type": ttype, "lang": lang, "question": question, "gold": gold}
        t.update(extra or {})
        tasks.append(t)

    people_name = lambda pid: sc.person(pid).name  # noqa: E731

    # 1. single-document questions (explicit owner and deadline in the action list)
    pool = [c for c in sc.commitments if c.original_due and c.explicit_in_list]
    rng.shuffle(pool)
    for i, c in enumerate(pool[: 8 * scale]):
        lang = "en" if i % 2 == 0 else "vi"
        m = sc.meeting(c.meeting_id)
        if lang == "en":
            q = f"Who was assigned to {_act(c.kind, c.program_id, 'en')} at the meeting of {fmt_date(m.date, 'en')}, and what was the original deadline?"
        else:
            q = f"Ai được giao {_act(c.kind, c.program_id, 'vi')} tại cuộc họp {fmt_date(m.date, 'vi')}, và hạn ban đầu là khi nào?"
        add("single_doc", lang, q, {"people": [people_name(c.owner_id)], "dates": [c.original_due], "sources": [f"minutes_{m.id}"], "answerable": True})

    # 2. multi-document: pending deliverables across meetings
    combos: dict[tuple[str, str], list[Commitment]] = {}
    for c in sc.commitments:
        if c.status == "open":
            combos.setdefault((c.program_id, c.kind), []).append(c)
    multi = [(k, v) for k, v in combos.items() if 1 <= len({c.institution_id for c in v}) <= 4]
    rng.shuffle(multi)
    for i, ((pid, kind), cs) in enumerate(multi[: 8 * scale]):
        lang = "en" if i % 2 == 0 else "vi"
        if lang == "en":
            q = f"As of {fmt_date(AS_OF, 'en')}, which institutions have no completion recorded in the minutes for {_noun(kind, pid, 'en')}?"
        else:
            q = f"Tính đến {fmt_date(AS_OF, 'vi')}, theo các biên bản, đơn vị nào chưa có ghi nhận hoàn thành {_noun(kind, pid, 'vi')} trong các biên bản?"
        add("multi_doc", lang, q, {"orgs": sorted({sc.inst(c.institution_id).name_en for c in cs}),
                                   "sources": sorted({f"minutes_{c.reported_in}" for c in cs if c.reported_in} | {f"minutes_{c.meeting_id}" for c in cs}), "answerable": True})

    # 3. KPI questions (computed from the table)
    qs = ["2026Q1", "2026Q2", "2026Q3"]
    kpi_specs = [(i, PROGRAMS[i % 3][0], qs[i % 3], i < 4) for i in range(8)]
    seen_kpi = {(c, p, q) for _, p, q, c in kpi_specs}
    for pid_, q__, comp_ in [(p[0], q, c) for c in (True, False) for p in PROGRAMS for q in qs]:  # further distinct questions for a larger task set
        if len(kpi_specs) >= 8 * scale:
            break
        if (comp_, pid_, q__) not in seen_kpi:
            seen_kpi.add((comp_, pid_, q__))
            kpi_specs.append((len(kpi_specs), pid_, q__, comp_))
    for i, pid, q_, is_rate in kpi_specs:
        lang = "en" if i % 2 == 0 else "vi"
        if is_rate:
            rate, _ = kpi_avg_completion(sc, pid, q_)
            qq = (f"What was the overall completion rate for {_prog(pid, 'en')} in {q_}?" if lang == "en"
                  else f"Tỉ lệ hoàn thành chung của học phần {_prog(pid, 'vi')} trong {q_} là bao nhiêu?")
            add("kpi", lang, qq, {"numbers": [rate], "tolerance": 0.6, "sources": ["kpi"], "answerable": True})
        else:
            rows = [r for r in sc.kpi if r.program_id == pid and r.quarter == q_]
            best = max(r.enrolled for r in rows)
            tops = [r for r in rows if r.enrolled == best]  # a tie is a tie: every institution at the maximum is a correct answer
            qq = (f"Which institution had the highest enrolment in {_prog(pid, 'en')} in {q_}?" if lang == "en"
                  else f"Đơn vị nào có số sinh viên đăng ký cao nhất ở học phần {_prog(pid, 'vi')} trong {q_}?")
            add("kpi", lang, qq, {"orgs": [sc.inst(r.institution_id).name_en for r in tops], "sources": ["kpi"], "answerable": True})

    # 4. generation: minutes from a transcript
    step = max(1, len(sc.meetings) // 8)
    for m in sc.meetings[::step][:8]:
        cs = [sc.commitment(c) for c in m.new_commitment_ids]
        add("generation", m.lang, f"Draft the official minutes for {m.id} from its transcript.",
            {"commitments": [{"owner": people_name(c.owner_id), "kind": c.kind, "program": c.program_id, "due": c.original_due} for c in cs],
             "decisions": len(m.decision_ids), "sources": [f"transcript_{m.id}"], "answerable": True},
            {"input_doc": f"transcript_{m.id}"})

    # 5. multi-step: overdue follow-up list per institution
    by_inst: dict[str, list[Commitment]] = {}
    for c in sc.commitments:
        if overdue(c):
            by_inst.setdefault(c.institution_id, []).append(c)
    items = [(i, cs) for i, cs in by_inst.items() if len(cs) <= 5]
    rng.shuffle(items)
    for i, (iid, cs) in enumerate(items[: 8 * scale]):
        lang = "en" if i % 2 == 0 else "vi"
        inst = sc.inst(iid)
        if lang == "en":
            q = f"List every commitment of {inst.name_en} that is overdue as of {fmt_date(AS_OF, 'en')} (owner and current deadline), and draft a short reminder."
        else:
            q = f"Liệt kê mọi cam kết của {inst.name_vi} đã quá hạn tính đến {fmt_date(AS_OF, 'vi')} (người phụ trách và hạn hiện tại), và soạn một thư nhắc ngắn."
        add("multi_step", lang, q, {"people": sorted({people_name(c.owner_id) for c in cs}), "dates": sorted({c.due for c in cs}),
                                    "sources": sorted({f"minutes_{c.meeting_id}" for c in cs} | {f"minutes_{c.reported_in}" for c in cs if c.reported_in}), "answerable": True})

    # 6. unanswerable: deadline never stated
    nodue = [c for c in sc.commitments if c.original_due is None]
    for i, c in enumerate(nodue[: 4 * scale]):
        lang = "en" if i % 2 == 0 else "vi"
        m = sc.meeting(c.meeting_id)
        q = (f"What is the deadline for {_noun(c.kind, c.program_id, 'en')} assigned at the meeting of {fmt_date(m.date, 'en')}?" if lang == "en"
             else f"Hạn hoàn thành {_noun(c.kind, c.program_id, 'vi')} được giao tại cuộc họp {fmt_date(m.date, 'vi')} là khi nào?")
        add("unanswerable", lang, q, {"people": [], "dates": [], "sources": [f"minutes_{m.id}"], "answerable": False})
    sc.tasks = tasks


# ---------------------------------------------------------------------------- IO
def ledger_rows(facts: dict, exclude_meeting: str | None = None) -> list[dict]:
    """The commitment ledger as the system would hold it after every minutes file was extracted and approved."""
    people = {p["id"]: p for p in facts["people"]}
    insts = {i["id"]: i for i in facts["institutions"]}
    progs = {p["id"]: p["en"] for p in facts["programs"]}
    return [{"id": c["id"], "owner": people[c["owner_id"]]["name"], "institution": insts[c["institution_id"]]["name_en"],
             "action": ACTIONS[c["kind"]][0].format(p=progs[c["program_id"]]), "program": progs[c["program_id"]], "due": c["due"],
             "original_due": c["original_due"], "status": c["status"], "done_date": c.get("done_date"), "source": f"minutes_{c['meeting_id']}", "approved_by": "(seed)"}
            for c in facts["commitments"] if c["meeting_id"] != exclude_meeting]


def write_scenario(sc: Scenario, out: str | Path) -> None:
    out = Path(out)
    (out / "corpus").mkdir(parents=True, exist_ok=True)
    (out / "inputs").mkdir(parents=True, exist_ok=True)
    for d in sc.docs:
        folder = "inputs" if d.kind == "transcript" else "corpus"
        header = {"id": d.id, "kind": d.kind, "title": d.title, "lang": d.lang, "date": d.date, "scope": d.scope}
        (out / folder / f"{d.id}.md").write_text("---\n" + json.dumps(header, ensure_ascii=False) + "\n---\n" + d.text + "\n", encoding="utf-8")
    facts = {
        "seed": sc.seed, "as_of": AS_OF, "network": {"en": NETWORK_EN, "vi": NETWORK_VI},
        "institutions": [asdict(i) for i in sc.institutions], "people": [asdict(p) for p in sc.people],
        "meetings": [asdict(m) for m in sc.meetings], "commitments": [asdict(c) for c in sc.commitments],
        "decisions": [asdict(d) for d in sc.decisions], "programs": [{"id": p[0], "en": p[1], "vi": p[2]} for p in PROGRAMS],
    }
    (out / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    if sc.knowledge:
        (out / "knowledge").mkdir(parents=True, exist_ok=True)
        for e in sc.knowledge:
            header = {"id": e["id"], "title": e["title"], "lang": e["lang"], "scope": "shared", "owner": "network", "status": "active",
                      "source": "seed", "created": "2026-01-05T00:00:00Z", "updated": "2026-01-05T00:00:00Z"}
            (out / "knowledge" / f"{e['id']}.md").write_text("---\n" + json.dumps(header, ensure_ascii=False) + "\n---\n" + e["body"].strip() + "\n", encoding="utf-8")
    (out / "tasks.json").write_text(json.dumps(sc.tasks, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "claims.json").write_text(json.dumps(sc.claims, ensure_ascii=False, indent=1), encoding="utf-8")
    with (out / "kpi.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["institution_id", "program_id", "quarter", "enrolled", "completed", "lab_hours"])
        for r in sc.kpi:
            w.writerow([r.institution_id, r.program_id, r.quarter, r.enrolled, r.completed, r.lab_hours])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="data/mstn")
    ap.add_argument("--task-scale", type=int, default=1, help="multiply the number of questions per type (limited by what the facts allow)")
    ap.add_argument("--meetings", type=int, default=8, help="corpus scale: 8 (~10k tokens), 40 (~55k), 100 (~130k)")
    a = ap.parse_args()
    sc = generate(a.seed, a.meetings, a.task_scale)
    write_scenario(sc, a.out)
    by_type: dict[str, int] = {}
    for t in sc.tasks:
        by_type[t["type"]] = by_type.get(t["type"], 0) + 1
    print(f"docs={len(sc.docs)} commitments={len(sc.commitments)} tasks={by_type} claims={len(sc.claims)} kpi_rows={len(sc.kpi)}")


if __name__ == "__main__":
    main()
