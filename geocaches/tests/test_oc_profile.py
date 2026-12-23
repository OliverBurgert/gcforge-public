from unittest.mock import patch

from bs4 import BeautifulSoup
from django.test import SimpleTestCase

from geocaches.sync import oc_profile


class GlobalsTest(SimpleTestCase):
    def test_logs_switch_and_mail_time(self):
        page = """$("#weekdaySelect").val("5"); $("#hourSelect").val("18");"""
        with patch.object(oc_profile, "_us_get") as get, patch.object(oc_profile, "_us_post") as post:
            get.return_value.text = page
            oc_profile.save_globals("oc_us", notify_logs=True, frequency="weekly")
        # The site takes the new state, not the current one.
        self.assertEqual(get.call_args.args[1], "/UserProfile/ajaxSetNotifyLogs/1")
        self.assertEqual(
            post.call_args.args[2],
            {"watchmail_mode": "2", "watchmail_day": "5", "watchmail_hour": "18"},
        )


class FormStateTest(SimpleTestCase):
    def test_submits_what_a_browser_would(self):
        form = BeautifulSoup(
            """<form><input type="radio" name="r" value="a" checked><input type="radio" name="r" value="b">
            <input type="button" name="x" value="y">
            <select name="s"><option value="1">1</option><option value="2">2</option></select></form>""",
            "html.parser",
        ).form
        self.assertEqual(oc_profile._form_state(form), {"r": "a", "s": "1"})
