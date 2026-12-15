import argparse
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

LOGIN_URL = "https://fsweb.no/studentweb/login.jsf?inst=FSNTNU"
COURSES_URL = "https://fsweb.no/studentweb/aktiveemner.jsf"
FRONT_PAGE_SUFFIX = "/studentweb/index.jsf"
PROFILE_DIR = Path.home() / ".cache" / "studentweb-register" / "profile"
LOGIN_WAIT_SECONDS = 600

LINK_ACTIVE_COURSES = "Aktive emner"
LABEL_COURSE_CODE = "Emnekode:"
BUTTON_SEARCH = "Søk"
BUTTON_SELECT = "Velg"
TAB_REGISTERED = "undervisningsmeldt"
TAB_NOT_REGISTERED = "ikke undervisningsmeldt"
LABEL_SEMESTER = "Semester:"
LABEL_ACTIVITY = "Aktivitet:"
OPTION_PLACEHOLDER = "Velg fra lista"
LABEL_EXAM_FORM = "Tid og form:"
BUTTON_NEXT = "Neste"
BUTTON_NO_EXAM = "Ønsker ikke vurdering"
BUTTON_FINISH = "Fullfør"
LINK_CANCEL = "Avbryt"
LINK_CLOSE = "Lukk"
TEXT_RECEIPT = "Du er meldt til undervisning"
DEFAULT_SEMESTER = "Vår 2027"
DEFAULT_CAMPUS = "Gløshaugen"


class Stop(Exception):
    pass


class NotOffered(Exception):
    pass


def wait_for_login(page):
    page.goto(LOGIN_URL)
    print("Log in with Feide in the browser window. Waiting...")
    deadline = time.time() + LOGIN_WAIT_SECONDS
    while time.time() < deadline:
        if page.url.split("?")[0].endswith(FRONT_PAGE_SUFFIX):
            return
        try:
            if page.get_by_role("link", name=LINK_ACTIVE_COURSES).count():
                return
        except PlaywrightError:
            pass  # page navigated mid-check during the Feide redirects
        page.wait_for_timeout(1000)
    sys.exit("Timed out waiting for login.")


def settle(page):
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except PlaywrightTimeout:
        pass


def visible_text(page, limit=2000):
    return page.inner_text("body")[:limit]


def already_registered(page, code):
    own_code = re.compile(rf"\b{re.escape(code)}\b")
    for tab in page.get_by_role("tab").all():
        text = " ".join(tab.inner_text().split())
        lower = text.lower()
        if own_code.search(text) and TAB_REGISTERED in lower and TAB_NOT_REGISTERED not in lower:
            return True
    return False


def search(page, code):
    page.get_by_label(LABEL_COURSE_CODE).fill(code)
    page.get_by_role("button", name=BUTTON_SEARCH, exact=True).click()
    settle(page)
    rows = page.get_by_role("row").filter(
        has=page.get_by_role("gridcell", name=re.compile(rf"^{re.escape(code)}\b"))
    )
    if rows.count() == 0:
        return None
    return rows.first


def course_name(row, code):
    cell = row.get_by_role("gridcell", name=re.compile(rf"^{re.escape(code)}\b")).first
    return cell.inner_text().strip()


def pick_semester(page, semester, campus):
    select = page.get_by_label(LABEL_SEMESTER)
    options = [o.strip() for o in select.locator("option").all_inner_texts()]
    if not options:
        raise Stop("Semester is not a plain select, update pick_semester")
    matches = [o for o in options if semester.lower() in o.lower()]
    if not matches:
        return None
    if len(matches) > 1:
        matches = [o for o in matches if campus.lower() in o.lower()]
    if len(matches) != 1:
        raise Stop(f"cannot pick one semester option from {options}")
    select.select_option(label=matches[0])
    return matches[0]


def pick_activities(page):
    for select in page.get_by_label(LABEL_ACTIVITY).all():
        options = [o.strip() for o in select.locator("option").all_inner_texts()]
        real = [o for o in options if o and o != OPTION_PLACEHOLDER]
        if not real:
            raise Stop(f"no activity to pick from {options}")
        select.select_option(label=real[0])


def open_dialog(page, row, semester, campus):
    row.get_by_role("button", name=BUTTON_SELECT, exact=True).click()
    page.get_by_label(LABEL_SEMESTER).wait_for()
    option = pick_semester(page, semester, campus)
    if option is None:
        raise NotOffered(f"no {semester} option")
    return option


