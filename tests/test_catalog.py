import pytest

from ytmp3 import catalog
from ytmp3.catalog import CatalogError, Track, as_link, is_alternate, pick_match, song_key, split_lines


def track(artist, title, id="x"):
    return Track(id, title, artist)


@pytest.mark.parametrize(
    "query, artist, title, ok",
    [
        ("Portishead - Glory Box", "Portishead", "Glory Box", True),
        ("Glory Box - Portishead", "Portishead", "Glory Box", True),
        ("glory box by portished", "Portishead", "Glory Box", True),
        ("hey jude", "The Beatles", "Hey Jude (Remastered 2015)", True),
        ("Beyonce - Deja Vu", "Beyoncé", "Déjà Vu", True),
        ("عمرو دياب تملي معاك", "Amr Diab", "Tamally Maak", True),
        ("asdkjh qwoeiu zzxcv", "El Chombo", "Dame Tu Cosita", False),
        ("Portishead - Some Song That Is Not Real", "Portishead", "Glory Box", False),
        ("Portishead - Glory Box", "Karaoke Kings", "Glory Box", False),
    ],
)
def test_pick_match(query, artist, title, ok):
    assert (pick_match(query, [track(artist, title)]) is not None) is ok


def test_pick_match_prefers_the_right_artist_over_the_first_result():
    results = [track("Power Woman", "Glory Box", "cover"), track("Portishead", "Glory Box", "real")]
    assert pick_match("Portishead - Glory Box", results).video_id == "real"


@pytest.mark.parametrize(
    "title, album, expected",
    [
        ("Live Forever", "Definitely Maybe", False),
        ("Creep (Acoustic)", "Creep", True),
        ("Everything In Its Right Place - Live in France", "", True),
        ("Glory Box", "Roseland NYC Live", True),
        ("Glory Box", "Live at Wembley", True),
        ("Bloom", "TKOL RMX 1234567", True),
        ("Street Spirit (Fade Out)", "The Bends", False),
    ],
)
def test_is_alternate(title, album, expected):
    assert is_alternate(title, album) is expected


def test_song_key_merges_reissues_but_not_different_songs():
    assert song_key("Hey Jude (Remastered 2015)") == song_key("Hey Jude") == song_key("Hey Jude - 2015 Remaster")
    assert song_key("Part 1") != song_key("Part 2")


def test_split_lines():
    assert split_lines("1. One\n\n - Two\n* Three\n99 Luftballons\n") == ["One", "Two", "Three", "99 Luftballons"]


def test_as_link():
    assert as_link("youtu.be/abc") == "https://youtu.be/abc"
    assert as_link("https://example.com/x") == "https://example.com/x"
    assert as_link("Portishead - Glory Box") is None


@pytest.mark.parametrize("link", ["https://example.com/a", "http://localhost/", "https://notyoutube.com/watch?v=1"])
def test_only_youtube_links(link):
    with pytest.raises(CatalogError):
        catalog.tracks_from_link(link)


def test_video_title_cleanup():
    info = {"id": "1", "title": "Band - Song (Official Video)", "channel": "BandVEVO"}
    assert catalog._track_from_video(info).label == "Band - Song"
    assert catalog._track_from_video({"id": "1", "title": "Song", "channel": "Band - Topic"}).label == "Band - Song"


class FakeMusic:
    albums = {
        "reissue": ("Hits", "2010", [("a2", "Song A (2010 Remaster)"), ("d", "Song D")]),
        "first": ("Debut", "1990", [("a", "Song A"), ("b", "Song B (Live)"), (None, "Song C")]),
    }

    def search(self, query, filter):
        return [{"artist": "Bandits", "browseId": "UC2"}, {"artist": "Band", "browseId": "UC1"}]

    def get_artist(self, channel):
        assert channel == "UC1"
        results = [{"title": t, "year": y, "browseId": k} for k, (t, y, _) in self.albums.items()]
        return {"name": "Band", "albums": {"results": results, "browseId": None}}

    def get_album(self, id):
        title, year, tracks = self.albums[id]
        return {"title": title, "year": year, "tracks": [{"videoId": v, "title": t, "artists": []} for v, t in tracks]}


def test_artist_songs(monkeypatch):
    monkeypatch.setattr(catalog, "_music", FakeMusic)
    found = catalog.artist_songs("band")
    assert [(t.video_id, t.album, t.number) for t in found.tracks] == [("a", "Debut", 1), ("d", "Hits", 2)]
    assert found.skipped == ["Song B (Live) (Debut)"]
    assert found.unavailable == ["Song C (Debut)"]
    assert [t.video_id for t in catalog.artist_songs("band", albums=["hits"]).tracks] == ["a2", "d"]
    with pytest.raises(CatalogError, match="Available: Debut, Hits"):
        catalog.artist_songs("band", albums=["nope"])


def test_a_brief_network_failure_is_retried(monkeypatch):
    failures = [ConnectionError("reset"), ConnectionError("reset")]

    class Flaky(FakeMusic):
        def get_album(self, id):
            if failures:
                raise failures.pop()
            return super().get_album(id)

    monkeypatch.setattr(catalog, "_music", Flaky)
    monkeypatch.setattr(catalog.time, "sleep", lambda _: None)
    assert len(catalog.artist_songs("band").tracks) == 2
