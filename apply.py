"""Apply to postings in tracker.csv.

  python apply.py                      # every 'new' row, asks y/s/q before each
  python apply.py --yes                # no per-job prompt
  python apply.py --auto-submit        # clicks Submit on the review page too
  python apply.py https://...job-url   # one specific posting (or several URLs)
  python apply.py --profile maria ...  # whose files to use (see paths.py)
"""
import argparse
import signal, sys, time


class _Tee:
    """Everything printed also goes to run.log, so a stuck run can be diagnosed.
    Until start_log() it goes to memory: a run refused by the lock must not wipe the running one's log."""
    def __init__(self, s, f): self.s, self.f = s, f
    def write(self, x):
        self.s.write(x); self.f.write(x); self.f.flush()
    def flush(self): self.s.flush()
    def __getattr__(self, n): return getattr(self.s, n)


import io
import paths
paths.require_profiles()
sys.stdout = _Tee(sys.stdout, io.StringIO())


def start_log():
    """Call after paths.ACTIVE.lock(): open run.log fresh and copy in what was printed so far."""
    early = sys.stdout.f.getvalue()
    log = open(paths.ACTIVE.run_log, "w", encoding="utf-8")
    log.write(early)
    log.flush()
    sys.stdout.f = log
import re

import yaml

paths.ACTIVE.load_secrets()
print(f"Profile: {paths.ACTIVE.label()}")
from playwright.sync_api import sync_playwright

from datetime import date

import answers
import approval
import assessments
import ats
import job_end
import live_thumb
import manual_submit
import filled
import progress
import program_guard
import dedupe
import history
import protect
import firm_limits
import pacing
import resume_pick
import stdin_peek
import csvstore
from csvstore import TrackerError
from tracker import load_rows, save_rows
import generic
from generic import apply_generic, handle_cookie_banner
from workday import apply_workday, ask_human


def note_block_on_disk(load, save, job, why, keep_memory=True):
    """Add the refusal reason to the notes of the row with this url, once. Reloads the tracker and changes
    only that row's note (never a status, never the in-memory snapshot), so edits made meanwhile survive."""
    note = protect.block_note(why)  # neutral words: the note must not trip the check itself
    disk = load()
    changed = False
    for r in disk:
        if r["url"] == job["url"] and note not in (r.get("notes") or ""):
            r["notes"] = ((r.get("notes") or "") + " | " + note).strip(" |")
            changed = True
    if changed:
        save(disk)
    if keep_memory and note not in (job.get("notes") or ""):
        job["notes"] = ((job.get("notes") or "") + " | " + note).strip(" |")


def note_block_safely(load, save, job, why, keep_memory=True):
    """note_block_on_disk that never raises: a failed note write only prints a warning, the job is still skipped."""
    try:
        note_block_on_disk(load, save, job, why, keep_memory)
    except Exception as e:
        print(f"  (could not write the history note: {e})")


def landing_refusal(job, url, disk_rows, sent_urls, memory_rows=None):
    """Why the application page this job led to (url) is rejected / already sent, else None. Judged as a copy of
    the job with the resolved url against the tracker as it is now (and the run's rows when given)."""
    probe = dict(job, url=url)
    why = protect.history_block(probe, disk_rows, sent_urls)
    if not why and memory_rows is not None:
        why = protect.history_block(probe, memory_rows, sent_urls)
    return why


def is_linkedin(u):
    """True only when the site itself is LinkedIn (company links often carry utm_source=linkedin.com)."""
    from urllib.parse import urlparse
    host = urlparse(u).netloc.lower()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


STATUSES = csvstore.STATUSES  # the one list lives in csvstore.py
# "submitted?" = she pressed Submit herself on the review page, "check" = Submit clicked but no confirmation
# seen. Both are possibly sent: no run picks them up again (batch takes new, --retry takes retry_later).
MAPPED_RESULTS = {"stuck": "error:stuck after 15 steps"}


def set_result(job, result):
    """Flows return 'status' or 'status:note'. Anything that isn't a tracker status becomes error."""
    result = MAPPED_RESULTS.get(str(result), result)
    status, _, note = str(result).partition(":")
    if status not in STATUSES:
        status, note = "error", note or f"flow ended as '{result}'"
    job["status"] = status
    if note:
        job["notes"] = (job["notes"] + " | " + note).strip(" |")
    try:  # M0: listeners (essay log, fill counts) look at the finished job; they can never change it
        job_end.after(paths.ACTIVE.dir, job)
    except Exception:
        pass


