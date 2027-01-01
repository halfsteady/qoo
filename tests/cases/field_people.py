"""Editing names and searches in Qooers and Mine."""
from support import Own, Told, click_row, mine_rows, qooers, sheet, sheet_row, wait_for


def test_field_find_people_on_a_phone(s):
    """Replace the accented letter on a phone and open the new match."""
    phone = Own(s, "Alex", "390x750", touch=True)
    c = phone.cursor
    s.cmd("person", phone.who, "admin", "on")
    for i in range(8):
        s.cmd("person", "new", text=f"Guest {i}")
    first, second = [s.cmd("person", "new", text=name)["person"]["id"] for name in ("Zoé", "Zoë")]
    qooers(s, cursor=c)
    click_row(s, "find", c)
    s.cmd("type", f"audience={phone.id}", text="Zoé")
    assert sheet_row(s, f"person-{first}", c)["visible"]
    phone.cmd("key", "shift+Left")
    field = sheet_row(s, "find", c)
    assert (field["caret"], field["anchor"]) == (2, 4), field
    s.cmd("clip", f"audience={phone.id}", "set", text="ë")
    phone.cmd("key", "ctrl+v")
    wait_for(lambda: sheet_row(s, "find", c)["label"] == "Zoë", "paste in people search")
    field = sheet_row(s, "find", c)
    assert (field["label"], field["caret"], field["anchor"]) == ("Zoë", 4, 4), field
    phone.cmd("key", "Return")
    assert sheet(s, c)["person"] == second


def test_field_account_name_and_rename(s):
    """A drag selects the draft. Clicking in the rename field keeps it open."""
    s.cmd("person", "signed", "owner", "ts:7", "sam@example.com", "Sam")
    qooers(s)
    click_row(s, "new-named")
    s.type(1, "Draft")
    field = sheet_row(s, "make-name")
    x, y = field["x"], field["y"] + field["height"] // 2
    s.cmd("drag", 1, x + field["width"] - 6, y, x + 6, y)
    field = sheet_row(s, "make-name")
    assert (field["caret"], field["anchor"]) == (0, 5), field
    s.type(1, "Café")
    click_row(s, "make")
    who = sheet(s)["person"]
    click_row(s, "rename")
    field = sheet_row(s, "name")
    assert field["label"] == "Café", field
    s.cmd("click", 1, field["x"] + 6, field["y"] + 1)
    s.type(1, "My ")
    field = sheet_row(s, "name")
    assert (field["label"], field["caret"], field["anchor"]) == ("My Café", 3, 3), field
    s.cmd("key", 1, "Return")
    account = next(p for p in s.cmd("people")["people"] if p["id"] == who)
    assert account["named"] and account["name"] == "My Café", account


def test_field_find_in_mine(s):
    """Editing the start of the query changes which window Down reaches."""
    app = Told(s, 1)
    note, vote = app.new("Note-7"), app.new("Vote-7")
    for i in range(8):
        app.new(f"Other-{i}")
    s.cmd("sheet", 1, "mine")
    s.cmd("clip", 1, "set", text="Note-7\n")
    s.cmd("key", 1, "ctrl+v")
    wait_for(lambda: sheet_row(s, "find")["label"] == "Note-7", "paste into Mine")
    assert set(mine_rows(s, 1, "card-")) == {f"card-{note}"}
    s.cmd("key", 1, "Home")
    s.cmd("key", 1, "Delete")
    s.type(1, "V")
    field = sheet_row(s, "find")
    assert (field["label"], field["caret"], field["anchor"]) == ("Vote-7", 1, 1), field
    assert set(mine_rows(s, 1, "card-")) == {f"card-{vote}"}
    s.cmd("key", 1, "Down")
    assert sheet(s)["at"] == f"card-{vote}"
