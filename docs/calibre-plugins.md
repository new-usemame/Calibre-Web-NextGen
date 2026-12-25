# Calibre plugins: conversion formats and ACSM tickets

This page covers what happens after you install Calibre plugins with `CWA_CALIBRE_USER_PLUGINS=true`. The install steps are in the README under [Calibre plugins (DeDRM and others)](../README.md#calibre-plugins-dedrm-and-others).

## Conversion formats in the book editor

The book editor's conversion choices come from the active input and output plugins of the configured Calibre install. A KFX input plugin, for example, makes KFX books eligible as conversion sources. A KFX output choice appears only when Calibre reports an installed output plugin that can write KFX. Plugins aren't bundled, and a separate comic or KPF workflow doesn't by itself add an `ebook-convert` output format.

The capability check follows the same `CWA_CALIBRE_USER_PLUGINS` setting as conversion jobs and refreshes at least once a minute. If the local capability probe is unavailable or invalid, the editor hides Calibre conversion choices. Directory-only OEB output is excluded, because book conversion stores one file. The separate EPUB-to-KEPUB option stays available when `kepubify` is configured.

## ACSM tickets

ACSM tickets go through Calibre's import hooks before ordinary book processing. Set up the plugin's account authorization first: installing its zip alone can't authorize fulfillment.

- With Auto-Convert off, the fulfilled EPUB or PDF is imported as returned. With it on, conversion applies to that resulting book, and a failed optional conversion keeps the fulfilled book.
- If the ACSM plugin is missing or fails, the original ticket is kept in the failed-books folder and no raw ACSM format is added to the library.
- Receipts for successful sources prevent duplicate imports and repeated fulfillment after completion.

## When the ticket comes back unchanged

If the ingest log says no Calibre import plugin turned the ticket into a book, the ticket reached the import hooks and came back as it went in. Check these in order:

1. **The plugin is registered, not only copied.** The container log should show `Registered Calibre plugin` for it. A zip added after the first batch registered needs the `calibre-customize -a` command from the README.
2. **The ACSM plugin is authorized.** Without authorization it returns the ticket unchanged. Authorize ACSM Input in Calibre desktop with a ByteBooks ID, copy its `plugins/ACSMInput/` folder into the container's `plugins/` folder, and restart. See [Moving from DeACSM to ACSM Input](#moving-from-deacsm-to-acsm-input).
3. **DeDRM has the key from that authorization.** Without it DeDRM reports "Wrong key" and does not decrypt the book. Add the authorization's key to DeDRM's configuration in Calibre desktop and copy `dedrm.json` across as well.

@sgreadly confirmed this setup end to end with DeACSM 0.0.16 and DeDRM 7.2.1 on a Raspberry Pi 5 (#1228).

## Moving from DeACSM to ACSM Input

The DeACSM plugin is now called ACSM Input. According to [its README](https://github.com/Leseratte10/acsm-calibre-plugin#important-news), Adobe Digital Editions and plugin versions before 0.1.1 stop working after June 2027, and new authorizations already need 0.1.1 or newer.

To sign in with an account you need a **ByteBooks ID**. This is not a separate number: it is the email address and password you register at [dtsbytebooks.com](https://dtsbytebooks.com/register). If you have an Adobe ID, tick **I have an existing Adobe account to migrate** while registering, so your existing licenses move over.

The plugin can also still authorize anonymously, without any account. The steps below are for a ByteBooks ID.

A loan or purchase already fulfilled with your old authorization may fail under the new one with `E_LIC_ALREADY_FULFILLED_BY_ANOTHER_USER`. Books already in your library aren't affected. Test with a ticket that has never been fulfilled.

In the commands below, replace `/path/to/config` with the host folder mounted at `/config`, and `calibre-web` with your container name. If your container runs as an explicitly configured non-root user, replace `abc` too.

### 1. Back up

On the Docker host:

```sh
tar -C /path/to/config/.config -czf ~/calibre-config-before-acsm-input.tar.gz calibre
```

Also back up your desktop Calibre configuration folder: `~/Library/Preferences/calibre` (macOS), `~/.config/calibre` (Linux) or `%APPDATA%\calibre` (Windows). Both backups contain keys and account data, so keep them private.

### 2. Authorize in desktop Calibre

1. Remove DeACSM under **Preferences > Plugins**, then use **Load plugin from file** to add the ACSM Input zip from its [releases page](https://github.com/Leseratte10/acsm-calibre-plugin/releases). Restart Calibre.
2. Customize ACSM Input and sign in with your ByteBooks email address and password.
3. Use **Export account encryption key**, then import the `.der` file into DeDRM under **Adobe Digital Editions ebooks**. Keep your existing keys.
4. Add a new `.acsm` file and check that the book opens.

### 3. Copy to the server

Copy these to the Docker host:

- the `plugins/ACSMInput/` folder from your desktop configuration, into `/path/to/config/.config/calibre/plugins/`
- the ACSM Input zip, into `/path/to/config/`
- your desktop `plugins/dedrm.json`, to `~/dedrm-desktop.json`

Don't overwrite the server's `dedrm.json`. This adds the ByteBooks key to it and keeps the keys already there:

```sh
CONFIG=/path/to/config python3 - <<'EOF'
import json, os
server_path = os.environ['CONFIG'] + '/.config/calibre/plugins/dedrm.json'
with open(server_path) as f:
    server = json.load(f)
with open(os.path.expanduser('~/dedrm-desktop.json')) as f:
    desktop = json.load(f)
new = {k: v for k, v in desktop.get('adeptkeys', {}).items() if k.startswith('bytebooks_')}
server.setdefault('adeptkeys', {}).update(new)
with open(server_path, 'w') as f:
    json.dump(server, f, indent=2)
print('added:', list(new))
EOF
```

If the list is empty, check the key import in step 2 before continuing.

### 4. Swap the plugin

```sh
run() {
  docker exec -u abc -e HOME=/config -e CALIBRE_CONFIG_DIRECTORY=/config/.config/calibre \
    calibre-web /opt/calibre/calibre-customize "$@"
}
run -r DeACSM
run -a /config/ACSM_Input_v0.1.1.zip
docker restart calibre-web
run -l
```

The list should show `ACSM Input` and no `DeACSM`. Ingest a new `.acsm` file to confirm fulfillment and decryption, then delete `~/dedrm-desktop.json` and the zip in `/path/to/config/`.

### Rolling back

```sh
docker stop calibre-web
mv /path/to/config/.config/calibre /path/to/config/.config/calibre.failed
tar -C /path/to/config/.config -xzf ~/calibre-config-before-acsm-input.tar.gz
docker start calibre-web
```

This restores the plugins, keys and authorization as they were. It doesn't undo anything recorded by ByteBooks, and it won't extend the June 2027 cut-off. DeACSM 0.0.16 can also fail with `Error detecting the version of libcrypto` on newer OpenSSL releases ([upstream report](https://github.com/Leseratte10/acsm-calibre-plugin/issues/191)).

@sgreadly moved a Raspberry Pi 5 to ACSM Input 0.1.1, keeping DeDRM 7.2.1, using a Mac for authorization (#3126).

## Recovering a failed ACSM import

Before import, the fulfilled book is stored under `processed_books/acsm_fulfilled/<ticket SHA-256>/` with its original ticket basename and a manifest that binds the ticket to the book bytes.

If import fails, the original ticket and the fulfilled book stay there. A retry uses the validated book without spending the ticket again. The recovery entry is removed only after a confirmed library import.

An interrupted or damaged entry stops automatic fulfillment and prints its path for manual recovery. Keep those files, inspect the downloaded EPUB or PDF, and import that book directly if needed. Don't delete a recovery entry just to retry a ticket that has already been consumed.
