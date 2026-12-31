# SPDX-License-Identifier: GPL-3.0-or-later
"""Reconcile the mounted book sources with the ordinary acquisition tables."""
import logging
import os
from pathlib import Path
import re
import uuid

import yaml

from ...config_sql import _read_secret_file
from . import admission, catalog, clients, newznab, runtime, shelfmark

CONFIGURATORS = {'opds': catalog.connection_config, 'shelfmark': shelfmark.connection_config,
    'newznab': newznab.connection_config,
    **{kind: (lambda value, kind=kind: clients.connection_config(kind, value)) for kind in clients.CLIENT_KINDS}}


def _identifier(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'cwng:book-source:' + name))


def _field(key):
    # Never interpolate a YAML value, URL, parser message or exception.
    return key if isinstance(key, str) and re.fullmatch('[a-zA-Z_][a-zA-Z_0-9-]{0,63}', key) else 'field'


def _source(entry, identifiers):
    """Return validated repository arguments or a safe field name."""
    value = dict(entry)
    identifier = identifiers[value.pop('id')]
    label = value.pop('name', None)
    if not isinstance(label, str) or not label.strip() or len(label) > 200:
        return 'name'
    adapter = value.pop('type', None)
    if not isinstance(adapter, str) or adapter not in CONFIGURATORS:
        return 'type'
    enabled = value.pop('enabled', True)
    if not isinstance(enabled, bool):
        return 'enabled'
    if 'private_network' in value:
        if 'allow_private_network' in value:
            return 'private_network'
        value['allow_private_network'] = value.pop('private_network')
    for key in ('allow_private_network', 'allow_mobi'):
        if key in value and not isinstance(value[key], bool):
            return key
    if 'secret_file' in value:
        path = value.pop('secret_file')
        if 'secret' in value or not isinstance(path, str) or not Path(path).is_file():
            return 'secret_file'
        value['secret'] = _read_secret_file(path)
        if not value['secret']:
            return 'secret_file'
    for key in ('secret', 'username', 'auth_kind', 'endpoint'):
        if key in value and not isinstance(value[key], str):
            return key
    if adapter in clients.CLIENT_KINDS:
        for key in ('category', 'remote_path', 'local_path'):
            if not isinstance(value.get(key), str):
                return key
    if adapter == 'newznab':
        if not isinstance(value.get('category'), str):
            return 'category'
        client = value.get('client_id')
        if not isinstance(client, str):
            return 'client_id'
        value['client_id'] = identifiers.get(client, client)
        if not re.fullmatch(r'[0-9a-f-]{36}', value['client_id']):
            return 'client_id'
    try:
        validated = CONFIGURATORS[adapter](value)
    except ValueError as error:
        fields = {'endpoint', 'auth_kind', 'secret', 'username', 'credential_origins',
                  'private_origins', 'private_networks', 'allow_private_network', 'allow_mobi'}
        if adapter in clients.CLIENT_KINDS:
            fields.update(('category', 'remote_path', 'local_path'))
        if adapter == 'newznab':
            fields.update(('category', 'client_id', 'preset', 'download_origins', 'tracker_origins'))
        for key in value:
            if key not in fields:
                return _field(key)
        code = getattr(error, 'code', str(error))
        if 'authentication' in code:
            return 'auth_kind / username / secret'
        if 'network' in code:
            return ' / '.join(key for key in value if key in (
                'private_networks', 'private_origins', 'credential_origins', 'download_origins',
                'tracker_origins')) or 'private_network'
        if code == 'invalid_path_mapping':
            return 'remote_path / local_path'
        if code == 'invalid_url':
            return 'endpoint'
        if adapter == 'newznab' and 'preset' in value:
            return 'endpoint / category / preset'
        return 'endpoint / category' if 'category' in fields else 'endpoint'
    return dict(identifier=identifier, label=label, adapter=adapter, config=validated, enabled=enabled)


def apply_book_sources(database, config):
    warnings = []
    config._book_sources = {'file_warnings': warnings}

    def warn(field):
        line = 'BOOK_SOURCES_FILE: ' + field
        logging.getLogger(__name__).warning('%s', line)
        warnings.append(line)

    try:
        path = Path(os.environ['BOOK_SOURCES_FILE'])
        if not path.is_file():
            return warn('file')
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not data:
            return warn('YAML / JSON')
        for key in data:
            if key not in ('enabled', 'sources'):
                return warn(_field(key))
        if 'sources' in data and not isinstance(data['sources'], list):
            return warn('sources')
        if 'enabled' in data:
            if not isinstance(data['enabled'], bool):
                return warn('enabled')
            config._book_sources['enabled_managed'] = True
            if data['enabled'] and admission.instance_state(database)['migration_status'] != 'ready':
                return warn('enabled')
            if config.config_acquisition_enabled != data['enabled']:
                config.config_acquisition_enabled = data['enabled']
                config.save()
                if data['enabled'] and not any(row['access'] for row in admission.account_grants(database)):
                    admission.grant_admins(database)
        if 'sources' not in data:
            return
        identifiers = {}
        entries = {}
        for index, entry in enumerate(data['sources'], 1):
            name = entry.get('id') if isinstance(entry, dict) else None
            if not isinstance(name, str) or not name.strip() or name in identifiers:
                warn(f'sources[{index}].id')
                if isinstance(name, str):
                    entries.pop(name, None)
                continue
            identifiers[name] = _identifier(name)
            entries[name] = (index, entry)
        sources = []
        for index, entry in entries.values():
            try:
                source = _source(entry, identifiers)
            except Exception:
                source = 'config'
            if isinstance(source, str):
                warn(f'sources[{index}].{source}')
            else:
                sources.append((index, source))
        if not sources and (warnings or not admission.has_connections(database)):
            return
        # Clients must exist before validating an indexer's client_id.
        with runtime.open_repository(database, restore_from_file=bool(sources)) as repo:
            invalid = bool(warnings)
            sources.sort(key=lambda pair: pair[1]['adapter'] == 'newznab')
            for index, source in sources:
                try:
                    if source['adapter'] == 'newznab' and not any(
                            row.id == source['config']['client_id'] and row.adapter in clients.CLIENT_KINDS
                            for row in repo.list_connections(include_disabled=True)):
                        invalid = True
                        warn(f'sources[{index}].client_id')
                    elif not repo.apply_file_connection(**source):
                        warn(f'sources[{index}].config (requests in progress, retrying at next start)')
                except Exception:
                    invalid = True
                    warn(f'sources[{index}].config')
            if not invalid:
                repo.release_file_connections(list(identifiers.values()))
    except yaml.YAMLError as error:
        mark = getattr(error, 'problem_mark', None)
        warn(f'YAML / JSON line {mark.line + 1}' if mark else 'YAML / JSON')
    except Exception:
        warn('file')
