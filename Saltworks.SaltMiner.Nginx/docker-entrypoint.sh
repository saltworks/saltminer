#!/bin/sh
# =============================================================================
# SaltMiner nginx entrypoint script
#
# Execution order:
#   1. Seed nginx.conf into the customer dir from image defaults if missing
#   2. Resolve the TLS certificate pair in the customer dir:
#        - customer-supplied pair present and valid  -> use it as-is
#        - no pair present                           -> generate a per-instance
#                                                       self-signed pair
#        - legacy shared default pair (pre-3.6.x)     -> replace with generated
#        - previously generated pair near expiry      -> regenerate
#        - half a pair, or cert/key mismatch          -> fail with a clear error
#   3. Copy nginx.conf, cert and key from the customer dir into /etc/nginx/
#   4. envsubst remaining placeholders in the live nginx.conf
#   5. Validate the config with `nginx -t`, then hand off to nginx as PID 1
#
# No TLS private key ships in the image: every instance gets its own key,
# generated at runtime. Customers replace the generated pair with their own
# certificate (recommended for production) by dropping saltminer.crt and
# saltminer.key into the customer dir and restarting the container.
#
# /etc/nginx/ is never bind mounted so nginx always has its full internal
# directory structure intact.
#
# Customer working directory: /opt/saltworks/saltminer/config
# Nginx config files:         /opt/saltworks/saltminer/config/nginx/
# Image defaults bundle:      /etc/nginx-defaults/
# Nginx live path:            /etc/nginx/
#
# Environment:
#   KIBANA_URL, KIBANA_HOST  Required when nginx.conf still has placeholders.
#   SM_PUBLIC_HOSTNAME       Comma-separated hostname(s)/IP(s) users browse to.
#                            First entry is the CN; all entries become SANs.
#                            Only used when a certificate is generated.
# =============================================================================

set -eu

# Paths are overridable so the script can be exercised by tests outside the
# image. Production deployments should not set these.
DEFAULTS_DIR="${SM_NGINX_DEFAULTS_DIR:-/etc/nginx-defaults}"
CUSTOMER_DIR="${SM_NGINX_CUSTOMER_DIR:-/opt/saltworks/saltminer/config/nginx}"
NGINX_DIR="${SM_NGINX_LIVE_DIR:-/etc/nginx}"
NGINX_BIN="${SM_NGINX_BIN:-nginx}"

CERT_NAME="saltminer.crt"
KEY_NAME="saltminer.key"
# Records the fingerprint of a certificate this script generated, so it can
# tell its own certificates apart from customer-supplied ones.
GENERATED_MARKER=".saltminer-generated-cert"

GENERATED_CERT_DAYS=825
EXPIRY_WARN_SECONDS=2592000   # 30 days

# SHA-256 of the DER public key (SPKI) of the private key that shipped in
# SaltMiner images and repos before per-instance generation. That key is
# public, so any pair using it (cert or key side) is replaced automatically.
LEGACY_SHARED_SPKI_SHA256="b298c9fb5abad708ce8207e61c5c8df687e7d5186bf5ed9023df9b77149eead1"

# -----------------------------------------------------------------------------
# Logging helpers
# Prefix all messages with [entrypoint] for easy log filtering.
# -----------------------------------------------------------------------------
log() {
    echo "[entrypoint] $*"
}

die() {
    echo "[entrypoint] ERROR: $*" >&2
    exit 1
}

# -----------------------------------------------------------------------------
# seed_file <target> <source>
#
# Copies <source> to <target> if <target> is missing or empty.
# -----------------------------------------------------------------------------
seed_file() {
    target="$1"
    source="$2"

    if [ ! -s "$target" ]; then
        if [ ! -f "$source" ]; then
            die "Default file missing from image: $source (broken image build)"
        fi
        log "Seeding $target from image defaults..."
        cp "$source" "$target"
        log "Seeded:  $target"
    else
        log "Present: $target (skipping seed)"
    fi
}

# -----------------------------------------------------------------------------
# deploy_file <source> <target>
#
# Copies a file from the customer directory into the live nginx path on every
# startup, so a restart is all that is needed to pick up customer edits.
# -----------------------------------------------------------------------------
deploy_file() {
    source="$1"
    target="$2"

    log "Deploying $source -> $target"
    cp "$source" "$target"
}

