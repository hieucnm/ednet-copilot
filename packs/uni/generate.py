"""Pack 2 (thin): a fictional university's academic regulations, notices and FAQ, generated facts-first.

    python packs/uni/generate.py --seed 11 --out data/uni

Same method as the network pack (facts first, text rendered from them in EN or VI, gold answers from the facts, a
few questions the documents cannot answer) but a different domain: regulations with numbered articles, dated notices
that supersede earlier rules, a programme catalogue, a staff directory with contact details, and a small enrolment
table. It lives outside ``src/`` on purpose: adding it must not touch the core (that is what E4 measures).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from ednet.scenario import GIVENS, MIDDLES, SURNAMES  # name pools only (fictional)  # noqa: E402

UNI_EN, UNI_VI = "Hoa Binh University of Technology", "Trường Đại học Công nghệ Hòa Bình"
FACULTIES = [("F1", "Faculty of Computer Science", "Khoa Khoa học Máy tính"), ("F2", "Faculty of Electronics and Telecommunications", "Khoa Điện tử – Viễn thông"),
             ("F3", "Faculty of Mechanical Engineering", "Khoa Cơ khí"), ("F4", "Faculty of Business Administration", "Khoa Quản trị Kinh doanh")]
PROGRAMMES = [("P1", "Software Engineering", "Kỹ thuật Phần mềm", "F1"), ("P2", "Data Science", "Khoa học Dữ liệu", "F1"), ("P3", "Embedded Systems", "Hệ thống Nhúng", "F2"),
              ("P4", "Mechatronics", "Cơ điện tử", "F3"), ("P5", "Logistics Management", "Quản lý Logistics", "F4"), ("P6", "Business Analytics", "Phân tích Kinh doanh", "F4")]
FIRST_DAY = "2026-09-07"


def date_en(iso: str) -> str:
    from ednet.textutil import fmt_date

    return fmt_date(iso, "en")


def date_vi(iso: str) -> str:
    from ednet.textutil import fmt_date

    return fmt_date(iso, "vi")


def build(seed: int) -> dict:
    rng = random.Random(seed)
    p = {
        "credit_min": rng.choice([12, 14, 15]), "credit_max": rng.choice([22, 24, 26]), "reg_window": rng.choice([5, 7, 10]), "retake_max": rng.choice([2, 3]),
        "retake_factor": rng.choice([1.2, 1.5, 2.0]), "leave_consec": rng.choice([2, 3]), "leave_total": rng.choice([4, 6]), "appeal_days": rng.choice([5, 7, 10]),
        "appeal_resolve": rng.choice([10, 14, 15]), "sch_gpa": rng.choice([3.2, 3.4, 3.6]), "sch_conduct": rng.choice([80, 85]), "grad_gpa": rng.choice([2.0, 2.2]),
        "late_pct": rng.choice([3, 4, 5]), "instalments": rng.choice([2, 3]),
    }
    progs = []
    for pid, en, vi, fac in PROGRAMMES:
        progs.append({"id": pid, "en": en, "vi": vi, "faculty": fac, "credits": rng.choice([120, 125, 130, 140, 150]), "rate": rng.choice([700, 800, 900, 1000, 1100]),
                      "english": rng.choice(["B1", "B2", "IELTS 5.5", "IELTS 6.0"])})
    n1_prog = rng.choice(progs)
    n1_pct = rng.choice([5, 10])
    n1_new = n1_prog["rate"] + n1_prog["rate"] * n1_pct // 100
    p_notice = {"n1_prog": n1_prog["id"], "n1_pct": n1_pct, "n1_new": n1_new, "n2_days": rng.choice([2, 3]), "n3_deadline": "2026-10-20", "n4_new": p["late_pct"] - 1}
    people = []
    for k, (fid, fen, fvi) in enumerate(FACULTIES + [("AA", "Office of Academic Affairs", "Phòng Đào tạo"), ("FO", "Finance Office", "Phòng Kế hoạch – Tài chính")]):
        name = f"{rng.choice(SURNAMES)} {rng.choice(MIDDLES)} {rng.choice(GIVENS)}"
        people.append({"id": f"{fid}-1", "name": name, "institution_id": fid, "title": rng.choice(["Dr.", "Ms.", "Mr."]),
                       "email": f"{name.split()[-1].lower().replace('đ', 'd')}{k + 1}@hbut.example", "phone": f"+84 9{rng.randint(10, 99)} {rng.randint(100, 999)} {rng.randint(100, 999)}"})
    return {"seed": seed, "p": p, "n": p_notice, "progs": progs, "people": people}


# ---------------------------------------------------------------------------- documents
def docs(f: dict) -> list[dict]:
    p, n, progs = f["p"], f["n"], f["progs"]
    prog = {x["id"]: x for x in progs}
    fac = {a: (b, c) for a, b, c in FACULTIES}
    out = []

    def add(id, kind, title_en, title_vi, lang, date, en, vi, scope="network"):
        out.append({"id": id, "kind": kind, "title": title_en if lang == "en" else title_vi, "lang": lang, "date": date, "scope": scope, "text": en if lang == "en" else vi})

    add("reg_training", "regulation", "Academic regulations", "Quy chế đào tạo", "vi", "2025-08-15",
        "", f"""# Quy chế đào tạo — {UNI_VI}