def register(page):
    # Step 1, Undervisning: semester is already picked, some courses also need an activity.
    pick_activities(page)
    page.get_by_role("button", name=BUTTON_NEXT, exact=True).click()

    # Step 2, Vurdering: always decline, never pick Tid og form.
    page.get_by_label(LABEL_EXAM_FORM).wait_for()
    page.get_by_role("button", name=BUTTON_NO_EXAM, exact=True).click()

    # Step 3, utdanningsplan: finish.
    finish = page.get_by_role("button", name=BUTTON_FINISH, exact=True)
    finish.wait_for()
    if any(e.is_visible() for e in page.get_by_label(LABEL_EXAM_FORM).all()):
        raise Stop("still on the Vurdering step, refusing to finish")
    finish.click()

    # Without a receipt the grid check in process() decides, since Fullfør may have gone through.
    try:
        page.get_by_text(TEXT_RECEIPT).wait_for(timeout=15000)
    except PlaywrightTimeout:
        return
    page.get_by_role("link", name=LINK_CLOSE, exact=True).click()
    settle(page)


def cancel_dialog(page):
    link = page.get_by_role("link", name=LINK_CANCEL, exact=True)
    if link.count() and link.first.is_visible():
        link.first.click()
    else:
        page.keyboard.press("Escape")


def process(page, code, args):
    page.goto(COURSES_URL)
    settle(page)
    if already_registered(page, code):
        return code, "", "already registered"

    row = search(page, code)
    if row is None:
        return code, "", "not offered"
    name = course_name(row, code)
    select = row.get_by_role("button", name=BUTTON_SELECT, exact=True)
    if select.count() == 0:
        return code, name, f"not offered: {' '.join(row.inner_text().split())[:200]}"
    if select.is_disabled():
        return code, name, "not available: Velg is disabled"

    # The grid status cell can be empty for a registrable course, so the
    # Semester options in the dialog decide. Opening it registers nothing.
    try:
        option = open_dialog(page, row, args.semester, args.campus)
        if not args.yes:
            cancel_dialog(page)
            return code, name, f"can register ({option})"
        register(page)
    except NotOffered as e:
        cancel_dialog(page)
        return code, name, f"not offered: {e}"
    except (Stop, PlaywrightTimeout) as e:
        print(f"--- {code}: stopped, visible page text follows ---")
        print(visible_text(page))
        print("--- end ---")
        cancel_dialog(page)
        return code, name, f"error: {e}"

    page.goto(COURSES_URL)
    settle(page)
    if already_registered(page, code):
        return code, name, "registered"
    print(f"--- {code}: not confirmed, visible page text follows ---")
    print(visible_text(page))
    print("--- end ---")
    return code, name, "error: no Undervisningsmeldt tab after confirm"


def read_codes(args):
    codes = list(args.codes)
    if args.file:
        for line in Path(args.file).read_text().splitlines():
            line = line.split("#")[0].strip()
            if line:
                codes.append(line)
    return list(dict.fromkeys(c.upper() for c in codes))


def main():
    parser = argparse.ArgumentParser(
        description="Register for NTNU course teaching (undervisningsmelding) in Studentweb. "
        "Never registers for exams. Dry run unless --yes is given."
    )
    parser.add_argument("codes", nargs="*", help="course codes, e.g. TTK4135")
    parser.add_argument("--file", help="text file with one course code per line")
    parser.add_argument("--yes", action="store_true", help="actually register (default is dry run)")
    parser.add_argument("--semester", default=DEFAULT_SEMESTER, help="semester option to pick (default: %(default)s)")
    parser.add_argument("--campus", default=DEFAULT_CAMPUS, help="campus to prefer when a semester has several (default: %(default)s)")
    parser.add_argument("--profile", default=str(PROFILE_DIR), help="browser profile directory")
    args = parser.parse_args()

    codes = read_codes(args)
    if not codes:
        parser.error("give course codes or --file")

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(args.profile, headless=False)
        page = context.pages[0] if context.pages else context.new_page()
        wait_for_login(page)
        print("Mode:", "REGISTER" if args.yes else "dry run")
        for code in codes:
            try:
                result = process(page, code, args)
            except Exception as e:
                result = (code, "", f"error: {e}")
            print(" | ".join(result))
        context.close()


if __name__ == "__main__":
    main()