def record_submitted_by_hand(job, e):
    """The person submitted during a pause (manual_submit.py). An assessment the page mentions is kept as a note."""
    print("  you submitted this one yourself" + (" (button)" if e.how == "button" else ""))
    set_result(job, assessments.submitted_note(e.text))
    note = f"submitted by hand during pause {date.today().isoformat()}"
    job["notes"] = (job["notes"] + " | " + note).strip(" |")


def same_posting(rows, job):
    """Another row for the same firm + title (multi-location postings) that already got to review or further."""
    key = (job["firm"].strip().lower(), job["title"].strip().lower())
    if not all(key):
        return None
    return next((r for r in rows if r is not job and r["status"] in ("reviewed", "submitted")
                 and (r["firm"].strip().lower(), r["title"].strip().lower()) == key), None)


def dedupe_on(gated):
    """search: dedupe: true in this person's firms.yaml. If it can't be read, on only when approval is on."""
    try:
        cfg = yaml.safe_load(paths.ACTIVE.firms.read_text(encoding="utf-8")) if paths.ACTIVE.firms.exists() else {}
        return bool(((cfg or {}).get("search") or {}).get("dedupe"))
    except (OSError, yaml.YAMLError, AttributeError):
        return gated


def is_workday(u):
    return "myworkdayjobs.com" in u or "myworkdaysite.com" in u


def follow_apply(ctx, page):
    """Career sites like careers.truist.com sit in front of the real form. Click Apply until we hit Workday."""
    for _ in range(2):
        for pg in ctx.pages:
            if is_workday(pg.url):
                return pg, pg.url
        handle_cookie_banner(page, wait_s=6)  # banner can pop up a few seconds after the page
        # if Apply is a plain link, just go to it (a cookie banner or overlay can't block that)
        href = page.evaluate(r"""() => {
          const a = [...document.querySelectorAll('a[href]')].find(e => e.getClientRects().length
                     && /^\s*apply( now| for this job)?\s*$/i.test(e.innerText || '') && /^https?:/.test(e.href));
          return a ? a.href : null; }""")
        if href:
            print("  opening apply link:", href[:90])
            page.goto(href, wait_until="domcontentloaded")
            page.wait_for_timeout(4000)
            continue
        btn = page.get_by_role("link", name=re.compile(r"^\s*apply", re.I)).or_(
            page.get_by_role("button", name=re.compile(r"^\s*apply", re.I))).first
        try:
            btn.click(timeout=5000, force=True)
        except Exception:
            break
        page.wait_for_timeout(6000)
        page = ctx.pages[-1]
    for pg in ctx.pages:
        if is_workday(pg.url):
            return pg, pg.url
    return page, page.url


SHARE_JS = r"""(share) => {
  const vis = e => e && e.getClientRects().length > 0;
  const title = [...document.querySelectorAll('h1,h2,h3,h4,span,div,p')]
    .find(e => e.children.length === 0 && /share your profile/i.test(e.textContent) && vis(e));
  if (!title) return null;
  const isCont = b => /^\s*continue/i.test(b.textContent || '');
  let box = title;
  for (let i = 0; i < 12 && box; i++) {
    box = box.parentElement;
    if (box && [...box.querySelectorAll('a,button')].some(isCont)) break;
  }
  if (!box) return null;
  const sw = box.querySelector('[role=switch], input[type=checkbox]');
  let toggled = false;
  if (sw) {
    const on = sw.getAttribute('aria-checked') === 'true' || sw.checked === true;
    if (on !== share) { sw.click(); toggled = true; }
  }
  const c = [...box.querySelectorAll('a,button')].find(isCont);
  return {href: c.getAttribute('href') || null, toggled};
}"""


def handle_share_dialog(page, share):
    """LinkedIn's 'Share your profile?' popup: set the toggle per profile.yaml, then go where Continue points."""
    try:
        info = page.evaluate(SHARE_JS, share)
        if not info:
            return False
        page.wait_for_timeout(800)
        href = info.get("href")
        if href:
            if href.startswith("/"):
                href = "https://www.linkedin.com" + href
            page.goto(href, wait_until="domcontentloaded")
        else:
            page.get_by_text(re.compile(r"^\s*continue\s*$", re.I)).filter(visible=True).first.click(force=True, timeout=5000)
        page.wait_for_timeout(5000)
        print(f"  LinkedIn share-profile popup: {'On' if share else 'Off'} -> Continue")
        return True
    except Exception as e:
        print("  couldn't handle LinkedIn popup:", str(e)[:150])
        return False


