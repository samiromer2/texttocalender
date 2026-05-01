#!/usr/bin/env python3
"""
Convert appointment text into Apple Calendar import files.

Usage:
  python appointment_to_calendar.py --input-file appointment.txt
  python appointment_to_calendar.py --input-file appointment.txt --output-prefix my_event
"""

from __future__ import annotations

import argparse
import csv
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


@dataclass
class AppointmentEvent:
    subject: str
    start_dt: datetime
    end_dt: datetime
    location: str
    notes: str
    contact_name: str
    contact_email: str


def normalize_text(raw_text: str) -> str:
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def parse_subject(text: str) -> str:
    pattern = re.compile(r"confirm your appointment with\s+(.+?)\s+on\s+\d{1,2}-[A-Za-z]{3}-\d{4}", re.IGNORECASE)
    match = pattern.search(text)
    if match:
        return f"Appointment with {match.group(1).strip()}"
    topic_match = re.search(r"\bTopic:\s*(.+)", text, re.IGNORECASE)
    if topic_match:
        return f"Workshop: {topic_match.group(1).strip()}"
    return "Appointment"


def _to_local_datetime(naive_dt: datetime) -> datetime:
    # Interpret parsed text as local time.
    return naive_dt.astimezone()


def _parse_time_component(time_text: str) -> datetime:
    clean = time_text.strip().upper().replace(" ", "")
    return datetime.strptime(clean, "%I:%M%p")


def parse_datetime_range(text: str, default_duration_minutes: int) -> tuple[datetime, datetime]:
    pattern = re.compile(
        r"\bon\s+(\d{1,2}-[A-Za-z]{3}-\d{4})\s+at\s+(\d{1,2}:\d{2}\s*[APMapm]{2})",
        re.IGNORECASE,
    )
    match = pattern.search(text)
    if match:
        dt_string = f"{match.group(1)} {match.group(2).upper().replace(' ', '')}"
        start_naive = datetime.strptime(dt_string, "%d-%b-%Y %I:%M%p")
        start_dt = _to_local_datetime(start_naive)
        return start_dt, start_dt + timedelta(minutes=default_duration_minutes)

    # Support formats like:
    # Date: Tuesday, May 5th, 2026
    # Time: 1:00 pm to 2:30 pm
    date_match = re.search(r"\bDate:\s*(.+)", text, re.IGNORECASE)
    time_match = re.search(r"\bTime:\s*(\d{1,2}:\d{2}\s*[APMapm]{2})(?:\s*to\s*(\d{1,2}:\d{2}\s*[APMapm]{2}))?", text, re.IGNORECASE)
    if date_match and time_match:
        date_text = date_match.group(1).strip()
        # Remove weekday prefix and ordinal suffixes (5th -> 5).
        date_text = re.sub(r"^[A-Za-z]+,\s*", "", date_text)
        date_text = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", date_text, flags=re.IGNORECASE)
        date_obj = datetime.strptime(date_text, "%B %d, %Y")

        start_time = _parse_time_component(time_match.group(1))
        start_naive = datetime(
            year=date_obj.year,
            month=date_obj.month,
            day=date_obj.day,
            hour=start_time.hour,
            minute=start_time.minute,
        )
        start_dt = _to_local_datetime(start_naive)

        end_time_text = time_match.group(2)
        if end_time_text:
            end_time = _parse_time_component(end_time_text)
            end_naive = datetime(
                year=date_obj.year,
                month=date_obj.month,
                day=date_obj.day,
                hour=end_time.hour,
                minute=end_time.minute,
            )
            end_dt = _to_local_datetime(end_naive)
            if end_dt <= start_dt:
                end_dt = start_dt + timedelta(minutes=default_duration_minutes)
        else:
            end_dt = start_dt + timedelta(minutes=default_duration_minutes)

        return start_dt, end_dt

    raise ValueError("Could not parse appointment date/time from text.")


def parse_location(text: str) -> str:
    in_person = re.search(r"This appointment will be\s+In Person,\s*(.+?)(?:\.|\n)", text, re.IGNORECASE)
    if in_person:
        return in_person.group(1).strip()

    virtual = re.search(r"This appointment will be\s+Virtual(?:,\s*(.+?))?(?:\.|\n)", text, re.IGNORECASE)
    if virtual:
        return (virtual.group(1) or "Virtual appointment").strip()

    method_match = re.search(r"\bMethod:\s*(.+)", text, re.IGNORECASE)
    if method_match and method_match.group(1).strip().lower().startswith("virtual"):
        return "Virtual"

    url_match = re.search(r"https?://\S+", text, re.IGNORECASE)
    if url_match:
        return url_match.group(0).strip()

    return ""


