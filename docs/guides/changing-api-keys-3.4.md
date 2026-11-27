# Replacing the Default API Keys — SaltMiner 3.4

This guide is for **SaltMiner 3.4**. Later versions use different config file names and
locations; use the guide for your version.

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

The default config path is **`/etc/saltworks`**. Below, `[config path]` means that
directory. In 3.4 the .NET components keep their config under `saltminer-3.0.0` and the
Python services under `saltminer-2.5.0`. Those folder names are fixed and don't follow
the release number.

| Component | File |
|---|---|
| Data API | `[config path]/saltminer-3.0.0/api/appsettings.json` |
| UI API | `[config path]/saltminer-3.0.0/ui-api/appsettings.json` |
| Job Manager | `[config path]/saltminer-3.0.0/jobmanager/JobManagerSettings.json` |
| Service Manager | `[config path]/saltminer-3.0.0/servicemanager/ServiceManagerSettings.json` |
| Manager | `[config path]/saltminer-3.0.0/manager/ManagerSettings.json` |
| Sync Agent | `[config path]/saltminer-3.0.0/agent/AgentSettings.json` |
| Python | `[config path]/saltminer-2.5.0/SMv3.json` |

These are the paths the 3.4 installer and container images use. Each component also
reads an environment variable that can point it somewhere else, for example
`SALTMINER_API_CONFIG_PATH` for the Data API and `SALTMINER_2_CONFIG_PATH` for Python. In
a container deployment, edit the host files that are mounted at these paths. Changes
made inside a container without a mount are lost when it is recreated.

Back up the config directory before editing:

```bash
sudo cp -a /etc/saltworks /etc/saltworks.bak-$(date +%Y%m%d)
```

## 3. Update the Data API key list

Edit `[config path]/saltminer-3.0.0/api/appsettings.json`. Under `ApiConfig`, replace each
key in `ApiKeys` with its new value. Change only the left side; the right side is the role
name and must stay exactly as it is (role names are case sensitive).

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

### Encrypted values

In 3.4, each .NET component encrypts its own `DataApiKey` the first time it starts and
writes the encrypted form back to its config file. So in most installs the setting looks
like this rather than showing `managersecret`:

```json
"DataApiKey": "ENC: nnbBoPpO+q0rG/iD6Q3MSPcqC+yz4my6FpjMJMrV0kI=",
```

You don't need to encrypt the new key yourself. **Replace the whole value, `ENC:`
prefix included, with the new key in plain text.** The component encrypts it again on
its next start and rewrites the file. For that to work, the file must be writable by the
account the component runs as. Leave `EncryptionKey` and `EncryptionIv` in the same file
unchanged.

The `ENC:` form keeps the key from being read at a glance, but every 3.4 install ships
with the same encryption keys. Treat the config files as secret either way, and limit
read access to the accounts that run SaltMiner.

### Which key goes where

In each file below, set the setting to the new key for the role shown.

| File | Setting | Role whose key goes here | Shipped value |
|---|---|---|---|
| `[config path]/saltminer-3.0.0/ui-api/appsettings.json` | `UiApiConfig.DataApiKey` | Pentester | `pentestsecret`, encrypted |
| `[config path]/saltminer-3.0.0/jobmanager/JobManagerSettings.json` | `JobManagerConfig.DataApiKey` | Pentester | `pentestsecret`, encrypted |
| `[config path]/saltminer-3.0.0/servicemanager/ServiceManagerSettings.json` | `ServiceManagerConfig.DataApiKey` | ServiceManager | `servicemanagersecret`, encrypted |
| `[config path]/saltminer-3.0.0/manager/ManagerSettings.json` | `ManagerConfig.DataApiKey` | Manager | `managersecret`, encrypted |
| `[config path]/saltminer-3.0.0/agent/AgentSettings.json` | `AgentConfig.DataApiKey` | Agent | `agentsecret`, encrypted after first start |
| `[config path]/saltminer-2.5.0/SMv3.json` | `ApiKey` | Agent | `agentsecret` |

Notes:

- **Job Manager uses the Pentester key in 3.4**, not the JobManager key. That is how
  3.4 ships, so keep it. No 3.4 component uses the `JobManager` key, but replace it in
  the Data API list anyway so the old default stops working.
- The Python file `SMv3.json` is not encrypted. Its `ApiKey` holds the key in plain text.
- Other files in the same folders have their own `ApiKey` settings, such as `SCW.json`
  and the files under `Sources`. Those are keys for outside scanners and services, not
  for the Data API. Leave them alone.
- The `Admin` key isn't stored in any component config. It's for administrators and
  scripts that call the Data API directly. Update any scripts or tools of yours that use
  `adminsecret`.
- Leave `DataApiKeyHeader` (`Authorization`) unchanged.

### Scripted alternative to steps 3 and 4

Instead of editing each file by hand, you can run the `sed` commands below. They do the
same edits as steps 3 and 4. In the Data API list they swap each default key for its new
value and add the `"Config": "Disabled"` line. In each client file they replace whatever
`DataApiKey` or `ApiKey` holds, encrypted or not, with the new key. Take the backup from
step 2 first.

