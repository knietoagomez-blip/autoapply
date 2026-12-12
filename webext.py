"""Route table for web app features that live in their own modules (see docs/plans/visual-qol-plan.md).

web.py asks dispatch() after the token check, so a feature adds a line to ROUTES and a handler in its
own module instead of editing do_GET / do_POST. A handler is called as fn(web, name, args):
  web  = the web module (web.folder, web.tracker_file, web.LOCK, web.check_idle, web.needs_approval...)
  name = the person's profile name
  args = the JSON body (POST) or the parsed query dict (GET, values are lists)
and returns a dict (sent as JSON) or a Raw (sent as is). ValueError gives a 400, KeyError a 404,
Conflict (a ValueError) a 409.
"""
import importlib

ROUTES = {  # (method, path) -> "module.function"
    ("GET", "/api/history"): "history.handle_get",
    ("POST", "/api/bulk"): "bulk.handle",
    ("GET", "/api/logo"): "logos.handle",
    ("GET", "/api/email/status"): "email_integration.status",
    ("POST", "/api/email/connect"): "email_integration.connect",
    ("POST", "/api/email/configure"): "email_integration.configure",
    ("POST", "/api/email/scan"): "email_integration.scan",
    ("POST", "/api/email/review"): "email_integration.review",
    ("POST", "/api/email/disconnect"): "email_integration.disconnect",
    ("GET", "/api/programs"): "programs.handle_list",  # T51, tracking only
    ("POST", "/api/programs/annotate"): "programs.handle_annotate",
    ("POST", "/api/programs/import"): "programs.handle_import",
    # T8: answers typed by hand at a pause, saved only on the person's click (learn.py)
    ("GET", "/api/learn"): "learn.handle_list",
    ("POST", "/api/learn/save"): "learn.handle_save",
    ("POST", "/api/learn/ignore"): "learn.handle_ignore",
    ("POST", "/api/learn/test"): "learn.handle_test",
    # Report a problem (support.py): a redacted zip, nothing is uploaded
    ("POST", "/api/report"): "support.handle_build",
    ("GET", "/api/report/download"): "support.handle_download",
    ("POST", "/api/report/reveal"): "support.handle_reveal",
    # Doctor (Top 10 #10): health check, read-only
    ("GET", "/api/doctor"): "doctor.handle",
    ("GET", "/api/filled"): "filled.handle_get",  # What I filled sheet at the review pause
    ("GET", "/api/migrate"): "migrate.handle_get",  # Copy data from a source-checkout folder
    ("POST", "/api/migrate"): "migrate.handle_post",
    ("GET", "/api/accounts"): "logins.handle_get",
    ("POST", "/api/accounts"): "logins.handle_post",
    ("POST", "/api/accounts/delete"): "logins.handle_delete",
    # R9: preview or start a new recruiting season.
    ("GET", "/api/season"): "new_season.handle_get",  # R9
    ("POST", "/api/season"): "new_season.handle_post",  # R9

    ("GET", "/api/live-thumb"): "live_thumb.handle_get",  # R24
    ("GET", "/api/queue"): "queue_view.handle_get",  # R20
    ("GET", "/api/disk"): "disk.handle_get",  # R13
    ("GET", "/api/whatsnew"): "release_notes.handle_get",  # R18
    ("GET", "/api/secrets/move"): "secret_store.handle_get",  # R12
    ("POST", "/api/secrets/move"): "secret_store.handle_post",  # R12
    ("GET", "/api/profile/rules"): "profile_edit.handle_get",  # R2
    ("POST", "/api/profile/rules"): "profile_edit.handle_rules",  # R2
    ("POST", "/api/profile/essays"): "profile_edit.handle_essays",  # R2
    ("GET", "/api/profile/coverage"): "profile_edit.handle_coverage",  # R2
    ("GET", "/api/scholarships"): "scholarships.handle_list",  # tracking only
    ("POST", "/api/scholarships/annotate"): "scholarships.handle_annotate",
    ("POST", "/api/scholarships/import"): "scholarships.handle_import",
    ("GET", "/api/profile-gaps"): "profile_gaps.handle_get",  # R8
    ("GET", "/api/firms"): "firm_notes.handle_list",  # R21
    ("POST", "/api/firms/annotate"): "firm_notes.handle_annotate",  # R21
    ("GET", "/api/firms/contacts"): "firm_notes.handle_contacts",  # contact count per tracker firm
    ("GET", "/api/firm-info"): "firm_info.handle_get",  # T16: description + website from Wikipedia
    ("POST", "/api/firm-info"): "firm_info.handle_post",
    ("GET", "/api/prefs"): "prefs.handle_get",  # roles the person wants most (good fits)
    ("POST", "/api/prefs"): "prefs.handle_post",
    ("POST", "/api/move/export"): "move_mac.handle_export",  # R19
    ("GET", "/api/move/download"): "move_mac.handle_download",  # R19
    ("POST", "/api/move/import"): "move_mac.handle_import",  # R19
    ("GET", "/api/calendar"): "calendar_feed.handle_get",  # R22
    ("GET", "/api/calendar.ics"): "calendar_feed.handle_ics",  # R22
    ("GET", "/api/firm-news"): "firm_news.handle_get",  # M0: headlines about a firm (Google News RSS, firm name only)
    # Dec 2026 update: each PR adds its routes directly under its own anchor and never edits the anchor lines.
    # ANCHOR M1
    ("GET", "/api/job-tags"): "job_tags.handle_get",  # M1: class year and sponsorship tags per job link

    # ANCHOR M2
    ("GET", "/api/inbox"): "inbox_outcomes.handle_get",  # M2
    ("POST", "/api/inbox"): "inbox_outcomes.handle_post",  # M2

    # ANCHOR M3
    ("GET", "/api/early-programs"): "early_programs.handle_list",  # M3
    ("POST", "/api/early-programs/add"): "early_programs.handle_add",  # M3
    ("GET", "/api/assessments"): "assessments_api.handle_get",  # M3
    ("POST", "/api/assessments"): "assessments_api.handle_post",  # M3

    # ANCHOR M4
    ("GET", "/api/prep"): "prep.handle_get",  # M4: interview prep page for one firm
    ("POST", "/api/prep/why"): "why_firm.handle_why",  # M4: "why this firm" draft (needs a key and a click)
    ("POST", "/api/prep/why/save-essay"): "why_firm.handle_save_essay",  # M4: only a click saves it as an essay
    ("GET", "/api/thankyou"): "thankyou.handle_get",  # M4
    ("POST", "/api/thankyou"): "thankyou.handle_post",  # M4: draft / copied / dismiss; nothing is sent

    # ANCHOR M5
    ("GET", "/api/essay-dupes"): "essay_log.handle_get",  # M5: same essay sent to one firm for another desk
    ("GET", "/api/profile/resumes-by-desk"): "profile_edit.handle_resumes_get",  # M5
    ("POST", "/api/profile/resumes-by-desk"): "profile_edit.handle_resumes_post",  # M5
    ("GET", "/api/essays/export"): "profile_edit.handle_essays_export",  # M5: handsoff-essays v1 for the extension

    # ANCHOR M6
    ("POST", "/api/profile/import-resume"): "resume_import.handle_preview",  # M6
    ("POST", "/api/profile/import-resume/apply"): "resume_import.handle_apply",  # M6

}


class Conflict(ValueError):
    """Raise from a handler for a 409 (a run is going, or the file changed since the page loaded)."""


class Raw:
    """A reply that isn't JSON (for example logo bytes)."""

    def __init__(self, data, ctype, headers=None):
        self.data = data
        self.ctype = ctype
        self.headers = dict(headers or {})


def dispatch(web, method, path, name, args):
    target = ROUTES[(method, path)]
    mod_name, fn_name = target.rsplit(".", 1)
    fn = getattr(importlib.import_module(mod_name), fn_name)
    return fn(web, name, args)
