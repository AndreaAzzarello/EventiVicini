"""Righe `net:<subnet>` dell'elenco del Mac: l'espansione in fonti usa solo il DNS."""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parents[1]))
import scarica  # noqa: E402
from netcluster import Network  # noqa: E402

SUB = "93.56.55.0/24"
DNS = {"a.it": "93.56.55.249", "b.it": "93.56.55.243", "c.it": "10.0.0.1", "d.it": "93.56.55.7", "reg.it": "93.56.55.9"}


def src(host, **kw):
    return SimpleNamespace(base=f"https://{host}", **kw)


SOURCES = {"a": src("a.it"), "b": src("b.it"), "c": src("c.it"), "d": src("d.it"), "morta": src("morta.it"),
           "reg": src("reg.it", regional=True), "gia": src("a.it")}


def net():
    return Network(resolver=DNS.get)


def lista(tmp_path, text):
    p = tmp_path / "mac.txt"
    p.write_text(text, encoding="utf-8")
    return p


def test_read_list_ignora_le_righe_net_e_read_nets_le_legge(tmp_path):
    p = lista(tmp_path, f"# c\nzeta\nalfa # nota\nnet:{SUB}\nnet:{SUB}\n\nzeta\nnet: 10.0.0.0/24\n")
    assert scarica.read_list(p) == ["zeta", "alfa"]
    assert scarica.read_nets(p) == [SUB, "10.0.0.0/24"]


def test_expand_aggiunge_le_fonti_comunali_della_subnet_senza_doppioni():
    out = scarica.expand(["gia"], [SUB], SOURCES, net())
    assert out == ["gia", "a", "b", "d"]  # c fuori subnet, morta non si risolve, reg regionale, gia già nell'elenco


def test_expand_senza_subnet_non_fa_dns_e_only_limita_le_fonti():
    chiamate = []
    assert scarica.expand(["x"], [], SOURCES, Network(resolver=lambda h: chiamate.append(h))) == ["x"] and not chiamate
    solo_a = scarica.expand([], [SUB], SOURCES, net(), only=lambda a: a.base.endswith("a.it"))
    assert solo_a == ["a", "gia"]


def test_resolved_list_unisce_nomi_e_subnet(tmp_path):
    p = lista(tmp_path, f"zeta\nnet:{SUB}\n")
    assert scarica.resolved_list(p, SOURCES, net()) == ["zeta", "a", "b", "d", "gia"]