```bash
CONFIG_PATH=/etc/saltworks
CFG3="$CONFIG_PATH/saltminer-3.0.0"
CFG2="$CONFIG_PATH/saltminer-2.5.0"

# Paste your new keys here
ADMIN_KEY=''
AGENT_KEY=''
MANAGER_KEY=''
PENTEST_KEY=''
JOBMANAGER_KEY=''
SERVICEMANAGER_KEY=''

# Data API key list. The Admin line also gets the "Config": "Disabled" line after it.
sudo sed -i \
  -e "s|\"adminsecret\": \"Admin\",|\"$ADMIN_KEY\": \"Admin\",\n      \"Config\": \"Disabled\",|" \
  -e "s|\"agentsecret\"|\"$AGENT_KEY\"|" \
  -e "s|\"managersecret\"|\"$MANAGER_KEY\"|" \
  -e "s|\"pentestsecret\"|\"$PENTEST_KEY\"|" \
  -e "s|\"jobmanagersecret\"|\"$JOBMANAGER_KEY\"|" \
  -e "s|\"servicemanagersecret\"|\"$SERVICEMANAGER_KEY\"|" \
  "$CFG3/api/appsettings.json"

# Clients: replace the current value, encrypted or not
sudo sed -i "s|\"DataApiKey\": \"[^\"]*\"|\"DataApiKey\": \"$PENTEST_KEY\"|"        "$CFG3/ui-api/appsettings.json"
sudo sed -i "s|\"DataApiKey\": \"[^\"]*\"|\"DataApiKey\": \"$PENTEST_KEY\"|"        "$CFG3/jobmanager/JobManagerSettings.json"
sudo sed -i "s|\"DataApiKey\": \"[^\"]*\"|\"DataApiKey\": \"$SERVICEMANAGER_KEY\"|" "$CFG3/servicemanager/ServiceManagerSettings.json"
sudo sed -i "s|\"DataApiKey\": \"[^\"]*\"|\"DataApiKey\": \"$MANAGER_KEY\"|"        "$CFG3/manager/ManagerSettings.json"
sudo sed -i "s|\"DataApiKey\": \"[^\"]*\"|\"DataApiKey\": \"$AGENT_KEY\"|"          "$CFG3/agent/AgentSettings.json"
sudo sed -i "s|\"ApiKey\": \"[^\"]*\"|\"ApiKey\": \"$AGENT_KEY\"|"                  "$CFG2/SMv3.json"
```

Before you run it:

- **Fill in all six keys.** An empty variable writes an empty key into the file.
- **Check file ownership afterwards.** `sed -i` writes a new copy of each file. If the
  copy ends up owned by a different account than before, the component can't read it, or
  can't write the encrypted key back on its next start. Compare against the backup with
  `ls -l` and fix with `chown` if needed.
- **Use keys made of letters, digits and hyphens**, as UUIDs are. A key containing `|`,
  `&`, `\` or `"` breaks the commands or corrupts the JSON. Edit by hand for those keys.
- **The Data API part runs once.** It matches only the old default keys, so a second
  run changes nothing there. The client commands can be re-run safely; they just set the
  same key again.
- The Data API search patterns include the surrounding quotes (`"managersecret"`).
  Without them, the Manager pattern would also match inside `jobmanagersecret` and
  `servicemanagersecret`.
- If your Data API key list already has a `"Config"` entry, remove the
  `\n      \"Config\": \"Disabled\",` part of the first command so you don't add a
  second one.

### Check the edits

Before restarting, confirm that the defaults are gone from the Data API list and the
Python file:

```bash
grep -nE "adminsecret|agentsecret|managersecret|pentestsecret|jobmanagersecret|servicemanagersecret" \
  /etc/saltworks/saltminer-3.0.0/api/appsettings.json /etc/saltworks/saltminer-2.5.0/SMv3.json
```

No output means they're gone. Then confirm that each client now holds a new key in plain
text, not an `ENC:` value:

```bash
grep -rn "DataApiKey\"" /etc/saltworks/saltminer-3.0.0 --include=*.json
```

The `grep` for default keys can't see inside `ENC:` values, which is why the client
files are checked this way instead. Also look over
`[config path]/saltminer-3.0.0/api/appsettings.json` to confirm the key list is still
valid JSON.

## 5. Restart and verify

Components read their keys only at startup. Take the whole stack down and bring it back
up from the directory that holds your `docker-compose.yml`. Restarting containers one at
a time can leave a component running with an old key, talking to a Data API that already
uses the new ones.

```bash
docker compose down
docker compose up -d
```

Don't add `-v` to `down`. That deletes the stack's named volumes. On a Podman install,
use `podman-compose` or your equivalent.

On an install without containers, made with the 3.4 installer, stop all four SaltMiner
services, then start them with the Data API first:

```bash
sudo systemctl stop saltminer-job-manager saltminer-service-manager kestrel-saltminer-ui-api kestrel-saltminer-api
sudo systemctl start kestrel-saltminer-api
sudo systemctl start kestrel-saltminer-ui-api saltminer-service-manager saltminer-job-manager
```

Manager, Sync Agent and the Python jobs pick up the new keys on their next run.

Then check:

1. **Old keys are rejected.** This call needs the Admin role and changes nothing (it
   only encrypts the word `test` and returns it). With the old key it should return `401`:
   ```bash
   curl -s -o /dev/null -w "%{http_code}\n" -H "Authorization: Bearer adminsecret" http://<api-host>:5000/utility/encrypt/test
   ```
2. **New keys are accepted.** The same call with the new Admin key should return `200`.
3. **Keys were re-encrypted.** Each `DataApiKey` from step 4 should show an `ENC:` value
   again once its component has started. A key still in plain text means that component
   hasn't started yet, or can't write its config file.
4. **Clients connect.** Check the logs of the UI API, services and Job Manager for
   authentication errors (`401`), and confirm that the UI loads data and a sync or job
   run completes.

A component still sending an old key gets `401` from the Data API. Check that
component's config against the table in step 4 for a typo or a missed file.
