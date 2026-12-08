# TLS certificates for sm-nginx

The `sm-nginx` container terminates HTTPS for SaltMiner. It reads its certificate
and private key from the nginx config directory on the host:

```
${APP_ROOT}/saltminer/config/nginx/saltminer.crt
${APP_ROOT}/saltminer/config/nginx/saltminer.key
```

(`/opt/saltworks/saltminer/config/nginx/` inside the container.)

## What happens at startup

On every start, the entrypoint checks that directory and picks one of these paths:

| What is in the directory | What sm-nginx does |
|---|---|
| Your own `saltminer.crt` and `saltminer.key`, matching | Uses them unchanged. |
| Neither file | Generates a **per-instance** self-signed certificate and key. |
| A certificate it generated earlier | Reuses it; regenerates it when it is within 30 days of expiry. |
| The shared default pair shipped with earlier releases | Replaces it with a per-instance pair and logs a warning (see below). |
| Only one of the two files, or a cert and key that don't match | Refuses to start and says which problem it found. |
| A passphrase-protected key | Refuses to start; nginx cannot load encrypted keys unattended. |

Your own certificate is never overwritten. If it is expired or expires within 30 days,
sm-nginx still starts and logs a warning.

No private key ships in the image or in the repository.

## Generated certificates

The generated certificate is meant to get a new install running. It is:

- EC P-256, valid for 825 days, marked for server authentication only.
- Named from `SM_PUBLIC_HOSTNAME` in `.env`: a comma-separated list of the hostnames
  and IP addresses users browse to. The first entry is the CN; every entry becomes a
  SAN. `localhost` and `127.0.0.1` are always added.

  ```dotenv
  SM_PUBLIC_HOSTNAME=saltminer,saltminer.corp.local,10.0.4.20
  ```

- Logged with its SHA-256 fingerprint at creation and on each start, so users can
  check the browser warning against it:

  ```sh
  docker logs sm-nginx 2>&1 | grep -i fingerprint
  ```

If `SM_PUBLIC_HOSTNAME` is empty, the certificate only names the container's own
hostname and `localhost`, which browsers will not match. sm-nginx still starts and logs a
warning.

`SM_PUBLIC_HOSTNAME` is only read when a certificate is generated. To apply a change,
delete the generated pair and restart:

```sh
rm ${APP_ROOT}/saltminer/config/nginx/saltminer.{crt,key}
docker restart sm-nginx
```

The nginx config directory must be a persistent mount (it is in the shipped
`docker-compose.yml`). Without it, a new certificate is generated on every restart and
users see the browser warning again each time.

## Using your own certificate (recommended for production)

1. Get a certificate from your CA whose SANs cover the hostnames users browse to.
   Include intermediate certificates in `saltminer.crt`, server certificate first.
2. Save the unencrypted PEM private key as `saltminer.key`.
3. Copy both into `${APP_ROOT}/saltminer/config/nginx/`, replacing any generated pair.
4. Restart: `docker restart sm-nginx`. The log line
   `Using customer-supplied certificate (<fingerprint>)` confirms it was picked up.

To go back to a generated certificate, delete both files and restart.

## Upgrading from releases that shipped a default certificate

Releases before this change seeded every install with the same `saltminer.crt` and
`saltminer.key`. That private key was published in the repository and the image, so it
gives no protection to anyone who still uses it.

On upgrade, sm-nginx recognises that pair and replaces it with a per-instance one.
Afterwards:

- Users see a new browser warning for the new certificate. Check its fingerprint
  against the `docker logs sm-nginx` output.
- Anything that pinned or explicitly trusted the old certificate (reverse proxies,
  scripts, API clients, OS trust stores) must trust the new one, or better, switch to a
  CA-issued certificate.

Installs that already use their own certificate are not affected.