# -----------------------------------------------------------------------------
# Certificate helpers
# -----------------------------------------------------------------------------

# Prints the SHA-256 of a PEM public key (read from stdin) in DER/SPKI form.
# Prints nothing for empty input, so callers can tell "unreadable" apart from
# "different key" (hashing empty input would yield a valid-looking digest).
pubkey_pem_sha256() {
    pem="$(cat)"
    [ -n "$pem" ] || return 0
    printf '%s\n' "$pem" | openssl pkey -pubin -outform DER 2>/dev/null \
        | openssl dgst -sha256 -r | cut -d' ' -f1
}

# Prints the SPKI SHA-256 of a private key file, or nothing if unreadable.
key_spki_sha256() {
    # -passin with an empty passphrase: an encrypted key fails immediately
    # instead of openssl prompting on the terminal and hanging startup.
    openssl pkey -in "$1" -passin pass: -pubout 2>/dev/null </dev/null | pubkey_pem_sha256
}

# Prints the SPKI SHA-256 of a certificate file, or nothing if unreadable.
cert_spki_sha256() {
    openssl x509 -in "$1" -noout -pubkey 2>/dev/null | pubkey_pem_sha256
}

cert_fingerprint() {
    openssl x509 -in "$1" -noout -fingerprint -sha256 | cut -d= -f2
}

# True if the cert in $1 was produced by generate_self_signed (per the marker).
is_generated_cert() {
    marker="$CUSTOMER_DIR/$GENERATED_MARKER"
    [ -s "$marker" ] && [ "$(cat "$marker")" = "$(cert_fingerprint "$1")" ]
}

# The hostname utility is not guaranteed in slim base images; the kernel's
# value is what the container runtime set.
container_hostname() {
    # shellcheck disable=SC3028  # HOSTNAME is set by Docker/Podman, used only as a fallback
    cat /proc/sys/kernel/hostname 2>/dev/null || printf '%s' "${HOSTNAME:-localhost}"
}

# -----------------------------------------------------------------------------
# build_subject_alt_names
#
# Turns SM_PUBLIC_HOSTNAME into an openssl subjectAltName value and sets
# PRIMARY_NAME (the CN). Entries are validated so they cannot inject extra
# openssl arguments or extension syntax.
# -----------------------------------------------------------------------------
build_subject_alt_names() {
    SAN_LIST=""
    PRIMARY_NAME=""

    raw="${SM_PUBLIC_HOSTNAME:-}"
    if [ -z "$raw" ]; then
        log "WARNING: SM_PUBLIC_HOSTNAME is not set. The generated certificate will"
        log "         only name '$(container_hostname)' and localhost, which will not match the"
        log "         address users browse to. Set SM_PUBLIC_HOSTNAME in .env, delete"
        log "         $CERT_NAME and $KEY_NAME from the nginx config dir, and restart."
        raw="$(container_hostname)"
    fi

    # Split on commas without invoking pathname expansion on the entries.
    old_ifs="$IFS"
    IFS=','
    set -f
    for entry in $raw; do
        # Trim surrounding whitespace.
        entry="$(printf '%s' "$entry" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
        [ -z "$entry" ] && continue

        case "$entry" in
            *[!A-Za-z0-9.:*-]*)
                set +f
                IFS="$old_ifs"
                die "SM_PUBLIC_HOSTNAME entry '$entry' contains invalid characters (allowed: letters, digits, '.', '-', ':', '*')"
                ;;
        esac

        if printf '%s' "$entry" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' \
            || printf '%s' "$entry" | grep -q ':'; then
            san="IP:$entry"
        else
            san="DNS:$entry"
        fi

        [ -z "$PRIMARY_NAME" ] && PRIMARY_NAME="$entry"
        SAN_LIST="${SAN_LIST:+$SAN_LIST,}$san"
    done
    set +f
    IFS="$old_ifs"

    [ -n "$PRIMARY_NAME" ] || die "SM_PUBLIC_HOSTNAME produced no usable names"

    # Always reachable locally for health checks and port-forwarded access.
    case ",$SAN_LIST," in *",DNS:localhost,"*) ;; *) SAN_LIST="$SAN_LIST,DNS:localhost" ;; esac
    case ",$SAN_LIST," in *",IP:127.0.0.1,"*) ;; *) SAN_LIST="$SAN_LIST,IP:127.0.0.1" ;; esac
}

