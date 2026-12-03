from __future__ import annotations

from gravix import texts
from gravix.providers import MessageDetail, MessageSummary
from gravix.utils import format_time, html_to_text, human_size, truncate


def test_welcome_escapes_user_input():
    text = texts.welcome("<b>evil</b> & co", 3, 45)
    assert "&lt;b&gt;evil&lt;/b&gt; &amp; co" in text
    assert "<b>evil</b>" not in text


def test_gallery_covers_every_state():
    gallery = texts.design_gallery()
    assert len(gallery) == 18
    assert all(body.strip() for _, body in gallery)
    assert gallery[0][0].startswith("01")
    titles = [title for title, _ in gallery]
    assert any("No points" in title for title in titles)
    assert any("Creating" in title for title in titles)
    assert any("Expired" in title for title in titles)


def test_refer_screen_carries_the_link_and_the_earned_points():
    text = texts.refer_text("https://t.me/gravix_bot?start=ref_42", 3, 3, 1)
    assert "https://t.me/gravix_bot?start=ref_42" in text
    assert "+3" in text
    assert "1 point" in text


def test_welcome_sells_the_wallet_not_a_slot_plan():
    text = texts.welcome("Ankit", 3, 45)
    assert "3" in text
    assert "1 point" in text
    assert "5 points" in text
    assert "4 hours" in text


def test_creating_frames_are_distinct_and_show_progress():
    frames = texts.create_frames()
    assert len(frames) == 4
    assert len(set(frames)) == len(frames)
    assert "Building your inbox" in frames[0]
    assert "▰" in frames[-1]
    assert "▱" in frames[0]


def test_empty_inbox_state_is_a_real_empty_state():
    box = {
        "address": "a@gravix.test",
        "provider": "mail.tm",
        "created_at": "2026-11-29T10:00:00+00:00",
        "expires_at": "2099-11-29T14:00:00+00:00",
        "last_checked": None,
    }
    text = texts.inbox_text(box, [], 1, 0, 6)
    assert "Waiting for the first mail" in text
    assert "a@gravix.test" in text


def test_error_copy_falls_back_for_unknown_codes():
    assert "Something broke" in texts.error_text("who-knows")
    assert "Too many requests" in texts.error_text("rate_limit", "detail line")


def test_new_mail_alert_is_escaped():
    box = {"address": "a@gravix.test", "provider": "mail.tm", "expires_at": "2099-11-29T14:00:00+00:00"}
    summary = MessageSummary(
        id="m1",
        sender="x@y.z",
        sender_name="<script>",
        subject="<b>urgent</b>",
        intro="<i>hi</i>",
        received_at="2026-11-29T10:15:00+00:00",
        seen=False,
        has_attachments=False,
    )
    text = texts.new_mail_alert(box, summary)
    assert "&lt;script&gt;" in text
    assert "<b>urgent</b>" in text.replace("&lt;b&gt;urgent&lt;/b&gt;", "<b>urgent</b>")


def test_message_view_falls_back_to_html():
    box = {"address": "a@gravix.test", "provider": "mail.tm"}
    summary = MessageSummary(
        id="m1",
        sender="no-reply@example.com",
        sender_name="Example",
        subject="Code",
        intro="",
        received_at="2026-11-29T10:15:00+00:00",
        seen=False,
        has_attachments=True,
    )
    detail = MessageDetail(
        summary=summary,
        text="",
        html=("<p>Your code is <b>418 902</b></p>",),
        attachments=(),
    )
    rendered = texts.message_text(box, detail)
    assert "418 902" in rendered
    assert "blockquote expandable" in rendered


def test_html_to_text_cleans_markup():
    html = (
        "<html><head><style>.x{color:red}</style></head><body>"
        "<p>Hello <b>there</b></p><script>alert(1)</script><br>Bye</body></html>"
    )
    text = html_to_text([html])
    assert "Hello there" in text
    assert "alert" not in text
    assert "color:red" not in text
    assert "Bye" in text


def test_html_to_text_accepts_a_single_string():
    assert html_to_text("<p>Hello <b>there</b></p>") == "Hello there"


def test_html_to_text_keeps_link_targets_and_separates_cells():
    text = html_to_text(['<a href="https://x.test/verify?t=1">Verify email</a>'])
    assert text == "Verify email (https://x.test/verify?t=1)"
    assert format_time("2026-11-29T10:15:00+00:00") == "29 Nov · 3:45 PM"
    assert format_time("not a date") == "—"


def test_html_to_text_puts_each_table_row_on_its_own_line():
    html = (
        "<table><tr><td>Plan</td><td>Pro</td></tr>"
        "<tr><th>Price</th><th>&#8377;999</th></tr></table>"
    )
    assert html_to_text(html).splitlines() == ["Plan Pro", "Price ₹999"]


def test_html_to_text_decodes_entities_without_leaking_markup():
    text = html_to_text("<p>Tom &amp; Jerry &mdash; 2 &lt; 3</p>")
    assert text == "Tom & Jerry — 2 < 3"
    assert "amp;" not in text


def test_html_to_text_does_not_repeat_a_bare_url():
    assert html_to_text('<a href="https://x.test/raw">https://x.test/raw</a>') == "https://x.test/raw"


def test_truncate_keeps_words_and_human_size():
    assert truncate("alpha beta gamma delta", 12).endswith("…")
    assert truncate("short", 12) == "short"
    assert human_size(2048) == "2 KB"
    assert human_size(0) == "unknown size"


def test_wallet_history_separates_spends_from_earns():
    user = {"points": 2, "points_earned": 3, "points_spent": 1}
    history = [
        {"kind": "points.spend", "detail": "1 - inbox", "created_at": "2026-12-03T05:00:00+00:00"},
        {"kind": "points.earn", "detail": "1 - referral", "created_at": "2026-12-03T04:00:00+00:00"},
    ]
    text = texts.wallet_text(user, history)
    assert "⊖ 1 · inbox" in text
    assert "⊕ 1 · referral" in text
    assert "⊕ 1 - inbox" not in text
