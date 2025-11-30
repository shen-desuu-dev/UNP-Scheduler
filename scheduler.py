#!/usr/bin/env python3
from datetime import datetime, timedelta
import calendar
import re
import os
import csv
import pdfplumber

_ampm_re = re.compile(r"\b(am|pm)\b", re.IGNORECASE)

def infer_ampm(hour: int):
    if 7 <= hour <= 11:
        return "am"
    if hour == 12:
        return "pm"
    if 1 <= hour <= 5:
        return "pm"
    if 6 <= hour <= 9:
        return "pm"
    return "am"

def normalize_time_range(time_str: str) -> str:
    parts = re.split(r"\s*-\s*", time_str)
    if len(parts) != 2:
        return time_str.strip()
    left, right = parts[0].strip(), parts[1].strip()
    left_amp = _ampm_re.search(left)
    right_amp = _ampm_re.search(right)
    if not left_amp and not right_amp:
        try:
            left_hour = int(left.split(":")[0])
        except Exception:
            left_hour = 8
        ampm = infer_ampm(left_hour)
        left_out = f"{left} {ampm}"
        right_out = f"{right} {ampm}"
        return f"{left_out} - {right_out}".replace("  ", " ").strip()
    if left_amp and not right_amp:
        am = left_amp.group(1)
        right_out = f"{right} {am}"
        return f"{left} - {right_out}".replace("  ", " ").strip()
    if right_amp and not left_amp:
        am = right_amp.group(1)
        left_out = f"{left} {am}"
        return f"{left_out} - {right}".replace("  ", " ").strip()
    return f"{left} - {right}".replace("  ", " ").strip()

