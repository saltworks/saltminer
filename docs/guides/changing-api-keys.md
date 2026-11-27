# Replacing the Default API Keys

Every SaltMiner component talks to the Data API (`api`, port 5000) using an API key.
Out of the box those keys are well-known placeholder values (`adminsecret`, `agentsecret`,
and so on). **Replace them before you expose a SaltMiner install to anyone.** Anyone who
knows the defaults can call the Data API with that key's role, Admin included.

The Data API holds the master list of keys, and each key maps to one role. Every other
component holds a copy of the key it uses. Changing a key therefore means changing it in
**two places**: the Data API's list, and every client config that sends that key.

## 1. Generate new keys

You need one new key for each of the six roles below.

We suggest UUIDs. Any key works if it is long and random enough to be unguessable, for
example 32 or more random characters. Use a different key for each role, never the same
key twice.

```bash
# One UUID per line, six keys
for i in $(seq 6); do uuidgen; done
# or, without uuidgen:
for i in $(seq 6); do cat /proc/sys/kernel/random/uuid; done
```

Write down which key goes with which role before you start editing. You'll need it for
the rest of this guide:

| Role | Old default key | New key |
|---|---|---|
| `Admin` | `adminsecret` | |
| `Agent` | `agentsecret` | |
| `Manager` | `managersecret` | |
| `Pentester` | `pentestsecret` | |
| `JobManager` | `jobmanagersecret` | |
| `ServiceManager` | `servicemanagersecret` | |

Treat the new keys like passwords. Keep them in your password manager or secrets store,
not in tickets or chat.

## 2. Find the config files

The default config path is **`/opt/saltworks/saltminer/config`**. If your install uses a
different location, check the `SALTMINER_CONFIG_PATH` environment variable or the
`APP_ROOT` value in your compose `.env`. Below, `[config path]` means that directory.

Each component has its own subfolder:

| Component | File |
|---|---|
| Data API | `[config path]/api/appsettings.json` |
| UI API | `[config path]/ui-api/appsettings.json` |
| Job Manager | `[config path]/jobmanager/appsettings.json` |
| Service Manager | `[config path]/servicemanager/appsettings.json` |
| Manager | `[config path]/manager/appsettings.json` |
| Sync Agent | `[config path]/agent/appsettings.json` |
| Python | `[config path]/python/SMv3.json` |
| Python | `[config path]/python/DataClient.json` |

Edit `appsettings.json`, **not** `appsettings-default.json`. The default file ships with
the application and is only copied to `appsettings.json` on first start, when no
`appsettings.json` exists yet. If an `appsettings.json` is missing, start the component
once to create it, or copy it from the component's `appsettings-default.json`.

Back up the config directory before editing:

```bash
cp -a /opt/saltworks/saltminer/config /opt/saltworks/saltminer/config.bak-$(date +%Y%m%d)
```

## 3. Update the Data API key list

Edit `[config path]/api/appsettings.json`. Under `ApiConfig`, replace each key in
`ApiKeys` with its new value. Change only the left side; the right side is the role name
and must stay exactly as it is (role names are case sensitive).

```json
"ApiConfig": {
  ...
  "ApiKeys": {
    "<new Admin key>": "Admin",
    "<new Agent key>": "Agent",
    "<new Manager key>": "Manager",
    "<new Pentester key>": "Pentester",
    "<new JobManager key>": "JobManager",
    "<new ServiceManager key>": "ServiceManager",
    "Config": "Disabled"
  },
  ...
}
```

**Add the `"Config": "Disabled"` line exactly as shown, even though the default file
doesn't have one.** Unless the key list contains an entry whose key is the literal word
`Config`, the Data API adds a built-in key, `insecure-change-it`, at startup. That key
has the `Config` role, which can read and write configuration through the Data API. No
SaltMiner component uses that key. The `"Config": "Disabled"` line stops the built-in
key from being added, and `Disabled` is not a real role, so the word `Config` itself
grants no access.

Don't try to replace `insecure-change-it` by mapping your own key to `"Config"`. The
Data API still adds `insecure-change-it` in that case. And don't add
`"insecure-change-it"` to the list yourself: the Data API will fail to start.

Any key not listed here stops working once the Data API restarts, so the old defaults
are gone as soon as you remove them.

## 4. Update each client

In each file below, replace the old default key with the new key for the same role.

| File | Setting | Role whose key goes here | Old default |
|---|---|---|---|
| `[config path]/ui-api/appsettings.json` | `UiApiConfig.DataApiKey` | Pentester | `pentestsecret` |
| `[config path]/jobmanager/appsettings.json` | `JobManagerConfig.DataApiKey` | JobManager | `jobmanagersecret` |
| `[config path]/servicemanager/appsettings.json` | `ServiceManagerConfig.DataApiKey` | ServiceManager | `servicemanagersecret` |
| `[config path]/manager/appsettings.json` | `ManagerConfig.DataApiKey` | Manager | `managersecret` |
| `[config path]/agent/appsettings.json` | `AgentConfig.DataApiKey` | Agent | `agentsecret` |
| `[config path]/python/SMv3.json` | `ApiKey` | Agent | `agentsecret` |
| `[config path]/python/SMv3.json` | `ManagerApiKey` | Manager | `managersecret` |
| `[config path]/python/DataClient.json` | `ApiKey` | Agent | `agentsecret` |
| `[config path]/python/DataClient.json` | `ManagerApiKey` | Manager, if set | *(empty by default)* |

Notes:

- `ManagerApiKey` in `DataClient.json` ships empty and is only needed by Python
  operations that need manager rights. If you filled it in earlier, change it to the new
  Manager key. If it's empty, leave it empty.
