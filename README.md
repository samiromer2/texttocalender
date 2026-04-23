# texttocalender

Convert appointment text into calendar import files for Apple Calendar.

## Usage

1. Put the appointment message in a text file.
2. Run:

```bash
python3 appointment_to_calendar.py --input-file sample_appointment.txt
```

Optional output prefix:

```bash
python3 appointment_to_calendar.py --input-file sample_appointment.txt --output-prefix my_event
```

The script generates:
- `*.ics` (Apple Calendar import file)
- `*.csv` (structured event data)