def parse_time_component(t: str) -> datetime.time:
    t = t.strip()
    if not _ampm_re.search(t):
        try:
            h = int(t.split(":")[0])
        except:
            h = 8
        t = f"{t} {infer_ampm(h)}"
    for fmt in ("%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(t, fmt).time()
        except Exception:
            continue
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", t, re.IGNORECASE)
    if m:
        hr = int(m.group(1))
        mn = int(m.group(2) or 0)
        ap = m.group(3)
        if not ap:
            ap = infer_ampm(hr)
        ap = ap.lower()
        if ap == "pm" and hr != 12:
            hr += 12
        if ap == "am" and hr == 12:
            hr = 0
        return datetime.strptime(f"{hr:02d}:{mn:02d}", "%H:%M").time()
    raise ValueError(f"Cannot parse time component: '{t}'")

def parse_time_range_str(range_str: str):
    left, right = [p.strip() for p in range_str.split("-", 1)]
    left = re.sub(r"\s+", " ", left)
    right = re.sub(r"\s+", " ", right)
    start = parse_time_component(left)
    end = parse_time_component(right)
    return start, end

def extract_table_rows(pdf_path: str):
    rows = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                tables = page.extract_tables()
                if not tables:
                    text = page.extract_text()
                    if text:
                        for line in text.splitlines():
                            cols = [c.strip() for c in re.split(r"\s{2,}", line) if c.strip()]
                            if cols:
                                rows.append(cols)
                    continue
                for table in tables:
                    for row in table:
                        clean_row = [(cell.strip() if cell else "") for cell in row]
                        rows.append(clean_row)
    except Exception as e:
        print(f"Error reading PDF with pdfplumber: {e}")
    return rows

def parse_schedule_from_table_rows(table_rows):
    subjects = []
    student_name = ""
    period = ""
    prev_subject = None
    for row in table_rows:
        joined = " ".join(row)
        m1 = re.search(r"Student:\s*(.+?)\s*Period", joined, re.IGNORECASE)
        if m1:
            student_name = m1.group(1).strip()
        m2 = re.search(r"Period:\s*(.+?)(?:\s|$)", joined, re.IGNORECASE)
        if m2:
            period = m2.group(1).strip()
    header_index = -1
    for i, row in enumerate(table_rows):
        if not row:
            continue
        joined_first = row[0].lower()
        if "class" in joined_first or "subject code" in " ".join(row).lower():
            header_index = i
            break
    if header_index == -1:
        for i, row in enumerate(table_rows[:10]):
            if any("class" in (c.lower() if c else "") for c in row):
                header_index = i
                break
    if header_index == -1:
        header_index = 0
    slot_re = re.compile(
        r"(\d{1,2}(?::\d{2})?\s*(?:am|pm)?\s*-\s*\d{1,2}(?::\d{2})?\s*(?:am|pm)?)\s*(MWF|TTh|MW|WF|M|T|W|Th|F)\b",
        re.IGNORECASE,
    )
    for row in table_rows[header_index + 1:]:
        if not row or len(row) < 2:
            continue
        if len(row) >= 6:
            cls = row[0].strip()
            code = row[1].strip()
            desc = row[2].strip()
            units = row[3].strip()
            sched_raw = row[4].strip()
            room = row[5].strip()
        else:
            padded = row + [""] * (6 - len(row))
            cls, code, desc, units, sched_raw, room = [c.strip() for c in padded]
        sched_text = " ".join(sched_raw.split())
        if cls == "" and code == "" and desc == "" and units == "":
            if prev_subject is None:
                continue
            matches = list(slot_re.finditer(sched_text))
            for m in matches:
                raw_time = m.group(1)
                day_code = m.group(2)
                clean_time = normalize_time_range(raw_time)
                prev_subject["slots"].append({"time": clean_time, "days": day_code, "room": room})
            continue
        if not re.match(r"^[A-Za-z0-9]", cls):
            continue
        matches = list(slot_re.finditer(sched_text))
        slots = []
        if matches:
            for m in matches:
                raw_time = m.group(1)
                day_code = m.group(2)
                clean_time = normalize_time_range(raw_time)
                slots.append({"time": clean_time, "days": day_code, "room": room})
        else:
            alt_re = re.compile(r"(\d{1,2}(?::\d{2})?\s*-\s*\d{1,2}(?::\d{2})?\s*(?:am|pm)?)", re.IGNORECASE)
            day_re = re.compile(r"\b(MWF|TTh|MW|WF|M|T|W|Th|F)\b", re.IGNORECASE)
            time_m = alt_re.search(sched_text)
            day_m = day_re.search(sched_text)
            if time_m and day_m:
                raw_time = time_m.group(1)
                day_code = day_m.group(1)
                clean_time = normalize_time_range(raw_time)
                slots.append({"time": clean_time, "days": day_code, "room": room})
            else:
                if sched_text:
                    print(f"[DEBUG] No schedule detected for: {code or cls}: '{sched_text}'")
        subject = {
            "code": code if code else cls,
            "name": desc,
            "units": units,
            "slots": slots,
        }
        subjects.append(subject)
        prev_subject = subject
    return subjects, student_name, period

def parse_days(day_code: str):
    if not day_code:
        return []
    code = day_code.strip()
    mapping = {
        "M": [0],
        "T": [1],
        "W": [2],
        "Th": [3],
        "F": [4],
        "MW": [0, 2],
        "WF": [2, 4],
        "MWF": [0, 2, 4],
        "TTh": [1, 3],
    }
    code_norm = code.replace(" ", "").replace(".", "")
    if code_norm in mapping:
        return mapping[code_norm]
    days = []
    if "M" in code_norm:
        days.append(0)
    if "TH" in code_norm.upper():
        if 3 not in days:
            days.append(3)
    if "T" in code_norm and "TH" not in code_norm.upper():
        if 1 not in days:
            days.append(1)
    if "W" in code_norm:
        if 2 not in days:
            days.append(2)
    if "F" in code_norm:
        if 4 not in days:
            days.append(4)
    return sorted(list(dict.fromkeys(days)))

def generate_schedule(subjects, start_date, end_date):
    schedule = []
    d = start_date
    while d <= end_date:
        dow = d.weekday()
        for s in subjects:
            for sl in s.get("slots", []):
                if dow in parse_days(sl["days"]):
                    schedule.append({
                        "date": d.strftime("%Y-%m-%d"),
                        "day": calendar.day_name[dow],
                        "time": sl["time"],
                        "code": s.get("code", ""),
                        "name": s.get("name", ""),
                        "room": sl.get("room", ""),
                    })
        d += timedelta(days=1)
    def time_to_sort_key(range_str):
        try:
            norm = normalize_time_range(range_str)
            start, _ = norm.split("-", 1)
            start_t = parse_time_component(start.strip())
            return start_t
        except Exception:
            return range_str
    schedule.sort(key=lambda x: (x["date"], time_to_sort_key(x["time"])))
    return schedule

def print_schedule(schedule):
    if not schedule:
        print("No scheduled classes found for the week.")
        return
    printed_days = set()
    for entry in schedule:
        day = entry["day"]
        if day not in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday"):
            continue
        if day not in printed_days:
            print("\n" + "=" * 40)
            print(day.upper())
            print("=" * 40)
            printed_days.add(day)
        print(f"{entry['time']:20} | {entry['code']:10} | {entry['name'][:40]:40} | {entry['room']}")

def detect_conflicts(schedule):
    by_date = {}
    for e in schedule:
        by_date.setdefault(e["date"], []).append(e)
    found = False
    for date, entries in by_date.items():
        for i in range(len(entries)):
            for j in range(i + 1, len(entries)):
                e1, e2 = entries[i], entries[j]
                try:
                    s1, e1t = [t for t in e1["time"].split(" - ")]
                    s2, e2t = [t for t in e2["time"].split(" - ")]
                    start1, end1 = parse_time_component(s1.strip()), parse_time_component(e1t.strip())
                    start2, end2 = parse_time_component(s2.strip()), parse_time_component(e2t.strip())
                    if start1 < end2 and start2 < end1:
                        print(
                            f"⚠ CONFLICT on {date} ({e1['day']}): "
                            f"{e1['code']} ({e1['time']}) overlaps {e2['code']} ({e2['time']})"
                        )
                        found = True
                except Exception:
                    continue
    if not found:
        print("No conflicts detected.")

def get_week_range():
    today = datetime.today()
    start = today - timedelta(days=today.weekday())
    end = start + timedelta(days=6)
    start = datetime(start.year, start.month, start.day)
    end = datetime(end.year, end.month, end.day)
    return start, end

def export_to_csv(schedule):
    outdir = "Excel"
    os.makedirs(outdir, exist_ok=True)
    n = 1
    while os.path.exists(os.path.join(outdir, f"schedule_{n}.csv")):
        n += 1
    filename = os.path.join(outdir, f"schedule_{n}.csv")
    with open(filename, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Date", "Day", "Time", "Code", "Name", "Room"])
        for e in schedule:
            w.writerow([e["date"], e["day"], e["time"], e["code"], e["name"], e["room"]])
    print(f"Saved CSV file: {filename}")

def export_recurring_ics(subjects):
    outdir = "Google Calendar"
    os.makedirs(outdir, exist_ok=True)
    n = 1
    while os.path.exists(os.path.join(outdir, f"schedule_recurring_{n}.ics")):
        n += 1
    filename = os.path.join(outdir, f"schedule_recurring_{n}.ics")
    ics_days_map = {
        "M": ["MO"], "T": ["TU"], "W": ["WE"], "Th": ["TH"], "F": ["FR"],
        "MW": ["MO", "WE"], "WF": ["WE", "FR"],
        "MWF": ["MO", "WE", "FR"], "TTh": ["TU", "TH"],
    }
    def convert_time_hhmm(t_str):
        dt = parse_time_component(t_str)
        return dt.strftime("%H%M%S")
    def parse_range(range_str):
        norm = normalize_time_range(range_str)
        left, right = [p.strip() for p in norm.split("-", 1)]
        return convert_time_hhmm(left), convert_time_hhmm(right)
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Schedule Generator//EN"
    ]
    base_monday = get_week_range()[0]
    base_date = base_monday.strftime("%Y%m%d")
    for s in subjects:
        for slot in s.get("slots", []):
            days = slot.get("days")
            bydays = ics_days_map.get(days)
            if not bydays:
                continue
            try:
                st, en = parse_range(slot["time"])
            except Exception:
                print(f"[DEBUG] Could not parse time for ICS: {slot['time']}")
                continue
            uid = f"{s.get('code','')}_{slot.get('days')}_{st}"
            rrule = f"FREQ=WEEKLY;BYDAY={','.join(bydays)}"
            lines.extend([
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{base_date}T000000Z",
                f"DTSTART:{base_date}T{st}",
                f"DTEND:{base_date}T{en}",
                f"RRULE:{rrule}",
                f"SUMMARY:{s.get('code','')} - {s.get('name','')}",
                f"LOCATION:{slot.get('room','')}",
                "END:VEVENT"
            ])
    lines.append("END:VCALENDAR")
    with open(filename, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Saved recurring ICS file: {filename}")

def main():
    print("Schedule Generator — OLD / TABLE-BASED PDF STYLE")
    print("=" * 70)
    pdf_path = input("PDF path: ").strip().strip('"').strip("'")
    pdf_path = os.path.expanduser(pdf_path)
    if not os.path.exists(pdf_path):
        print("PDF not found:", pdf_path)
        return
    print("\nReading PDF...")
    rows = extract_table_rows(pdf_path)
    subjects, student_name, period = parse_schedule_from_table_rows(rows)
    print(f"\nStudent: {student_name}")
    print(f"Period:  {period}\n")
    print(f"Found {len(subjects)} subjects:")
    for s in subjects:
        slotdesc = "; ".join([f"{sl['time']} {sl['days']} @ {sl.get('room','')}" for sl in s.get("slots", [])])
        print(f"{s.get('code',''):<10} {slotdesc}")
    start, end = get_week_range()
    schedule = generate_schedule(subjects, start, end)
    print("\nGenerated schedule for the week (Mon-Fri):")
    print_schedule(schedule)
    detect_conflicts(schedule)
    export_to_csv(schedule)
    export_recurring_ics(subjects)

if __name__ == "__main__":
    main()
