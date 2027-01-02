"""#54: lista delle fonti scaricate dal Mac mini."""

from pathlib import Path

ROOT = Path(__file__).parents[3]


def test_la_lista_del_mac_ha_arquata_scrivia_una_sola_volta_e_ordinata():
    names = [r.strip() for r in (ROOT / "tools/importer/sources/mac-mini.txt").read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith(("#", "net:"))]
    assert names.count("arquata-scrivia") == 1 and names == sorted(names) and len(names) == len(set(names))


def test_pavullo_e_nella_lista_del_mac():
    names = {r.strip() for r in (ROOT / "tools/importer/sources/mac-mini.txt").read_text(encoding="utf-8").splitlines() if r.strip() and not r.startswith(("#", "net:"))}
    assert "pavullo-nel-frignano" in names


def test_la_lista_del_mac_porta_la_subnet_del_fornitore_bloccato():
    import sys
    sys.path.insert(0, str(ROOT / "tools/importer"))
    import scarica
    assert scarica.read_nets() == ["93.56.55.0/24", "217.64.201.0/24"]  # l'ultima è la prima a saltare se il tempo finisce
    assert all(not n.startswith("net:") for n in scarica.read_list())


def test_le_subnet_seguono_l_ordine_delle_righe_net():
    import sys
    from types import SimpleNamespace
    sys.path.insert(0, str(ROOT / "tools/importer"))
    import scarica
    from netcluster import Network
    ips = {"a.it": "10.0.2.1", "b.it": "10.0.1.1", "c.it": "10.0.2.2"}
    sources = {h[0]: SimpleNamespace(base=f"https://{h}", regional=False) for h in ips}
    nets = ["10.0.1.0/24", "10.0.2.0/24"]
    assert scarica.expand(["z"], nets, sources, Network(ips.get)) == ["z", "b", "a", "c"]