LAST_JOB_TEXT = [""]


def resolve_linkedin(ctx, page, url, share=True):
    """Opens the LinkedIn posting, clicks Apply, returns the employer's application page."""
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    try:
        LAST_JOB_TEXT[0] = page.inner_text("body")  # job description, used for questions like available hours
    except Exception:
        LAST_JOB_TEXT[0] = ""
    if re.search(r"no longer accepting applications", LAST_JOB_TEXT[0][:3000], re.I):
        print("  LinkedIn says this posting is closed")
        return None, "closed"
    btn = page.get_by_role("button", name=re.compile(r"^\s*apply", re.I)).or_(
        page.get_by_role("link", name=re.compile(r"^\s*apply", re.I))).first
    before = len(ctx.pages)
    try:
        btn.click(timeout=5000)
        page.wait_for_timeout(3000)
        handle_share_dialog(page, share)
        page.wait_for_timeout(2000)
    except Exception:
        pass
    def real_url(pg):
        try:
            return pg.evaluate("location.href")  # live address, not Playwright's cached one
        except Exception:
            return pg.url

    def company_tab():
        for pg in reversed(ctx.pages):
            u = real_url(pg)
            if u.startswith("http") and not is_linkedin(u):
                return pg
        return None

    # Keep watching the tabs (no Enter needed). Type s + Enter to skip.
    target, told = None, False
    for i in range(400):  # about 10 minutes
        target = company_tab()
        if target is not None:
            break
        if i % 4 == 0:
            print(f"  [{time.strftime('%H:%M:%S')}] tabs:", [real_url(p)[:60] for p in ctx.pages])
        if i == 8 and not told:
            told = True
            print("\n>>> Waiting for the company's site. In Chrome: sign in to LinkedIn if it asks and click Apply.\n"
                  "    It continues by itself once the company's page opens (type s + Enter to skip).")
            print("    tabs I see:", [real_url(p)[:70] for p in ctx.pages])
        try:
            handle_share_dialog(page, share)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        if i % 3 == 0:
            live_thumb.snap(page, paths.ACTIVE.dir)  # R24: throttled to once per 3 s
        if stdin_peek.skip_typed():
            return None, None
    if target is None:
        return None, None
    print("  company site:", real_url(target)[:90])
    for extra in ctx.pages:
        if extra is not target and extra is not page:
            extra.close()
    return target, real_url(target)


def refuse_linkedin(job, why):
    """Pacing said no: status stays as it was, the reason goes into notes once."""
    if why not in job.get("notes", ""):
        job["notes"] = (job.get("notes", "") + " | " + why).strip(" |")


QUEUE_MAX = 10


def uses_home_tab(job):
    """R20: rows that never join the review queue run in the home tab, the old way (Workday, Easy Apply)."""
    return is_workday(job["url"]) or "Easy Apply" in job.get("notes", "")


