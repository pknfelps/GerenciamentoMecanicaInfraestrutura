"""Confere o vínculo do Postman ao pacote OpenAPI e preserva o aceite histórico."""
import hashlib
import json
from pathlib import Path
import re


def require(condition, message):
    if not condition:
        raise ValueError(message)


def local_file(root, relative):
    path = (root / relative).resolve()
    require(path.is_relative_to(root.parent.resolve()), 'Artefato fora do repositório.')
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_locked_contract(root, lock):
    root = Path(root)
    contract = lock['contract']
    release = lock['release']
    require(isinstance(release, dict), 'Vínculo ao pacote da entrega ausente.')
    require(release['repository'] == 'pknfelps/GerenciamentoMecanicaInfraestrutura',
            'Repositório do pacote divergente.')
    require(re.fullmatch(r'[0-9a-f]{40}', release['revision']) is not None,
            'Revisão completa do pacote obrigatória.')
    manifest_path = local_file(root, release['manifest_path'])
    require(digest(manifest_path) == release['manifest_sha256'], 'Manifesto do pacote divergente.')
    manifest = json.loads(manifest_path.read_bytes())
    api_path = local_file(root, contract['path'])
    require(api_path == manifest_path.parent / 'openapi.json', 'Contrato fora do pacote selecionado.')
    require(digest(api_path) == contract['sha256'], 'Snapshot do contrato divergente.')
    api = json.loads(api_path.read_bytes())
    require(manifest['schemaVersion'] == 1, 'Versão de manifesto não suportada.')
    require(contract['status'] == release['status'] == manifest['status'] == api['x-release-status'] == 'candidate',
            'Estado do contrato/pacote divergente.')
    require(contract['version'] == release['version'] == manifest['version'] == api['info']['version'],
            'Versão do contrato/pacote divergente.')
    require(lock['route_map_revision'] == manifest['routeMap']['revision'] and
            lock['route_map_sha256'] == manifest['routeMap']['sha256'], 'Revisão do mapa divergente.')
    map_path = local_file(manifest_path.parent, manifest['routeMap']['file'])
    require(digest(map_path) == lock['route_map_sha256'], 'Mapa arquivado divergente.')
    expected = {name: {'commit': source['revision'], 'repository': source['repository'], 'sha256': source['sha256']}
                for name, source in manifest['sources'].items()}
    require(contract['sources'] == expected, 'Fontes do lock divergentes do manifesto.')
    require(api['x-source-revisions'].keys() == expected.keys(), 'Fontes do OpenAPI divergentes.')
    for name, source in manifest['sources'].items():
        require(re.fullmatch(r'[0-9a-f]{40}', source['revision']) is not None,
                f'Revisão completa da fonte obrigatória: {name}')
        preserved = local_file(manifest_path.parent, source['file'])
        require(digest(preserved) == source['sha256'], f'Contrato de origem divergente: {name}')
        metadata = api['x-source-revisions'][name]
        require(all(metadata[field] == source[field] for field in ('repository', 'revision', 'sha256')),
                f'Origem do OpenAPI divergente: {name}')
    historical = lock['hom_execution']
    require(historical['status'] == 'accepted-historical', 'Aceite histórico não identificado.')
    archive = local_file(root, historical['contract_lock_path'])
    require(digest(archive) == historical['contract_lock_sha256'], 'Lock histórico divergente.')
    old_lock = json.loads(archive.read_bytes())
    old_api = local_file(root, old_lock['contract']['path'])
    require(digest(old_api) == old_lock['contract']['sha256'] == historical['contract_sha256'],
            'Contrato histórico divergente.')
    require(old_lock['contract']['status'] == 'preliminary-hom' and
            historical['candidate_deployment_validated'] is False,
            'Aceite histórico não comprova implantação do candidato.')
    return api
