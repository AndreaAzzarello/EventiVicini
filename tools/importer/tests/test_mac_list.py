"""#54: lista delle fonti scaricate dal Mac mini."""

from pathlib import Path

ROOT = Path(__file__).parents[3]


def test_la_lista_del_mac_ha_arquata_scrivia_una_sola_volta_e_ordinata():
    names = [r.strip() for r in (ROOT / "tools/importer/sources/mac-mini.txt").read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith(("#", "net:"))]
    assert names.count("arquata-scrivia") == 1 and names == sorted(names) and len(names) == len(set(names))


def test_fidenza_e_pavullo_sono_nella_lista_del_mac():
    names = {r.strip() for r in (ROOT / "tools/importer/sources/mac-mini.txt").read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith(("#", "net:"))}
    assert {"fidenza", "pavullo-nel-frignano"} <= names


def test_la_lista_del_mac_porta_la_subnet_del_fornitore_bloccato():
    import sys
    sys.path.insert(0, str(ROOT / "tools/importer"))
    import scarica
    assert "93.56.55.0/24" in scarica.read_nets()
    assert all(not n.startswith("net:") for n in scarica.read_list())
