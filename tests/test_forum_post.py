from core import forum_post as fp


def test_blocks_dropped_when_empty_and_kept_when_set():
    t = "A\n\n{?x}\n[X]{x}[/X]\n\n{/x}B {y} {unknown}"
    assert fp.fill(t, {"x": "1", "y": "2"}) == "A\n\n[X]1[/X]\n\nB 2 {unknown}"
    assert fp.fill(t, {"x": "", "y": "2"}) == "A\n\nB 2 {unknown}"


def test_one_cd_post_matches_the_forum_layout():
    out = fp.render(fp.DEFAULTS["one"], {"title": "T", "code_label": "DLSITE", "code": "RJ01", "story": "s",
                                         "password": "pw"}, "https://h/a.webp", ["https://h/c1.jpg", "https://h/c2.jpg"],
                    ["https://gofile.io/d/x"])
    assert "[CENTER][SIZE=7][B]T[/B][/SIZE][/CENTER]\n\n[IMG]https://h/a.webp[/IMG]\n\n[boxgray]" in out
    assert "[spoiler=Characters]\n[IMG]https://h/c1.jpg[/IMG]\n\n[IMG]https://h/c2.jpg[/IMG]\n\n[/spoiler][/boxinfo]" in out
    assert "[HIDEGROUP=55]\n[ICODE]pw[/ICODE]\n[[URL='https://gofile.io/d/x']Gofile[/URL]]\n[/hidegroup]" in out


def test_no_images_story_or_password_leaves_no_empty_boxes():
    out = fp.render(fp.DEFAULTS["one"], {"title": "T"})
    assert "[IMG]" not in out and "spoiler" not in out and "STORY" not in out and "ICODE" not in out
    assert "[[URL='URL HERE']HOSTHERE[/URL]]" in out


def test_split_links_are_numbered():
    assert fp.download_links(["https://send.now/a", "https://send.now/b"]) == \
        "[B]Send.Now: [/B][[URL='https://send.now/a']001[/URL]] [[URL='https://send.now/b']002[/URL]]"


def test_many_cd_post_numbers_tabs_and_marks_images():
    items = [{"title": "Vol 1", "tab_title": "第一章", "cover_url": "https://c/1.jpg", "tokuten": "アニメイト特典 「x」"},
             {"title": "Vol 2", "tab_title": "第二章", "cover_url": ""}]
    out = fp.render_many(fp.DEFAULTS["many"], fp.DEFAULTS["slide"], {"title": "S"}, items)
    assert "[TABS]\n[SLIDE_HEADER]\n1 第一章\n" in out and "[SLIDE_HEADER]\n2 第二章\n" in out
    assert out.count("[IMAGE HERE]") == 3 and "[ATTACH" not in out
    assert out.count("[boxred] Includes") == 1
    linked = fp.render_many(fp.DEFAULTS["many"], fp.DEFAULTS["slide"], {"title": "S"}, items, cover_links=True)
    assert "[IMG]https://c/1.jpg[/IMG]" in linked


def test_doubled_synopsis_lines_are_closed_up():
    assert fp.story("a\n\nb\n\nc") == "a\nb\nc"
    assert fp.story("a\nb\n\nc") == "a\nb\n\nc"


def test_save_never_overwrites(tmp_path):
    a = fp.save("x", str(tmp_path), "RJ01 post")
    b = fp.save("y", str(tmp_path), "RJ01 post.txt")
    assert a["name"] == "RJ01 post.txt" and b["name"] == "RJ01 post (2).txt"
    assert (tmp_path / "RJ01 post.txt").read_bytes() == b"x"