- Job Manager hands its own key to the Python report generator for each report run, so
  report generation needs no separate setting.
- The `Admin` key isn't stored in any component config. It's for administrators and
  scripts that call the Data API directly. Update any scripts or tools of yours that use
  `adminsecret`.
- Leave `DataApiKeyHeader` (`Authorization`) unchanged.

### Scripted alternative to steps 3 and 4

Instead of editing each file by hand, you can run the `sed` commands below. They do the
same edits as steps 3 and 4: they swap each default key for its new value in the files
listed above, and add the `"Config": "Disabled"` line to the Data API key list. Take the backup from
step 2 first.

```bash
CONFIG_PATH=/opt/saltworks/saltminer/config

# Paste your new keys here
ADMIN_KEY=''
AGENT_KEY=''
MANAGER_KEY=''
PENTEST_KEY=''
JOBMANAGER_KEY=''
SERVICEMANAGER_KEY=''

# Data API key list. The Admin line also gets the "Config": "Disabled" line after it.
sed -i \
  -e "s|\"adminsecret\": \"Admin\",|\"$ADMIN_KEY\": \"Admin\",\n      \"Config\": \"Disabled\",|" \
  -e "s|\"agentsecret\"|\"$AGENT_KEY\"|" \
  -e "s|\"managersecret\"|\"$MANAGER_KEY\"|" \
  -e "s|\"pentestsecret\"|\"$PENTEST_KEY\"|" \
  -e "s|\"jobmanagersecret\"|\"$JOBMANAGER_KEY\"|" \
  -e "s|\"servicemanagersecret\"|\"$SERVICEMANAGER_KEY\"|" \
  "$CONFIG_PATH/api/appsettings.json"

# Clients
sed -i "s|\"pentestsecret\"|\"$PENTEST_KEY\"|"               "$CONFIG_PATH/ui-api/appsettings.json"
sed -i "s|\"jobmanagersecret\"|\"$JOBMANAGER_KEY\"|"         "$CONFIG_PATH/jobmanager/appsettings.json"
sed -i "s|\"servicemanagersecret\"|\"$SERVICEMANAGER_KEY\"|" "$CONFIG_PATH/servicemanager/appsettings.json"
sed -i "s|\"managersecret\"|\"$MANAGER_KEY\"|"               "$CONFIG_PATH/manager/appsettings.json"
sed -i "s|\"agentsecret\"|\"$AGENT_KEY\"|"                   "$CONFIG_PATH/agent/appsettings.json"
sed -i -e "s|\"agentsecret\"|\"$AGENT_KEY\"|" \
       -e "s|\"managersecret\"|\"$MANAGER_KEY\"|"            "$CONFIG_PATH/python/SMv3.json"
sed -i "s|\"agentsecret\"|\"$AGENT_KEY\"|"                   "$CONFIG_PATH/python/DataClient.json"
```

Before you run it:

- **Fill in all six keys.** An empty variable writes an empty key into the file.
- **Run it as the account that owns the config files.** `sed -i` writes a new copy of
  each file, so running it as another user can leave files that SaltMiner can't read.
- **Use keys made of letters, digits and hyphens**, as UUIDs are. A key containing `|`,
  `&`, `\` or `"` breaks the commands or corrupts the JSON. Edit by hand for those keys.
- **Run it once.** Each command matches only the old default value, so a second run
  changes nothing. Files where a default was already changed by hand are skipped, so check
  those yourself.
- The search patterns include the surrounding quotes (`"managersecret"`). Without them,
  the Manager pattern would also match inside `jobmanagersecret` and
  `servicemanagersecret`.
- If your Data API key list already has a `"Config"` entry, remove the
  `\n      \"Config\": \"Disabled\",` part of the first command so you don't add a
  second one.

Then run the check below and look over
`[config path]/api/appsettings.json` to confirm the key list is still valid JSON.

To check that no defaults are left, search the config directory:

```bash
grep -rnE "adminsecret|agentsecret|managersecret|pentestsecret|jobmanagersecret|servicemanagersecret|insecure-change-it" \
  /opt/saltworks/saltminer/config --include=*.json
```

No output means every default is gone. Ignore matches in backup copies or
`appsettings-default.json` files.

## 5. Restart and verify

Components read their keys only at startup. Take the whole stack down and bring it back
up from the directory that holds your `docker-compose.yml`. Restarting containers one at
a time can leave a component running with an old key, talking to a Data API that already
uses the new ones.

```bash
docker compose down
docker compose up -d
```

Don't add `-v` to `down`. That deletes the stack's named volumes. The config files live
on the host under `[config path]` and are not affected either way. On a Podman install,
use `podman-compose` or your equivalent.

Then check:

1. **Old keys are rejected.** This call needs the Admin role and changes nothing (it
   only encrypts the word `test` and returns it). With the old key it should return `401`:
   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer adminsecret" http://<api-host>:5000/utility/encrypt/test
   ```
   Don't use `/utility/version` for this check. It answers without a valid key, so it
   proves nothing about authentication.
2. **New keys are accepted.** The same call with the new Admin key should return `200`,
   or at least not `401`. A `500` means the key was accepted but the Data API has no
   encryption key configured, which is fine for this check.
3. **Clients connect.** Check the logs of `ui-api`, `sm-services` and `jobmanager` for
   authentication errors (`401`), and confirm that the UI loads data and a sync or job
   run completes.

A component still sending an old key gets `401` from the Data API. Check that
component's config against the table in step 4 for a typo or a missed file.