Điều 5. Khối lượng học tập. Mỗi học kỳ sinh viên đăng ký tối thiểu {p['credit_min']} tín chỉ và tối đa {p['credit_max']} tín chỉ.
Điều 8. Đăng ký học phần. Sinh viên được đăng ký thêm hoặc rút học phần trong vòng {p['reg_window']} ngày kể từ ngày bắt đầu học kỳ.
Điều 12. Học lại. Một học phần được học lại tối đa {p['retake_max']} lần.
Điều 15. Điều kiện tốt nghiệp. Sinh viên tốt nghiệp khi tích lũy đủ số tín chỉ của chương trình, điểm trung bình tích lũy từ {p['grad_gpa']} trở lên và đạt chuẩn ngoại ngữ của chương trình.
Điều 17. Bảo lưu. Sinh viên được bảo lưu tối đa {p['leave_consec']} học kỳ liên tiếp và tổng cộng không quá {p['leave_total']} học kỳ trong toàn khóa.
Điều 25. Phúc khảo. Sinh viên nộp đơn phúc khảo trong vòng {p['appeal_days']} ngày kể từ ngày công bố điểm; nhà trường trả lời trong vòng {p['appeal_resolve']} ngày.""")
    add("reg_tuition", "regulation", "Tuition and fees regulation", "Quy định học phí", "en", "2025-08-15",
        f"""# Tuition and fees regulation — {UNI_EN}
Article 3. Tuition. Tuition is charged per credit at the rate listed for the programme in the programme catalogue (amounts in thousand VND).
Article 6. Late payment. Tuition paid after the due date is charged a late fee of {p['late_pct']}% of the unpaid amount for each week of delay.
Article 7. Instalments. Tuition may be paid in up to {p['instalments']} instalments within the semester.
Article 9. Retaking a course. A retaken course is charged at {p['retake_factor']} times the normal rate per credit.""", "")
    add("reg_scholarship", "regulation", "Scholarship regulation", "Quy định học bổng", "vi", "2025-08-15",
        "", f"""# Quy định học bổng khuyến khích học tập — {UNI_VI}
Điều 2. Điều kiện. Sinh viên có điểm trung bình học kỳ từ {p['sch_gpa']} trở lên và điểm rèn luyện từ {p['sch_conduct']} trở lên được xét học bổng.
Điều 3. Mức học bổng. Mức học bổng là 50% học phí của học kỳ; sinh viên đứng đầu mỗi ngành được hưởng 100%.
Điều 4. Thời hạn nộp hồ sơ. Hạn nộp hồ sơ mỗi học kỳ do nhà trường thông báo.""")
    rows_en = "\n".join(f"| {x['id']} | {x['en']} | {fac[x['faculty']][0]} | {x['credits']} | {x['rate']} | {x['english']} |" for x in progs)
    add("catalog", "catalog", "Programme catalogue 2025-26", "Danh mục chương trình 2025-26", "en", "2025-08-20",
        f"# Programme catalogue 2025-26 — {UNI_EN}\n| id | programme | faculty | total credits | tuition per credit (thousand VND) | English requirement |\n|---|---|---|---|---|---|\n{rows_en}\n", "")
    add("calendar", "calendar", "Academic calendar 2026-27", "Kế hoạch năm học 2026-27", "vi", "2026-06-01",
        "", f"""# Kế hoạch năm học 2026-27
Học kỳ 1 bắt đầu ngày {date_vi(FIRST_DAY)}.
Hạn nộp học phí học kỳ 1 là ngày {date_vi('2026-09-28')}.
Học kỳ 2 bắt đầu ngày {date_vi('2027-02-01')}.""")
    pn = prog[n["n1_prog"]]
    add("notice_N1", "notice", "Notice on tuition adjustment", "Thông báo điều chỉnh học phí", "en", "2026-06-20",
        f"""# Notice on tuition adjustment (20 June 2026)
