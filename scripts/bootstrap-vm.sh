#!/usr/bin/env bash
set -euo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

[[ $EUID = 0 ]] || fail "Run sudo bash $0 from the operator account."
operator=${1:-${SUDO_USER:-}}
[[ -n $operator && $(id -u "$operator") != 0 ]] || fail "Specify a non-root operator account."
[[ $(uname -m) = x86_64 ]] || fail "This bootstrap requires x86_64."
# shellcheck source=/dev/null
source /etc/os-release
case "$ID:${VERSION_ID%%.*}" in
    ubuntu:24) [[ $VERSION_ID = 24.04 ]] || fail "Use Ubuntu 24.04." ;;
    rocky:8|rocky:9) ;;
    *) fail "Use Ubuntu 24.04 or Rocky Linux 8/9." ;;
esac

docker_dir=/usr/local/libexec/albatross-docker
docker_cli=/usr/local/bin/docker
compose=/usr/local/lib/docker/cli-plugins/docker-compose
unit=/etc/systemd/system/albatross-docker.service
docker_version=29.10.1
compose_version=5.8.1
terraform_version=1.17.2
gh_version=2.106.0
aws_version=2.42.1

exec 9>/run/lock/albatross-bootstrap.lock
flock 9
if [[ -e /usr/bin/dockerd || -e /usr/sbin/dockerd ]] ||
    systemctl is-active --quiet docker.service ||
    [[ ! -f $unit && -S /run/docker.sock ]] ||
    [[ -e $docker_cli && $(readlink "$docker_cli") != "$docker_dir/docker" ]]; then
    fail "This host already has a Docker Engine installation. Keep its runtime and data under its existing service."
fi

docker_options=
if [[ $ID = ubuntu ]]; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl git iptables jq openssh-client openssl python3.12 rsync unzip
else
    firewall_package=iptables
    [[ ${VERSION_ID%%.*} != 9 ]] || firewall_package=iptables-nft
    packages=(ca-certificates container-selinux git "$firewall_package" jq openssh-clients
        openssl policycoreutils-python-utils python3.12 rsync tar unzip)
    command -v curl >/dev/null || packages+=(curl)
    dnf install -y "${packages[@]}"
    docker_options=--selinux-enabled
fi

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

download() {
    local url=$1 file=$2 sha256=$3
    curl -fsSL --retry 3 "$url" -o "$scratch/$file"
    (cd "$scratch"; printf '%s  %s\n' "$sha256" "$file" | sha256sum -c -)
}

engine_changed=false
if [[ ! -f $docker_dir/.version || $(cat "$docker_dir/.version") != "$docker_version" ]] ||
    ! "$docker_dir/dockerd" --version 2>/dev/null | grep -Fq "version $docker_version,"; then
    file="docker-$docker_version.tgz"
    download "https://download.docker.com/linux/static/stable/x86_64/$file" "$file" \
        061642059fa7f2ed9b2f04a327a951cff4249585cf04b2661c2a6539197c9962
    tar -xzf "$scratch/$file" -C "$scratch"
    install -d "$docker_dir"
    rm -f -- "$docker_dir/.version"
    install -m 0755 "$scratch"/docker/* "$docker_dir/"
    engine_changed=true
fi
if [[ $ID = rocky && $engine_changed = true ]]; then
    if ! semanage fcontext -l -C | grep -F "$docker_dir" >/dev/null; then
        semanage fcontext -a -e /usr/bin "$docker_dir"
    fi
    restorecon -RF "$docker_dir"
fi

ln -sfn "$docker_dir/docker" "$docker_cli"
if ! "$compose" version --short 2>/dev/null | grep -Exq "v?$compose_version"; then
    file=docker-compose-linux-x86_64
    download "https://github.com/docker/compose/releases/download/v$compose_version/$file" "$file" \
        cf2713394ca63900da5d00e0be12045634cea93a504e1ab2f2ae24eed7f2d359
    install -D -m 0755 "$scratch/$file" "$compose"
fi

if ! /usr/local/bin/terraform version 2>/dev/null | grep -Fqx "Terraform v$terraform_version"; then
    file="terraform_${terraform_version}_linux_amd64.zip"
    download "https://releases.hashicorp.com/terraform/$terraform_version/$file" "$file" \
        e6f16b2f0b137ee5729caa8c4e79a3bae4ee261acd198a1fcfa8584a6296605b
    unzip -q "$scratch/$file" terraform -d "$scratch"
    install -m 0755 "$scratch/terraform" /usr/local/bin/terraform
fi
if ! /usr/local/bin/gh --version 2>/dev/null | grep -Fq "gh version $gh_version "; then
    file="gh_${gh_version}_linux_amd64.tar.gz"
    download "https://github.com/cli/cli/releases/download/v$gh_version/$file" "$file" \
        a476449fa9625413c54a3734eded62e9e480e49f421ff08e7f3b3879c059a033
    tar -xzf "$scratch/$file" -C "$scratch" "gh_${gh_version}_linux_amd64/bin/gh"
    install -m 0755 "$scratch/gh_${gh_version}_linux_amd64/bin/gh" /usr/local/bin/gh
fi
if ! /usr/local/bin/aws --version 2>/dev/null | grep -Fq "aws-cli/$aws_version "; then
    file="awscli-exe-linux-x86_64-$aws_version.zip"
    download "https://awscli.amazonaws.com/$file" "$file" \
        ff2631c32c5db291b099600f404bc493454ec66c125ff4604625da90480c1f47
    unzip -q "$scratch/$file" -d "$scratch"
    "$scratch/aws/install" --bin-dir /usr/local/bin --install-dir /usr/local/aws-cli --update
fi

getent group docker >/dev/null || groupadd --system docker
if ! id -nG "$operator" | tr ' ' '\n' | grep -Fxq docker; then
    usermod -aG docker "$operator"
fi

cat > "$scratch/albatross-docker.service" <<EOF
[Unit]
Description=Albatross Docker Engine
Wants=network-online.target
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=3

[Service]
Type=notify
Environment=PATH=$docker_dir:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin
ExecStart=$docker_dir/dockerd $docker_options
Delegate=yes
KillMode=process
Restart=on-failure
RestartSec=3
LimitNOFILE=infinity
TasksMax=infinity

[Install]
WantedBy=multi-user.target
EOF

if ! cmp -s "$scratch/albatross-docker.service" "$unit"; then
    install -m 0644 "$scratch/albatross-docker.service" "$unit"
    systemctl daemon-reload
    engine_changed=true
fi
systemctl enable albatross-docker.service
if [[ $engine_changed = true ]] && systemctl is-active --quiet albatross-docker.service; then
    systemctl restart --no-block albatross-docker.service
else
    systemctl start --no-block albatross-docker.service
fi

deadline=$((SECONDS + 180))
until systemctl is-active --quiet albatross-docker.service &&
    [[ $("$docker_cli" version --format '{{.Server.Version}}' 2>/dev/null) = "$docker_version" ]]; do
    if (( SECONDS >= deadline )); then
        journalctl -u albatross-docker.service -n 25 --no-pager >&2
        fail "Docker Engine $docker_version did not become ready."
    fi
    sleep 2
done
printf 'Docker Engine %s\n' "$docker_version"
printf '%s\n' "$docker_version" > "$docker_dir/.version"
"$docker_cli" compose version
python3.12 --version
/usr/local/bin/terraform version
/usr/local/bin/aws --version
printf 'Reconnect as %s to load the docker group.\n' "$operator"