# -----------------------------------------------------------------------------
# generate_self_signed
#
# Creates a per-instance EC P-256 self-signed pair in the customer dir.
# Files are written to a temp dir on the same filesystem and moved into
# place, so a crash mid-generation never leaves half a pair behind.
# -----------------------------------------------------------------------------
generate_self_signed() {
    build_subject_alt_names

    work_dir="$(mktemp -d "$CUSTOMER_DIR/.tls-gen.XXXXXX")"
    # shellcheck disable=SC2064  # expand work_dir now, not at trap time
    trap "rm -rf '$work_dir'" EXIT

    log "Generating per-instance self-signed certificate (EC P-256, ${GENERATED_CERT_DAYS} days)"
    log "  CN:  $PRIMARY_NAME"
    log "  SAN: $SAN_LIST"

    (
        umask 077
        openssl req -x509 -nodes \
            -newkey ec -pkeyopt ec_paramgen_curve:P-256 \
            -days "$GENERATED_CERT_DAYS" \
            -subj "/CN=${PRIMARY_NAME}/O=SaltMiner (self-signed)" \
            -addext "subjectAltName=${SAN_LIST}" \
            -addext "basicConstraints=critical,CA:FALSE" \
            -addext "keyUsage=critical,digitalSignature" \
            -addext "extendedKeyUsage=serverAuth" \
            -keyout "$work_dir/$KEY_NAME" \
            -out "$work_dir/$CERT_NAME" 2>"$work_dir/openssl.err"
    ) || {
        cat "$work_dir/openssl.err" >&2
        die "openssl failed to generate the certificate"
    }

    chmod 600 "$work_dir/$KEY_NAME"
    chmod 644 "$work_dir/$CERT_NAME"
    # Key first: if we die between the two moves, the next start sees
    # "key without cert" and fails loudly instead of serving a stale cert.
    mv -f "$work_dir/$KEY_NAME"  "$CUSTOMER_DIR/$KEY_NAME"
    mv -f "$work_dir/$CERT_NAME" "$CUSTOMER_DIR/$CERT_NAME"
    cert_fingerprint "$CUSTOMER_DIR/$CERT_NAME" > "$CUSTOMER_DIR/$GENERATED_MARKER"

    rm -rf "$work_dir"
    trap - EXIT

    log "Generated $CUSTOMER_DIR/$CERT_NAME"
    log "  SHA-256 fingerprint: $(cert_fingerprint "$CUSTOMER_DIR/$CERT_NAME")"
    log "  Replace with a CA-issued certificate for production use."
    log "  Without a persistent mount on $CUSTOMER_DIR this certificate changes on every restart."
}

# -----------------------------------------------------------------------------
# resolve_certificate_pair
#
# Decides whether to keep, generate or replace the cert/key pair in the
# customer dir. The cert and key are always treated as one unit.
# -----------------------------------------------------------------------------
resolve_certificate_pair() {
    cert="$CUSTOMER_DIR/$CERT_NAME"
    key="$CUSTOMER_DIR/$KEY_NAME"

    if [ ! -s "$cert" ] && [ ! -s "$key" ]; then
        log "No TLS certificate found in $CUSTOMER_DIR."
        generate_self_signed
        return
    fi

    if [ ! -s "$cert" ]; then
        die "$key is present but $cert is missing or empty. Supply both files, or remove both to have a self-signed pair generated."
    fi
    if [ ! -s "$key" ]; then
        die "$cert is present but $key is missing or empty. Supply both files, or remove both to have a self-signed pair generated."
    fi

    key_hash="$(key_spki_sha256 "$key")"
    cert_hash="$(cert_spki_sha256 "$cert")"
    [ -n "$key_hash" ]  || die "$key is not a readable PEM private key (encrypted keys are not supported)."
    [ -n "$cert_hash" ] || die "$cert is not a readable PEM certificate."

    # Checked before the pair-match test: either half being the legacy pair is
    # enough to know this install is still on the shared, public key.
    if [ "$key_hash" = "$LEGACY_SHARED_SPKI_SHA256" ] || [ "$cert_hash" = "$LEGACY_SHARED_SPKI_SHA256" ]; then
        log "WARNING: The TLS pair in $CUSTOMER_DIR is the shared default shipped with earlier SaltMiner"
        log "         releases. That key is publicly known. Replacing it with a"
        log "         per-instance key. Clients that trusted the old certificate"
        log "         must trust the new one."
        generate_self_signed
        return
    fi

    if [ "$key_hash" != "$cert_hash" ]; then
        die "$cert and $key do not belong together (public keys differ). Fix the pair, or remove both to have a self-signed pair generated."
    fi

    if ! openssl x509 -in "$cert" -noout -checkend "$EXPIRY_WARN_SECONDS" >/dev/null 2>&1; then
        if is_generated_cert "$cert"; then
            log "Generated certificate expires within 30 days; regenerating."
            generate_self_signed
            return
        fi
        if ! openssl x509 -in "$cert" -noout -checkend 0 >/dev/null 2>&1; then
            log "WARNING: $cert has EXPIRED ($(openssl x509 -in "$cert" -noout -enddate | cut -d= -f2)). Replace it."
        else
            log "WARNING: $cert expires soon ($(openssl x509 -in "$cert" -noout -enddate | cut -d= -f2)). Replace it."
        fi
    fi

    if is_generated_cert "$cert"; then
        log "Using previously generated self-signed certificate ($(cert_fingerprint "$cert"))."
    else
        # A customer pair replaced a generated one; the marker no longer applies.
        rm -f "$CUSTOMER_DIR/$GENERATED_MARKER"
        log "Using customer-supplied certificate ($(cert_fingerprint "$cert"))."
    fi
}

