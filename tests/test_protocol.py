"""Protocolo y fechas de técnicos."""

from __future__ import annotations

import copy
import json
import re
import shutil
from datetime import date

import pytest

from plp.data.builds import SEAL_DATE
from plp.data.managers import ManagerError, load_appointments
from plp.data.rawstore import RawStore
from plp.data.teams import Team, Teams
from plp.evaluation import protocol
from plp.evaluation.protocol import FILES, LOCK, ProtocolError
from plp.paths import PROJECT
from plp.sources.managers import parse_managers
from plp.sources.parsers import ParseError, decision_cutoff


@pytest.fixture
def raw() -> dict:
    return json.loads((PROJECT / FILES[0]).read_text(encoding="utf-8"))


@pytest.fixture
def locked(tmp_path):
    for name in (*FILES, LOCK):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PROJECT / name, target)
    return tmp_path


def test_protocol_is_locked_and_valid():
    p = protocol.load()
    assert len(p.configurations) == 36 <= p["selection"]["max_configurations"] == 40
    assert p["evaluation"]["outer_seasons"] == [2019, 2020, 2021, 2022, 2023]


@pytest.mark.parametrize("name", FILES)
def test_any_change_is_detected(locked, name):
    assert protocol.load(locked)
    f = locked / name
    f.write_bytes(f.read_bytes() + b" ")
    with pytest.raises(ProtocolError, match="cambió"):
        protocol.load(locked)


def test_line_endings_do_not_change_the_fingerprint(locked):
    for name in FILES:
        f = locked / name
        f.write_bytes(f.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert protocol.load(locked)


def test_missing_lock_is_an_error(locked):
    (locked / LOCK).unlink()
    with pytest.raises(ProtocolError, match="no está fijado"):
        protocol.load(locked)


def test_invalid_protocols_are_rejected(raw):
    protocol.validate(raw)
    repeated, many, family, group, member = (copy.deepcopy(raw) for _ in range(5))
    repeated["configurations"][1]["id"] = "frequency"
    many["configurations"] += [{"id": f"x{i}", "family": "elo"} for i in range(5)]
    family["configurations"][0]["family"] = "otra"
    group["configurations"][-2]["groups"] = ["otro"]
    member["configurations"][-1]["members"] = ["otro"]
    for bad in (repeated, many, family, group, member):
        with pytest.raises(ProtocolError):
            protocol.validate(bad)


def test_code_constants_match_the_protocol(raw):
    assert SEAL_DATE.isoformat() == raw["data"]["seal_date"]
    day = date(2024, 5, 10)
    assert (day - decision_cutoff(day)).days == raw["data"]["cutoff_days_before_match"]


def test_document_and_configuration_agree(raw):
    text = re.sub(r"\s+", " ", (PROJECT / FILES[1]).read_text(encoding="utf-8"))
    families = [c["family"] for c in raw["configurations"]]
    table = re.findall(r"\| (\w[^|]*?) \| (\d+) \|", text)
    assert sum(int(n) for _, n in table) == len(families) == 36
    assert [int(n) for _, n in table] == [families.count(f) for f in dict.fromkeys(families)]
    for value in (raw["data"]["build"], str(raw["seed"]), "20/09/2026", "01/08/2024", "0.05/36", "1,570",
                  "P_mercado^0.9 × P_modelo^0.1"):
        assert value in text


# Técnicos

def managers(rows: str, head: str = "") -> str:
    names = ("Team", "Outgoing manager", "Date of vacancy", "Incoming manager", "Date of<br>appointment")
    header = head or "".join(f"<th>{n}</th>" for n in names)
    return f'<table><tr><td>otra</td></tr></table><h3 id="Managerial_changes">x</h3><table><tr>{header}</tr>{rows}</table>'


def test_merged_cells_notes_and_partial_dates():
    out = parse_managers(managers("""
        <tr><td><a title="Alfa F.C.">Alfa</a></td><td>A</td><td rowspan="2">1 May 2010</td><td>B<sup>[1]</sup></td>
            <td rowspan="2">3 June 2010<sup>4 July 2011</sup></td></tr>
        <tr><td>Beta</td><td>C</td><td>D</td></tr>
        <tr><td rowspan="2">Gama</td><td>E</td><td>1 May 2010</td><td>F</td><td>June 2010</td></tr>
        <tr><td>F</td><td colspan="2">G</td><td>31 June 2010</td></tr>
        <tr><td>Delta</td><td>H</td><td>x</td><td>I</td><td>1 May 2010 2 May 2010</td></tr>"""))
    assert [(c.team, c.incoming, c.appointed) for c in out] == [
        ("Alfa F.C.", "B", date(2010, 6, 3)), ("Beta", "D", date(2010, 6, 3)),
        ("Gama", "F", None), ("Gama", "G", None), ("Delta", "I", None),
    ]


@pytest.mark.parametrize("html", [
    "<table></table>",
    managers("", head="<th>Team</th><th>Otra</th>"),
    managers("<tr><td>Alfa</td><td>A</td></tr>"),
    managers('<tr><td rowspan="3">Alfa</td><td>A</td><td>x</td><td>B</td><td>1 May 2010</td></tr>'),
    managers('<tr><td rowspan="x">Alfa</td><td>A</td><td>x</td><td>B</td><td>1 May 2010</td></tr>'),
])
def test_unexpected_tables_are_errors(html):
    with pytest.raises(ParseError):
        parse_managers(html)


def test_season_needs_95_percent_coverage(paths):
    store = RawStore(paths.raw)
    teams = Teams([Team("alfa", "Alfa", "ALF")], [("wikipedia-text", "Alfa", "alfa", None, None)])

    def save(good: int, bad: int) -> None:
        row = "<tr><td>{}</td><td>A</td><td>x</td><td>B</td><td>{} May 2010</td></tr>"
        rows = "".join(row.format("Alfa", i + 1) for i in range(good)) + row.format("Otro", 1) * bad
        store.save("wikipedia", "2010-11.html", "https://example.com/x", managers(rows).encode())

    save(19, 1)
    assert len(load_appointments(store, teams, 2010, 2010)) == 19
    save(18, 1)
    with pytest.raises(ManagerError, match="18 de 19"):
        load_appointments(store, teams, 2010, 2010)
    with pytest.raises(ManagerError, match="Falta"):
        load_appointments(store, teams, 2011, 2011)
