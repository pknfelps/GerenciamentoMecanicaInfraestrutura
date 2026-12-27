import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

POSTMAN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(POSTMAN))
from contract_lock import load_locked_contract


class ContractLockTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        base = Path(self.directory.name)
        self.root = base / 'postman'
        self.root.mkdir()
        shutil.copytree(POSTMAN.parent / 'contracts/release-candidate', base / 'contracts/release-candidate')
        shutil.copytree(POSTMAN / 'contracts', self.root / 'contracts')
        shutil.copyfile(POSTMAN / 'contract-lock.hom-2026-12-22.json', self.root / 'contract-lock.hom-2026-12-22.json')
        self.lock = json.loads((POSTMAN / 'contract-lock.json').read_bytes())
        self.api = base / 'contracts/release-candidate/openapi.json'

    def test_real_candidate_and_historical_acceptance_are_distinct(self):
        api = load_locked_contract(self.root, self.lock)
        self.assertEqual(api['info']['version'], self.lock['release']['version'])
        self.assertEqual(api['x-release-status'], 'candidate')
        self.assertEqual(self.lock['hom_execution']['status'], 'accepted-historical')
        self.assertFalse(self.lock['hom_execution']['candidate_deployment_validated'])

    def test_tampered_candidate_rejected(self):
        self.api.write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Snapshot do contrato divergente'):
            load_locked_contract(self.root, self.lock)

    def test_tampered_manifest_rejected(self):
        (self.api.parent / 'manifest.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Manifesto do pacote divergente'):
            load_locked_contract(self.root, self.lock)

    def test_source_revision_drift_rejected(self):
        self.lock['contract']['sources']['auth']['commit'] = 'f' * 40
        with self.assertRaisesRegex(ValueError, 'Fontes do lock divergentes'):
            load_locked_contract(self.root, self.lock)

    def test_tampered_preserved_source_rejected(self):
        (self.api.parent / 'sources/auth/openapi.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Contrato de origem divergente: auth'):
            load_locked_contract(self.root, self.lock)

    def test_candidate_version_drift_rejected(self):
        self.lock['release']['version'] = 'wrong-version'
        with self.assertRaisesRegex(ValueError, 'Versão do contrato/pacote divergente'):
            load_locked_contract(self.root, self.lock)

    def test_route_map_revision_drift_rejected(self):
        self.lock['route_map_revision'] = 'f' * 40
        with self.assertRaisesRegex(ValueError, 'Revisão do mapa divergente'):
            load_locked_contract(self.root, self.lock)

    def test_tampered_archived_map_rejected(self):
        (self.api.parent / 'public-routes.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Mapa arquivado divergente'):
            load_locked_contract(self.root, self.lock)

    def test_tampered_historical_lock_rejected(self):
        (self.root / self.lock['hom_execution']['contract_lock_path']).write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Lock histórico divergente'):
            load_locked_contract(self.root, self.lock)

    def test_tampered_historical_contract_rejected(self):
        (self.root / 'contracts/hom-validation.openapi.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'Contrato histórico divergente'):
            load_locked_contract(self.root, self.lock)

    def test_historical_proof_cannot_claim_current_deployment(self):
        self.lock['hom_execution']['candidate_deployment_validated'] = True
        with self.assertRaisesRegex(ValueError, 'não comprova implantação'):
            load_locked_contract(self.root, self.lock)

    def test_repository_and_full_revision_required(self):
        for field, value in [('repository', 'pknfelps/Other'), ('revision', '7cc6961')]:
            with self.subTest(field=field):
                lock = copy.deepcopy(self.lock)
                lock['release'][field] = value
                with self.assertRaises(ValueError):
                    load_locked_contract(self.root, lock)

    def test_missing_release_binding_rejected(self):
        self.lock['release'] = None
        with self.assertRaisesRegex(ValueError, 'Vínculo ao pacote da entrega ausente'):
            load_locked_contract(self.root, self.lock)

    def test_changed_openapi_source_metadata_rejected_even_if_file_hash_is_updated(self):
        api = json.loads(self.api.read_bytes())
        api['x-source-revisions']['auth']['revision'] = 'f' * 40
        raw = json.dumps(api).encode()
        self.api.write_bytes(raw)
        self.lock['contract']['sha256'] = hashlib.sha256(raw).hexdigest()
        with self.assertRaisesRegex(ValueError, 'Origem do OpenAPI divergente: auth'):
            load_locked_contract(self.root, self.lock)

    def test_manifest_path_must_stay_in_repository(self):
        self.lock['release']['manifest_path'] = '../../outside.json'
        with self.assertRaisesRegex(ValueError, 'fora do repositório'):
            load_locked_contract(self.root, self.lock)


if __name__ == '__main__':
    unittest.main()