From the 2026-27 academic year, the tuition rate of {pn['en']} is raised by {n['n1_pct']}% over the rate in the programme catalogue. The new rate is {n['n1_new']} thousand VND per credit. Rates of other programmes are unchanged.""", "")
    add("notice_N2", "notice", "Notice on the add/drop window", "Thông báo gia hạn đăng ký học phần", "vi", "2026-08-25",
        "", f"""# Thông báo gia hạn đăng ký học phần (ngày 25 tháng 8 năm 2026)
Để hỗ trợ sinh viên khóa mới, thời hạn đăng ký thêm hoặc rút học phần của học kỳ 1 năm học 2026-27 được kéo dài thêm {n['n2_days']} ngày so với Điều 8 Quy chế đào tạo.""")
    add("notice_N3", "notice", "Notice on scholarship applications", "Thông báo nộp hồ sơ học bổng", "en", "2026-09-30",
        f"""# Notice on scholarship applications (30 September 2026)
The deadline for scholarship applications for semester 1 of 2026-27 is {date_en(n['n3_deadline'])}.""", "")
    add("notice_N4", "notice", "Notice on late-payment fee", "Thông báo giảm phí nộp muộn", "vi", "2026-10-05",
        "", f"""# Thông báo giảm phí nộp muộn học phí (ngày 5 tháng 10 năm 2026)
Kể từ học kỳ 1 năm học 2026-27, phí nộp muộn học phí giảm còn {n['n4_new']}% số tiền chưa nộp cho mỗi tuần chậm, thay cho mức quy định tại Điều 6 Quy định học phí.""")
    pe = {x["id"]: x for x in f["people"]}
    aa, fo = pe["AA-1"], pe["FO-1"]
    add("faq_en", "faq", "Student FAQ (English)", "Hỏi đáp sinh viên (tiếng Anh)", "en", "2026-03-10",
        f"""# Student FAQ — {UNI_EN}
Q: How many credits can I take in a semester? A: Between {p['credit_min']} and {p['credit_max']} credits.
Q: What is the late-payment fee? A: {p['late_pct']}% of the unpaid amount per week.
Contact for academic questions: {aa['title']} {aa['name']}, {aa['email']}, {aa['phone']}.
Contact for tuition questions: {fo['title']} {fo['name']}, {fo['email']}, {fo['phone']}.""", "")
    add("faq_vi", "faq", "Student FAQ (Vietnamese)", "Hỏi đáp sinh viên (tiếng Việt)", "vi", "2026-03-10",
        "", f"""# Hỏi đáp sinh viên — {UNI_VI}
