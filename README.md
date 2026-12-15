# studentweb-register

Registers an NTNU student for course teaching (undervisningsmelding) in [Studentweb](https://fsweb.no/studentweb) from a list of course codes. It only ever registers for teaching. On the Vurdering step it always clicks "Ønsker ikke vurdering", so it never registers you for an exam.

You log in yourself. The script opens a normal Chromium window on the Studentweb login page and waits until you have logged in with Feide. It never sees or stores your password. The browser profile is kept in `~/.cache/studentweb-register/profile`, so later runs may skip the login.

## Install

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

## Run

Dry run (the default). Searches each course, opens its registration dialog to see whether the semester is offered, then clicks Avbryt. Nothing is registered:

```sh
python register.py TTK4135 TDT4100
```

Register for teaching:

```sh
python register.py --yes TTK4135 TDT4100
```

Read course codes from a file, one per line, `#` starts a comment:

```sh
python register.py --file courses.txt --yes
```

`--semester` picks the semester option in the dialog (default `Vår 2027`). When a semester is offered on several campuses, `--campus` chooses one (default `Gløshaugen`). If a course asks for an activity ("Aktivitet:"), the first real option is picked.

Each course prints one line: code, name and status, one of `already registered`, `can register`, `registered`, `not offered`, `not available` (Velg is disabled, for example after the deadline) or `error` with a message. When a step does not look as expected, the script stops for that course, prints the visible page text and cancels the dialog. The labels it looks for are constants at the top of `register.py`, so they are easy to update if Studentweb changes.