def parse_contact(text: str) -> tuple[str, str]:
    email_match = re.search(r"\bemail:\s*([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", text, re.IGNORECASE)
    name_match = re.search(r"\n\s*([A-Za-z][A-Za-z .'-]+?),\s*email:", text, re.IGNORECASE)

    email = email_match.group(1).strip() if email_match else ""
    name = name_match.group(1).strip() if name_match else ""
    return name, email


def parse_notes(text: str) -> str:
    lines = [line.strip() for line in text.split("\n") if line.strip()]
    return "\n".join(lines)


def parse_appointment_text(raw_text: str, default_duration_minutes: int = 60) -> tuple[AppointmentEvent, list[str]]:
    text = normalize_text(raw_text)
    warnings: list[str] = []

    subject = parse_subject(text)
    start_dt, end_dt = parse_datetime_range(text, default_duration_minutes)
    location = parse_location(text)
    contact_name, contact_email = parse_contact(text)
    notes = parse_notes(text)

    if subject == "Appointment":
        warnings.append("Subject was not fully parsed; using default subject.")
    if not location:
        warnings.append("Location was not found; leaving blank.")
    if not contact_email:
        warnings.append("Contact email was not found; leaving blank.")
    if not contact_name:
        warnings.append("Contact name was not found; leaving blank.")

    event = AppointmentEvent(
        subject=subject,
        start_dt=start_dt,
        end_dt=end_dt,
        location=location,
        notes=notes,
        contact_name=contact_name,
        contact_email=contact_email,
    )
    return event, warnings


def _escape_ics(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


def write_ics(event: AppointmentEvent, output_path: Path) -> None:
    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    uid = f"{uuid.uuid4()}@texttocalender.local"

    # Store event times in UTC to keep imports reliable across calendar clients.
    start_utc = event.start_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    end_utc = event.end_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    description = event.notes
    if event.contact_name or event.contact_email:
        description += "\n\nContact: "
        parts = [p for p in [event.contact_name, event.contact_email] if p]
        description += " | ".join(parts)

    ics_content = "\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//texttocalender//Appointment Export//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now_utc}",
            f"DTSTART:{start_utc}",
            f"DTEND:{end_utc}",
            f"SUMMARY:{_escape_ics(event.subject)}",
            f"LOCATION:{_escape_ics(event.location)}",
            f"DESCRIPTION:{_escape_ics(description)}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    output_path.write_text(ics_content, encoding="utf-8")


def write_csv(event: AppointmentEvent, output_path: Path) -> None:
    with output_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(
            csv_file,
            fieldnames=[
                "subject",
                "start_date",
                "start_time",
                "end_date",
                "end_time",
                "timezone",
                "location",
                "notes",
                "contact_name",
                "contact_email",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "subject": event.subject,
                "start_date": event.start_dt.strftime("%Y-%m-%d"),
                "start_time": event.start_dt.strftime("%I:%M %p"),
                "end_date": event.end_dt.strftime("%Y-%m-%d"),
                "end_time": event.end_dt.strftime("%I:%M %p"),
                "timezone": event.start_dt.tzname() or "LOCAL",
                "location": event.location,
                "notes": event.notes,
                "contact_name": event.contact_name,
                "contact_email": event.contact_email,
            }
        )


def determine_output_prefix(input_file: Path, explicit_prefix: str | None) -> str:
    if explicit_prefix:
        return explicit_prefix
    return input_file.stem


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Convert appointment text to .ics and .csv files.")
    parser.add_argument("--input-file", required=True, help="Path to a text file containing appointment message.")
    parser.add_argument("--output-prefix", default=None, help="Output file prefix (without extension).")
    parser.add_argument(
        "--duration-minutes",
        type=int,
        default=60,
        help="Event duration in minutes if no end time is provided (default: 60).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_file = Path(args.input_file)
    if not input_file.exists():
        raise FileNotFoundError(f"Input file not found: {input_file}")

    raw_text = input_file.read_text(encoding="utf-8")
    event, warnings = parse_appointment_text(raw_text, default_duration_minutes=args.duration_minutes)

    prefix = determine_output_prefix(input_file, args.output_prefix)
    output_dir = input_file.parent
    ics_path = output_dir / f"{prefix}.ics"
    csv_path = output_dir / f"{prefix}.csv"

    write_ics(event, ics_path)
    write_csv(event, csv_path)

    print(f"Wrote: {ics_path}")
    print(f"Wrote: {csv_path}")
    if warnings:
        print("\nWarnings:")
        for warning in warnings:
            print(f"- {warning}")


if __name__ == "__main__":
    main()