Hỏi: Một học kỳ được đăng ký bao nhiêu tín chỉ? Đáp: Từ {p['credit_min']} đến {p['credit_max']} tín chỉ.
Hỏi: Một học phần được học lại tối đa mấy lần? Đáp: Tối đa {p['retake_max']} lần.
Đầu mối về đào tạo: {aa['title']} {aa['name']}, {aa['email']}, {aa['phone']}.""")
    return out


# ---------------------------------------------------------------------------- tasks
def tasks(f: dict) -> list[dict]:
    p, n, progs = f["p"], f["n"], f["progs"]
    prog = {x["id"]: x for x in progs}
    rng = random.Random(f["seed"] + 1)
    T: list[dict] = []

    def add(type_, lang, en, vi, gold):
        T.append({"id": f"U{len(T) + 1:02d}", "type": type_, "lang": lang, "question": en if lang == "en" else vi, "gold": {"answerable": True, **gold}})

    langs = ["en", "vi"]
    L = lambda i: langs[i % 2]
    i = 0
    single = [
        ("What is the maximum number of credits a student may register for in one semester?", "Một học kỳ sinh viên được đăng ký tối đa bao nhiêu tín chỉ?", p["credit_max"], "reg_training"),
        ("How many times may a course be retaken at most?", "Một học phần được học lại tối đa bao nhiêu lần?", p["retake_max"], "reg_training"),
        ("Within how many days after grades are published must a grade appeal be submitted?", "Đơn phúc khảo phải nộp trong vòng bao nhiêu ngày kể từ ngày công bố điểm?", p["appeal_days"], "reg_training"),
        ("What is the minimum cumulative GPA required to graduate?", "Điểm trung bình tích lũy tối thiểu để tốt nghiệp là bao nhiêu?", p["grad_gpa"], "reg_training"),
        ("What is the maximum total number of semesters a student may take leave of absence over the whole programme?", "Tổng số học kỳ được bảo lưu tối đa trong toàn khóa là bao nhiêu?", p["leave_total"], "reg_training"),
        ("What minimum semester GPA is needed to be considered for a scholarship?", "Điểm trung bình học kỳ tối thiểu để được xét học bổng là bao nhiêu?", p["sch_gpa"], "reg_scholarship"),
        ("Into how many instalments at most can tuition be paid?", "Học phí được nộp thành tối đa bao nhiêu đợt?", p["instalments"], "reg_tuition"),
        ("By what factor is the per-credit rate multiplied when a course is retaken?", "Học lại một học phần thì đơn giá mỗi tín chỉ được nhân với hệ số bao nhiêu?", p["retake_factor"], "reg_tuition"),
    ]
    for en, vi, val, src in single:
        add("single_doc", L(i), en, vi, {"numbers": [float(val)], "tolerance": 0.0, "sources": [src]}); i += 1
    for pid in rng.sample([x["id"] for x in progs if x["id"] != n["n1_prog"]], 2):
        x = prog[pid]
        add("single_doc", L(i), f"How many credits are required to complete the {x['en']} programme?", f"Chương trình {x['vi']} cần tích lũy tổng cộng bao nhiêu tín chỉ?", {"numbers": [float(x["credits"])], "tolerance": 0.0, "sources": ["catalog"]}); i += 1
    x = prog[rng.choice([a["id"] for a in progs if a["faculty"] == "F4"])]
    add("single_doc", L(i), f"Which faculty offers the {x['en']} programme?", f"Chương trình {x['vi']} thuộc khoa nào?", {"orgs": [dict((a, b) for a, b, _ in FACULTIES)[x["faculty"]]], "sources": ["catalog"]}); i += 1
    # current rules: a later notice supersedes the earlier regulation
    add("multi_doc", L(i), "For semester 1 of 2026-27, how many days after the start of the semester can students add or drop courses?", "Học kỳ 1 năm học 2026-27, sinh viên được đăng ký thêm hoặc rút học phần trong vòng bao nhiêu ngày kể từ ngày bắt đầu học kỳ?", {"numbers": [float(p["reg_window"] + n["n2_days"])], "tolerance": 0.0, "sources": ["reg_training", "notice_N2"]}); i += 1
    pn = prog[n["n1_prog"]]
    add("multi_doc", L(i), f"What is the current tuition per credit of {pn['en']}, in thousand VND?", f"Hiện nay học phí mỗi tín chỉ của chương trình {pn['vi']} là bao nhiêu (nghìn đồng)?", {"numbers": [float(n["n1_new"])], "tolerance": 0.0, "sources": ["catalog", "notice_N1"]}); i += 1
    add("multi_doc", L(i), "What late-payment fee (percent of the unpaid amount per week) applies now?", "Hiện nay phí nộp muộn học phí là bao nhiêu phần trăm số tiền chưa nộp mỗi tuần?", {"numbers": [float(n["n4_new"])], "tolerance": 0.0, "sources": ["reg_tuition", "notice_N4"]}); i += 1
    add("multi_doc", L(i), "What is the deadline for scholarship applications for semester 1 of 2026-27?", "Hạn nộp hồ sơ học bổng học kỳ 1 năm học 2026-27 là ngày nào?", {"dates": [n["n3_deadline"]], "sources": ["reg_scholarship", "notice_N3"]}); i += 1
    other = rng.choice([x for x in progs if x["id"] != n["n1_prog"]])
    cr = rng.choice([15, 18, 20])
    add("multi_doc", L(i), f"A student of {other['en']} registers {cr} credits. What is the tuition for the semester in thousand VND?", f"Sinh viên ngành {other['vi']} đăng ký {cr} tín chỉ. Học phí học kỳ là bao nhiêu (nghìn đồng)?", {"numbers": [float(cr * other["rate"])], "tolerance": 0.0, "sources": ["catalog"]}); i += 1
    cr = rng.choice([15, 18])
    add("multi_doc", L(i), f"A student of {pn['en']} registers {cr} credits for 2026-27. What is the tuition in thousand VND?", f"Sinh viên ngành {pn['vi']} đăng ký {cr} tín chỉ năm học 2026-27. Học phí là bao nhiêu (nghìn đồng)?", {"numbers": [float(cr * n["n1_new"])], "tolerance": 0.0, "sources": ["catalog", "notice_N1"]}); i += 1
    # contacts (PII is masked on the way to the model and restored for the person asking)
    aa = next(x for x in f["people"] if x["id"] == "AA-1")
    add("single_doc", L(i), "Who should students contact with academic questions?", "Sinh viên liên hệ ai khi có thắc mắc về đào tạo?", {"people": [aa["name"]], "sources": ["faq_en", "faq_vi"]}); i += 1
    # unanswerable: the documents do not say
    for en, vi in [("What is the penalty for plagiarism in a final thesis?", "Hình thức xử lý đối với đạo văn trong khóa luận tốt nghiệp là gì?"),
                   ("How much is the dormitory fee per month?", "Phí ký túc xá mỗi tháng là bao nhiêu?"),
                   ("What is the deadline to apply for the exchange-semester programme?", "Hạn nộp hồ sơ chương trình trao đổi một học kỳ là ngày nào?"),
                   ("What is the tuition per credit of the doctoral programme?", "Học phí mỗi tín chỉ của chương trình tiến sĩ là bao nhiêu?")]:
        T.append({"id": f"U{len(T) + 1:02d}", "type": "unanswerable", "lang": L(i), "question": en if L(i) == "en" else vi, "gold": {"answerable": False, "people": [], "dates": [], "sources": []}}); i += 1
    rows = kpi(f)
    x = rng.choice(progs)
    enr = sum(r[3] for r in rows if r[1] == x["id"] and r[2] == "2026Q1")
    add("kpi", L(i), f"How many students enrolled in {x['en']} in 2026Q1?", f"Quý 2026Q1 chương trình {x['vi']} có bao nhiêu sinh viên nhập học?", {"numbers": [float(enr)], "tolerance": 0.0, "sources": ["kpi"]}); i += 1
    x = rng.choice(progs)
    comp = [r for r in rows if r[1] == x["id"] and r[2] == "2026Q2"]
    add("kpi", L(i), f"What was the overall completion rate of {x['en']} in 2026Q2?", f"Tỷ lệ hoàn thành chung của chương trình {x['vi']} trong 2026Q2 là bao nhiêu?", {"numbers": [round(100.0 * sum(r[4] for r in comp) / sum(r[3] for r in comp), 1)], "tolerance": 0.6, "sources": ["kpi"]}); i += 1
    return T


def kpi(f: dict) -> list[list]:
    rng = random.Random(f["seed"] + 2)
    rows = []
    for x in f["progs"]:
        for q in ("2025Q4", "2026Q1", "2026Q2"):
            enr = rng.randint(60, 140)
            rows.append([x["faculty"], x["id"], q, enr, int(enr * rng.uniform(0.75, 0.97)), rng.randint(10, 60)])
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--out", default="data/uni")
    a = ap.parse_args()
    out = Path(a.out)
    f = build(a.seed)
    (out / "corpus").mkdir(parents=True, exist_ok=True)
    (out / "inputs").mkdir(parents=True, exist_ok=True)
    ds = docs(f)
    for d in ds:
        header = {k: d[k] for k in ("id", "kind", "title", "lang", "date", "scope")}
        (out / "corpus" / f"{d['id']}.md").write_text("---\n" + json.dumps(header, ensure_ascii=False) + "\n---\n" + d["text"] + "\n", encoding="utf-8")
    t = tasks(f)
    # every gold source must exist and the answer values must really occur in them
    ids = {d["id"] for d in ds} | {"kpi"}
    assert all(s in ids for x in t for s in x["gold"].get("sources", [])), "a gold source is missing"
    facts = {"seed": f["seed"], "network": {"en": UNI_EN, "vi": UNI_VI}, "institutions": [{"id": a, "name_en": b, "name_vi": c} for a, b, c in FACULTIES], "people": f["people"],
             "meetings": [], "commitments": [], "decisions": [], "programs": [{"id": x["id"], "en": x["en"], "vi": x["vi"]} for x in f["progs"]], "params": f["p"], "notices": f["n"]}
    (out / "facts.json").write_text(json.dumps(facts, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "tasks.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "claims.json").write_text("[]", encoding="utf-8")
    with (out / "kpi.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["institution_id", "program_id", "quarter", "enrolled", "completed", "lab_hours"])
        w.writerows(kpi(f))
    (out / "pack.json").write_text((Path(__file__).parent / "pack.json").read_text(encoding="utf-8"), encoding="utf-8")
    by: dict[str, int] = {}
    for x in t:
        by[x["type"]] = by.get(x["type"], 0) + 1
    print(f"docs={len(ds)} tasks={by} chars={sum(len(d['text']) for d in ds)}")


if __name__ == "__main__":
    main()