class ReviewQueue:
    """R20: jobs filled up to their review page, waiting for the review pass. Always true, even while empty,
    so `queue=bool(queued)` means "queue mode is on"."""

    def __init__(self, size):
        self.size, self.pending, self.n = size, [], 0

    def __bool__(self):
        return True

    def full(self):
        return len(self.pending) >= self.size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url", nargs="*")
    ap.add_argument("--auto-submit", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--limit", type=int, default=25)
    ap.add_argument("--retry", action="store_true", help="work through rows marked retry_later instead of new")
    ap.add_argument("--profile", help="which person in profiles/ (read by paths.py)")
    ap.add_argument("--queue", type=int, default=None, metavar="N",
                    help="fill up to N applications to their review page first, then review them one by one (1 to 10)")
    a = ap.parse_args()
    if a.queue is not None:
        if not 1 <= a.queue <= QUEUE_MAX:
            raise SystemExit(f"--queue takes a number from 1 to {QUEUE_MAX}.")
        if a.auto_submit:
            raise SystemExit("--queue can't be used with --auto-submit: a queue only collects review pages.")
        if a.url:
            raise SystemExit("--queue works for batch and --retry runs, not for links passed by hand.")
        if not a.yes:
            raise SystemExit("--queue needs --yes.")

    bad = [u for u in a.url if not re.match(r"https?://", u)]
    if bad:
        raise SystemExit(f"Not a job link: {', '.join(bad)}\n"
                         "Pass full links that start with https://. (Leave out notes like '# retries ...'.)")
    programs = program_guard.links()  # T51: Programs are applied to by hand; stops here if they can't be read
    if a.url:
        for u in [u for u in a.url if program_guard.is_program(u, programs)]:
            print(f"Not applying ({program_guard.REFUSAL}): {u}")
        a.url = [u for u in a.url if not program_guard.is_program(u, programs)]
        if not a.url:
            raise SystemExit(1)
    paths.ACTIVE.lock()
    start_log()
    profile = paths.ACTIVE.load_profile()
    live_thumb.configure(profile.get("live_thumbnail", True))  # R24
    live_thumb.clear(paths.ACTIVE.dir)
    if a.queue:
        filled.clear_tabs(paths.ACTIVE.dir)  # R20
    try:
        gated = approval.required(profile)
        answers.enabled(profile)
        answers.guard_settings(profile)
        filled.outline_setting(profile)
        firm_limits.limits(profile)
        resume_pick.settings(profile)
        pacer = pacing.Pacer(pacing.settings(profile), paths.ACTIVE.dir / "pacing.json")
    except ValueError as e:
        raise SystemExit(str(e))
    if gated and a.auto_submit:
        raise SystemExit("require_approval is on for this profile, so --auto-submit is not allowed.")
    rows = load_rows()
    mode = "url" if a.url else "retry" if a.retry else "batch"
    sent_urls = history.sent_urls(paths.ACTIVE.dir)  # read only; any error = none
    if gated:  # --yes only skips the y/s/q question; it never counts as approval
        jobs, refused = approval.select(rows, mode, a.url or None, sent_urls)
        for u, why in refused:
            print(f"Not applying ({why}): {u}")
        if not a.url:
            jobs = jobs[: a.limit]
    elif a.url:
        jobs = []
        for u in a.url:
            job = next((r for r in rows if r["url"] == u), None)
            if not job:
                job = {"firm": "", "title": "", "location": "", "posted": "", "url": u,
                       "status": "new", "notes": "", "found": ""}
                rows.append(job)
            jobs.append(job)
            if "ats" not in job and ats.tracked(rows):
                job["ats"] = ats.for_row(job)
    else:
        want = "retry_later" if a.retry else "new"
        jobs = [r for r in rows if r["status"] == want]  # cut to --limit after the history check below
    if not gated:  # rejected / already sent, in every mode (gated profiles got this from approval.select)
        kept = []
        for j in jobs:
            why = protect.history_block(j, rows, sent_urls) or protect.twin_refusal(j, rows, sent_urls)
            if not why:
                kept.append(j)
                continue
            print(f"Not applying ({why}): {j['url']}")
            note_block_safely(load_rows, save_rows, j, why)
        jobs = kept
        if not a.url:
            jobs = jobs[: a.limit]
    if programs:
        for j in [j for j in jobs if program_guard.is_program(j["url"], programs)]:
            print(f"Not applying ({program_guard.REFUSAL}): {j['url']}")
        jobs = [j for j in jobs if not program_guard.is_program(j["url"], programs)]
    if not jobs:
        print("Nothing approved to apply to. Approve jobs in the web app (python web.py)." if gated
              else "Nothing to apply to. Run find_jobs.py first.")
        return

    dedupe_mode = dedupe_on(gated)

    def save(job, also=()):
        if not gated:
            save_rows(rows)
            return
        disk = load_rows()  # write only this job's result, so other edits made during the run survive
        target = next((r for r in disk if r["url"] == job["url"]), None)
        if target is not None:
            for k in ("status", "notes", *(("ats",) if "ats" in job else ()), *also):
                target[k] = job.get(k, "")
            save_rows(disk)

    def fresh_block(job):
        """Why the history says no, judged on the tracker file as it is now (and, when not gated, on the
        in-memory rows too). None = clear."""
        sent = history.sent_urls(paths.ACTIVE.dir)
        disk = load_rows()
        mine = next((r for r in disk if r["url"] == job["url"]), job)
        why = protect.history_block(mine, disk, sent)
        if not why and not gated:
            why = protect.history_block(job, rows, sent)
        if not why:  # an unresolved rejected twin: note only, dedupe's status change never runs for it
            why = protect.twin_refusal(mine, disk, sent) or (None if gated else protect.twin_refusal(job, rows, sent))
        return why

    def note_blocked(job, why):
        """Add the reason to the notes once. Only the note: no status is ever copied or changed."""
        note_block_safely(load_rows, save_rows, job, why, keep_memory=not gated)

    def landing_stop(job, url):
        """History first (status untouched), Programs only when the history is clear."""
        return landing_block(job, url) or program_landing(job, url)

    def landing_block(job, url):
        """The job's link led to an application page whose job is rejected / already sent: don't fill it.
        Status stays, only a note is added."""
        why = landing_refusal(job, url, load_rows(), history.sent_urls(paths.ACTIVE.dir), None if gated else rows)
        if not why:
            return False
        print(f"  Not applying ({why}): {url}")
        note_blocked(job, why)
        return True

    def program_landing(job, url):
        """The job's link led to a page saved in Programs: hand it to the person instead (T51)."""
        if not (programs and program_guard.is_program(url, programs)):
            return False
        print(f"  Not applying ({program_guard.REFUSAL}): {url}")
        job["status"] = "manual"
        job["notes"] = (job["notes"] + " | " + program_guard.REFUSAL).strip(" |")
        save(job)
        print("  ->", job["status"])
        return True

    def _quit(signum, frame):  # HandsOff closing: unwind so finally blocks and the lock's atexit run
        raise SystemExit(143)
    for name in ("SIGTERM", "SIGHUP", "SIGBREAK"):  # SIGBREAK = Ctrl+Break on Windows
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), _quit)
            except (ValueError, OSError):
                pass

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(paths.ACTIVE.browser), headless=False,
            args=["--deny-permission-prompts", "--hide-crash-restore-bubble"])  # no location prompts / restore popups
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        home = page
        queued = ReviewQueue(a.queue) if a.queue else None  # R20: None = the old way, no queue anywhere

        def tidy():
            """Close the tabs a job left behind. The home tab and the queue's tabs stay (R20)."""
            if not queued:
                for extra in ctx.pages[1:]:
                    extra.close()
                return
            keep = [home] + [e["tab"] for e in queued.pending]
            for extra in list(ctx.pages):
                if not any(extra is k for k in keep):
                    try:
                        extra.close()
                    except Exception:
                        pass

        def tab_ready(tab):
            """The queued tab still shows its form? Reload once if not (R20)."""
            if generic.review_alive(tab):
                return True
            try:
                if tab.is_closed():
                    return False
                tab.reload(wait_until="domcontentloaded")
                tab.wait_for_timeout(2500)
            except Exception:
                return False
            return generic.review_alive(tab)

        def review_pass():
            """R20: walk the filled tabs in order. The same review pause as always; Submit is never clicked."""
            total = len(queued.pending)
            for k, e in enumerate(list(queued.pending), 1):
                job, tab = e["job"], e["tab"]
                print(f"\n== review {k} of {total}: {job['firm']} | {job['title']}\n   {job['url']}")
                progress.emit("review", k, total)
                meta = {"url": job["url"], "firm": job["firm"], "title": job["title"]}
                try:
                    if not tab.is_closed() and generic.page_outcome(tab) == "confirmed":
                        set_result(job, generic.review_result(tab))  # it was already sent from this tab
                        print("  this tab already shows a confirmation")
                    elif not tab_ready(tab):
                        job["status"] = "retry_later"
                        job["notes"] = (job["notes"] + " | review page expired while queued").strip(" |")
                        print("  review page expired while queued")
                    else:
                        tab.bring_to_front()
                        filled.restore(paths.ACTIVE.dir, e["sheet"])
                        filled.save_tab(paths.ACTIVE.dir, e["n"], e["sheet"], {**meta, "state": "reviewing"})
                        manual_submit.start_job(ctx, tab)  # a confirmation in another queued tab doesn't count here
                        try:
                            generic.review_pause(tab, e["message"], profile, rows=e["sheet"]["fields"])
                            set_result(job, generic.review_result(tab))
                        except manual_submit.SubmittedByHand as ex:
                            record_submitted_by_hand(job, ex)
                        filled.save_tab(paths.ACTIVE.dir, e["n"], e["sheet"], {**meta, "state": "done"})
                except Exception as ex:
                    print("  error:", ex)
                    job["status"], job["notes"] = "error", str(ex)[:200]
                manual_submit.stop()
                print("  ->", job["status"])
                save(job)
                queued.pending.remove(e)
                try:
                    tab.close()
                except Exception:
                    pass

        def note_unreviewed():
            """HandsOff is closing: rows still waiting keep their status and say why (once)."""
            note = "queued, not reviewed when HandsOff closed " + time.strftime("%Y-%m-%d")
            for e in list(queued.pending):
                job = e["job"]
                if "queued, not reviewed" not in job["notes"]:
                    job["notes"] = (job["notes"] + " | " + note).strip(" |")
                try:
                    save(job)
                except Exception:
                    pass

        def _on_dialog(d):
            # alert()/confirm()/"leave site?" popups freeze every page action until answered
            print(f"  site popup ({d.type}): {d.message[:80]!r} -> OK")
            try:
                d.accept()
            except Exception:
                pass
        ctx.on("page", lambda pg: pg.on("dialog", _on_dialog))
        for pg in ctx.pages:
            pg.on("dialog", _on_dialog)
        try:
            for job in jobs:
                if queued:
                    tidy()  # a job that ended early (skipped, closed) may have left its tab
                if gated:  # check again right before each job, against the file as it is now
                    why = approval.refusal(load_rows(), job["url"], mode)
                    if why:
                        print(f"Not applying ({why}): {job['url']}")
                        continue
                why = fresh_block(job)  # history check again, against the file as it is now
                if why:
                    print(f"Not applying ({why}): {job['url']}")
                    note_blocked(job, why)
                    continue
                print(f"\n== {job['firm']} | {job['title']} | {job['location']}\n   {job['url']}")
                progress.emit("opening")
                over = firm_limits.refusal(job, load_rows() if gated else rows, profile)
                if over and not a.url:
                    print(f"  {over}, skipping (firm_limits in profile.yaml)")
                    job["status"] = "skipped"
                    job["notes"] = (job["notes"] + " | " + over).strip(" |")
                    save(job)
                    print("  ->", job["status"])
                    continue
                if over:
                    print(f"  note: {over}. Applying anyway because you passed this link yourself.")
                if dedupe_mode:
                    kind, twin = dedupe.already_handled(job, rows)
                    if kind == "same":
                        print(f"  this job is already '{twin['status']}' at {twin['url']}, skipping")
                        job["status"] = "skipped"
                        job["notes"] = (job["notes"] + f" | same job as {twin['url']}").strip(" |")
                        save(job)
                        print("  ->", job["status"])
                        continue
                    if kind == "possible":
                        print(f"  same firm and title already '{twin['status']}' for {twin['location']} ({twin['url']})")
                        note = f"possible duplicate of {twin['url']}"
                        job["possible_duplicate_of"] = twin["url"]
                        job["notes"] = (job["notes"] + " | " + note).strip(" |")
                        if gated:  # a person decides: back to review, approval taken back
                            job["status"], job["approved_at"] = "review", ""
                        else:
                            job["status"] = "skipped"
                        save(job, also=("approved_at", "possible_duplicate_of"))
                        print("  ->", job["status"])
                        continue
                twin = None if dedupe_mode else same_posting(rows, job)
                if twin and not a.url:
                    print(f"  same posting already at '{twin['status']}' for {twin['location']}, skipping this location")
                    job["status"] = "skipped"
                    job["notes"] = (job["notes"] + f" | duplicate of {twin['location']} ({twin['url']})").strip(" |")
                    save(job)
                    print("  ->", job["status"])
                    continue
                if not a.yes:
                    c = input("Apply? [y]es / [s]kip / [q]uit: ").strip().lower()
                    if c == "q":
                        break
                    if c != "y":
                        job["status"] = "skipped"
                        save(job)
                        continue
                why = pacer.before_application(mode)  # R7: quiet hours, daily application cap
                if why:  # every later job would be refused too: stop, leave the rest untouched
                    print(f"Stopped: {why}")
                    break
                if is_linkedin(job["url"]):  # R6: space out LinkedIn pages, daily cap, no nights in batch runs
                    why = pacer.before_linkedin(mode)
                    if why:
                        refuse_linkedin(job, why)
                        save(job)
                        print(f"  -> {job['status']} ({why})")
                        continue
                parked = False  # R20: filled to the review page, waiting in the queue
                if queued:
                    if uses_home_tab(job):
                        page = home
                    else:
                        page = ctx.new_page()
                        progress.emit("queue", len(queued.pending) + 1, queued.size)
                try:
                    manual_submit.start_job(ctx, ignore=[e["tab"] for e in queued.pending] if queued else ())  # confirmations already open (or in queued tabs, R20) don't count for this job
                    url, work = job["url"], page
                    if "Easy Apply" in job["notes"]:
                        page.goto(url)
                        live_thumb.snap(page, paths.ACTIVE.dir, force=True)  # R24
                        reply = input("LinkedIn Easy Apply. Do it in the browser if she wants it, then press Enter... ")
                        manual_submit.after_pause(reply)
                        job["status"] = "manual"
                        save(job)
                        continue
                    profile["_job_text"] = ""
                    profile["_firm"] = job["firm"]
                    profile["_job_kind"] = job.get("job_kind", "")  # employment-type boxes follow it (generic.py)
                    if is_linkedin(url):
                        work, url = resolve_linkedin(ctx, page, url, profile.get("linkedin_share_profile", True))
                        profile["_job_text"] = LAST_JOB_TEXT[0]
                        if work is None:
                            job["status"] = "skipped"
                            job["notes"] = "posting closed on LinkedIn" if url == "closed" else "skipped at LinkedIn step"
                            save(job)
                            continue
                        job["notes"] = (job["notes"] + " " + url).strip()
                        ats.landed(job, url)  # T50: the company's real address beats the guess from the firm's name
                        if landing_stop(job, url):
                            continue
                    if not is_workday(url):
                        if work.url != url:
                            work.goto(url, wait_until="domcontentloaded")
                        try:
                            profile["_job_text"] += "\n" + work.inner_text("body")
                        except Exception:
                            pass
                        work, url = follow_apply(ctx, work)
                        print("  landed on:", url[:90])
                        live_thumb.snap(work, paths.ACTIVE.dir, force=True)  # R24
                        ats.landed(job, url)
                        if landing_stop(job, url):
                            continue
                    if is_workday(url):
                        set_result(job, apply_workday(work, url, profile, a.auto_submit))
                    else:
                        res = apply_generic(work, profile, a.auto_submit, job=job, queue=bool(queued))
                        if res == "queued":
                            queued.n += 1
                            sheet = filled.sheet(work.url)
                            queued.pending.append({"job": job, "tab": work, "sheet": sheet, "n": queued.n,
                                                   "message": generic.LAST_REVIEW["message"]})
                            filled.save_tab(paths.ACTIVE.dir, queued.n, sheet,
                                            {"url": job["url"], "firm": job["firm"], "title": job["title"], "state": "queued"})
                            parked = True
                        else:
                            set_result(job, res)
                except manual_submit.SubmittedByHand as e:
                    record_submitted_by_hand(job, e)
                except SystemExit:  # HandsOff closed mid-job: keep its status, say why, let the exit go on
                    note = "stopped when HandsOff closed " + time.strftime("%Y-%m-%d")
                    job["notes"] = (job["notes"] + " | " + note).strip(" |")
                    try:
                        manual_submit.stop()
                        save(job)
                    except Exception:
                        pass
                    raise
                except Exception as e:
                    print("  error:", e)
                    job["status"], job["notes"] = "error", str(e)[:200]
                manual_submit.stop()
                if parked:
                    print("  -> filled, waiting for review")
                else:
                    print("  ->", job["status"])
                    save(job)
                tidy()
                page = home if queued else ctx.pages[0]
                if parked and queued.full():
                    review_pass()
            if queued:
                review_pass()  # rows ran out, or pacing / quit stopped the filling: review what is filled
        except SystemExit:
            if queued:
                note_unreviewed()
            raise
        finally:
            live_thumb.clear(paths.ACTIVE.dir)  # R24
            try:
                ctx.close()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        main()
    except TrackerError as e:
        print(f"\nTracker problem: {e}")  # printed, not raised, so it also lands in run.log and the web log
        sys.exit(1)