# =============================================================================
# Step 1 — Seed nginx.conf into the customer directory if missing
# =============================================================================

[ -d "$CUSTOMER_DIR" ] || mkdir -p "$CUSTOMER_DIR"

log "Checking $CUSTOMER_DIR for required files..."

# nginx.conf contains ${KIBANA_URL} and ${KIBANA_HOST} placeholders that are
# resolved in Step 4.
seed_file "$CUSTOMER_DIR/nginx.conf" "$DEFAULTS_DIR/nginx.conf"

# =============================================================================
# Step 2 — Resolve the TLS certificate pair
# =============================================================================

resolve_certificate_pair
chmod 600 "$CUSTOMER_DIR/$KEY_NAME"

# =============================================================================
# Step 3 — Deploy files from customer directory into live nginx path
# =============================================================================

log "Deploying files to $NGINX_DIR..."

deploy_file "$CUSTOMER_DIR/nginx.conf" "$NGINX_DIR/nginx.conf"
deploy_file "$CUSTOMER_DIR/$CERT_NAME" "$NGINX_DIR/$CERT_NAME"
# Create the live key with restrictive permissions before writing its content.
( umask 077 && deploy_file "$CUSTOMER_DIR/$KEY_NAME" "$NGINX_DIR/$KEY_NAME" )
chmod 600 "$NGINX_DIR/$KEY_NAME"

# =============================================================================
# Step 4 — Substitute environment variables in nginx.conf
#
# Operates on the deployed copy so the customer's source file is never
# modified by substitution.
# =============================================================================

CONF="$NGINX_DIR/nginx.conf"

# shellcheck disable=SC2016  # literal placeholders, intentionally unexpanded
if grep -q '\${KIBANA_URL}\|\${KIBANA_HOST}' "$CONF"; then
    log "Substituting environment variables in nginx.conf..."

    : "${KIBANA_URL:?KIBANA_URL environment variable is required}"
    : "${KIBANA_HOST:?KIBANA_HOST environment variable is required}"

    # shellcheck disable=SC2016  # envsubst takes the variable list literally
    envsubst '${KIBANA_URL} ${KIBANA_HOST}' < "$CONF" > "$CONF.tmp"
    cp "$CONF.tmp" "$CONF"
    rm "$CONF.tmp"
    log "Substitution complete."
else
    log "nginx.conf has no placeholders, skipping substitution."
fi

# =============================================================================
# Step 5 — Validate, then hand off to nginx
#
# `nginx -t` catches a bad customer edit or certificate with a readable error
# instead of a crash loop. exec makes nginx PID 1 so STOPSIGNAL reaches it.
# =============================================================================

log "Validating nginx configuration..."
"$NGINX_BIN" -t || die "nginx configuration test failed; see messages above."

log "Starting nginx..."
exec "$NGINX_BIN" -g 'daemon off;'
