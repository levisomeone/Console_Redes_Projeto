"""Roteiro de testes do vdi-backend (as seis verificações da seção 5.3 do relatório).

Cada teste cria um banco SQLite temporário (VDI_DB_PATH), roda o cenário e
apaga o banco no final; o vdi_lab.db de verdade nunca é tocado.

Rodar, de dentro da pasta vdi-backend:
    python -m unittest discover -s tests -v
"""
import os
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PASTA))

from admission import admit_request, build_vm_name  # noqa: E402
from provisioner import (  # noqa: E402
    PermissionDeniedError,
    mark_instance_deleted,
    mark_provisioning_failed,
    mark_vm_ready,
    prepare_provisioning,
    reconcile_state,
    record_vm_started,
)

IMAGEM = "vdi-base-linux"
PERFIL = "1vcpu-2gb"
UUID = "9fa0ad56-0000-4000-8000-000000000001"


class TesteVDI(unittest.TestCase):
    def setUp(self):
        # Banco temporário com as cotas do init_db.py (aluno1 e aluno2).
        self.pasta = tempfile.mkdtemp(prefix="test_vdi_")
        self.cwd = os.getcwd()
        os.chdir(self.pasta)
        runpy.run_path(str(PASTA / "init_db.py"))
        os.chdir(self.cwd)
        self.env_antigo = os.environ.get("VDI_DB_PATH")
        os.environ["VDI_DB_PATH"] = os.path.join(self.pasta, "vdi_lab.db")

    def tearDown(self):
        if self.env_antigo is None:
            os.environ.pop("VDI_DB_PATH", None)
        else:
            os.environ["VDI_DB_PATH"] = self.env_antigo
        shutil.rmtree(self.pasta, ignore_errors=True)

    def _vm_pronta(self, op_id="op-0001-aaaa", dono="aluno1"):
        self.assertTrue(admit_request(op_id, dono, IMAGEM, PERFIL)["accepted"])
        inst = prepare_provisioning(op_id, actor=dono)
        vm = inst["vm_name"]
        record_vm_started(vm, UUID, actor=dono)
        mark_vm_ready(vm, ip_address="192.168.100.102", actor=dono)
        return vm

    def test_1_admissao_idempotencia_e_cota(self):
        r1 = admit_request("op-0001-aaaa", "aluno1", IMAGEM, PERFIL)
        self.assertTrue(r1["accepted"])
        self.assertFalse(r1["idempotent_replay"])

        r2 = admit_request("op-0001-aaaa", "aluno1", IMAGEM, PERFIL)
        self.assertTrue(r2["idempotent_replay"])

        r3 = admit_request("op-0002-bbbb", "aluno1", IMAGEM, PERFIL)
        self.assertFalse(r3["accepted"])
        self.assertEqual(r3["reason"], "cota_excedida")

    def test_2_provisionamento_start_e_ready(self):
        admit_request("op-0001-aaaa", "aluno1", IMAGEM, PERFIL)
        inst = prepare_provisioning("op-0001-aaaa", actor="aluno1")
        self.assertEqual(inst["state"], "provisioning")
        self.assertEqual(inst["vm_name"], build_vm_name("op-0001-aaaa"))
        self.assertEqual(record_vm_started(inst["vm_name"], UUID, actor="aluno1")["state"], "starting")
        pronta = mark_vm_ready(inst["vm_name"], ip_address="192.168.100.102", actor="aluno1")
        self.assertEqual(pronta["state"], "ready")

    def test_3_autorizacao_bloqueia_outro_aluno(self):
        vm = self._vm_pronta()
        with self.assertRaises(PermissionDeniedError):
            mark_instance_deleted(vm, actor="aluno2")

    def test_4_reconciliacao_de_estado(self):
        vm = self._vm_pronta()
        parada = reconcile_state(set(), actor="teste")
        self.assertEqual([(c["vm_name"], c["new_state"]) for c in parada], [(vm, "stopped")])
        ligada = reconcile_state({vm}, actor="teste")
        self.assertEqual([(c["vm_name"], c["new_state"]) for c in ligada], [(vm, "ready")])

    def test_5_exclusao_pelo_dono_libera_cota(self):
        vm = self._vm_pronta()
        res = mark_instance_deleted(vm, actor="aluno1")
        self.assertEqual(res["reservation_status"], "released")
        self.assertTrue(admit_request("op-0003-cccc", "aluno1", IMAGEM, PERFIL)["accepted"])

    def test_6_falha_de_provisionamento_libera_reserva(self):
        admit_request("op-0001-aaaa", "aluno1", IMAGEM, PERFIL)
        prepare_provisioning("op-0001-aaaa", actor="aluno1")
        res = mark_provisioning_failed("op-0001-aaaa", "clonevm falhou", actor="teste")
        self.assertEqual(res["reservation_status"], "released")
        self.assertTrue(admit_request("op-0002-bbbb", "aluno1", IMAGEM, PERFIL)["accepted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
